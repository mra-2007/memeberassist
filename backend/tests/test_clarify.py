"""Clarifying questions: ask one short question instead of guessing.

The planner prompt tells the model to request no tools when nothing can settle
an ambiguous request, and the answer prompt tells it to ask one short question
in that case. The prompt tests check that wording (and that the existing
"latest" / "latest_denied" defaults still win when a tool can settle it). The
gateway test runs one message through the real pipeline with a stubbed LLM on a
throwaway in-memory SQLite database (plumbing only, so it runs without the
seeded PostgreSQL database), and checks that a clarifying question the model
writes reaches the member unchanged, with no tool run and no not-found handling.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.gateway.system_prompt import answer_prompt, planner_prompt
from app.gateway.tool_registry import tools_for_role

CLARIFY_QUESTION = "Which service would you like a cost estimate for?"


# -- prompt wording -----------------------------------------------------------
def test_planner_asks_for_no_tools_only_when_nothing_can_settle_it() -> None:
    prompt = planner_prompt(tools_for_role("member"))
    assert "Ambiguous requests" in prompt
    assert "more than one claim, service or family member" in prompt
    assert "request NO tools" in prompt and "ONE short clarifying question" in prompt
    # A tool that can settle it still wins over asking.
    assert '"which": "latest" / "latest_denied"' in prompt
    assert "several claims that could match -> list_my_claims" in prompt
    # The existing routing rules are all still there.
    assert "however unusual" in prompt and "call estimate_cost twice" in prompt


def test_planner_routes_pa_status_follow_ups_to_the_tool_not_search() -> None:
    # T67 (17 Dec eval): "What do I still need to send for it?" was routed to
    # search_plan_documents because the planner prompt had no rule for the
    # status of an already-submitted prior authorization request.
    prompt = planner_prompt(tools_for_role("member"))
    assert "get_pa_status" in prompt
    assert "status of a prior authorization" in prompt
    assert "different question from" in prompt


def test_planner_calls_get_plan_benefit_once_per_compared_service() -> None:
    # T13: "urgent care instead of an ER visit" only ever looked up urgent
    # care; the planner prompt had no rule to call get_plan_benefit again for
    # the second named service.
    prompt = planner_prompt(tools_for_role("member"))
    assert "more than one service to compare" in prompt
    assert "call get_plan_benefit once per named service" in prompt


def test_answer_prompt_demands_both_network_tiers_and_every_lookup() -> None:
    # T03/T05/T13/T33: cost-sharing figures already in evidence were dropped
    # (a missing out-of-network figure, a second service's benefit row).
    prompt = answer_prompt(detailed=False)
    assert "in-network AND the out-of-network rule with their exact figures" in prompt
    assert "report every one of them by name" in prompt


def test_answer_prompt_demands_the_procedure_code_and_an_existing_price() -> None:
    # T24: estimate_cost returned a real benchmark price and the model still
    # told the member no price was available.
    prompt = answer_prompt(detailed=False)
    assert "state its procedure_code and the estimate's price_used plainly" in prompt
    assert "never that no price exists" in prompt


def test_answer_prompt_demands_the_pa_identifier_and_every_appeal_fact() -> None:
    # T18: missing documents were named but never the PA identifier itself.
    # T22: only the filing deadline was reported, not the plan's own decision
    # deadline, even though both were in the retrieved evidence.
    prompt = answer_prompt(detailed=False)
    assert "Name the identifier and the status word itself" in prompt
    assert "report every one of them that applies" in prompt


def test_answer_prompt_requires_every_sentence_to_be_grounded() -> None:
    # 8b: nothing stopped the model from adding a sentence that was true in
    # general but came from neither a cited passage nor a tool result.
    prompt = answer_prompt(detailed=False)
    assert (
        "Every factual sentence must come from a cited passage in <context> or a tool result"
        in prompt
    )
    assert "cut the sentence" in prompt


def test_answer_prompt_drops_uncited_glossary_explanations() -> None:
    # 8b: "Explain any insurance term you use in a few words" invited a free
    # textbook definition with nothing requiring it to come from a passage.
    prompt = answer_prompt(detailed=False)
    assert "Do not add a general glossary explanation of an insurance term" in prompt
    assert "cite that" in prompt
    assert "writing a textbook definition from outside knowledge" in prompt


def test_answer_prompt_resolves_an_ambiguous_benefit_with_a_plan_exclusion() -> None:
    # T35: get_plan_benefit could not pick one of three dental categories for
    # "braces", and the model asked which one instead of reporting the plan's
    # own whole-category exclusion. The clarifying-question rule now says not to
    # ask when an exclusion already settles it regardless of which category.
    for detailed in (False, True):
        prompt = answer_prompt(detailed=detailed)
        assert "whole service category is excluded" in prompt
        assert prompt.index("Ask ONE short clarifying question") < prompt.index(
            "whole service category is excluded"
        )


def test_answer_prompt_asks_one_question_before_the_not_found_rule() -> None:
    for detailed in (False, True):
        prompt = answer_prompt(detailed=detailed)
        clarify = prompt.index("Ask ONE short clarifying question")
        not_found = prompt.index("I couldn't find this in your plan documents.")
        assert clarify < not_found
        assert clarify < prompt.index("For unresolved coverage, reply with UNCERTAIN")
        assert "do not use the uncertainty format or the not-found sentence" in prompt
        assert "copy placeholders exactly" in prompt
        assert "When one reading is clearly the" in prompt  # no asking for its own sake


# -- the pipeline passes a clarifying question through unchanged ------------------
class ClarifyingModel:
    """Plans no tools for an ambiguous cost question, then asks one question."""

    def __init__(self) -> None:
        self.answer_prompts: list[str] = []

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        llm_router._assert_masked(messages)
        system = messages[0].content
        if "planning step" in system:
            text = json.dumps(
                {"standalone_question": "How much will it cost?", "intent": "cost", "tools": []}
            )
        else:
            self.answer_prompts.append(system)
            text = CLARIFY_QUESTION
        return llm_router.Completion(text=text, provider="stub", model="stub", latency_ms=1)


@pytest.fixture
def db() -> Iterator[Session]:
    from app.db.models import Base

    engine = create_engine(
        "sqlite+pysqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _member_conversation(db: Session) -> tuple[Any, Any]:
    from app.db.models import Conversation, Member, Plan, User

    db.add(
        Plan(
            plan_id="TEST-PLAN", hios_id="TEST-PLAN", issuer="Test issuer", name="Test plan",
            metal_level="Gold", plan_type="PPO", year=2026, state="TX",
            deductible_ind=Decimal("4000"), oop_max_ind=Decimal("9000"),
            source="test", source_url="https://example.org", retrieved_on=dt.date(2026, 1, 1),
        )
    )  # fmt: skip
    db.add(
        Member(
            member_id="M99999", first_name="Test", last_name="Member", dob=dt.date(1980, 1, 1),
            gender="F", phone="555-010-0000", email="test.member@example.org",
            address="1 Test St", city="Houston", state="TX", zip_code="77002",
            plan_id="TEST-PLAN",
        )
    )  # fmt: skip
    user = User(username="M99999", password_hash="x", role="member", member_id="M99999",
                display_name="Test Member")  # fmt: skip
    db.add(user)
    db.flush()
    conversation = Conversation(user_id=user.id)
    db.add(conversation)
    db.commit()
    return user, conversation


def test_a_clarifying_question_reaches_the_member_unchanged(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings
    from app.gateway import llm_router, secure_gateway

    settings = get_settings()
    model = ClarifyingModel()
    monkeypatch.setattr(llm_router, "complete", model)
    monkeypatch.setattr(settings, "local_guard_models", False)
    user, conversation = _member_conversation(db)

    events = list(
        secure_gateway.handle_message(
            db=db, user=user, conversation=conversation, text="How much will it cost?"
        )
    )
    done = events[-1]
    secure_gateway.reset_states()

    assert done["type"] == "done"
    assert done["path"] == "answered", done.get("trace")
    assert done["reply"] == CLARIFY_QUESTION
    assert done["offer_human"] is False  # a question, not a "not found"
    assert done["handoff_id"] is None
    assert done["trace"]["plan"]["tools"] == []
    assert done["trace"]["output_guard"]["allowed"] is True
    # The answering model was given the clarify rule.
    assert model.answer_prompts and "Ask ONE short clarifying question" in model.answer_prompts[0]
