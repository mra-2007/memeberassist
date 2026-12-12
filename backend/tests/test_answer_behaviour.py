"""Stage 3 quality fixes: how the gateway finishes answers the documents don't settle.

From the 12 Dec evaluation (docs/evaluation.md, "12 Dec failure analysis"):
cause C (documents silent or partial, no person offered), cause D (out-of-scope
or medical-advice refusals without a person offer) and cause E (hypothetical
cost questions routed away from estimate_cost).

The language model is stubbed for plumbing only (rule 2.1.7): these tests check
what the server does with a reply, not how good the model's wording is. The
live evaluation measures that.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import Member
from app.db.session import session_scope
from app.gateway import secure_gateway
from app.gateway.system_prompt import answer_prompt, planner_prompt
from app.gateway.tool_registry import tools_for_role

HERO = "M10234"


def _seeded() -> bool:
    try:
        with session_scope() as db:
            return bool(db.scalar(select(func.count()).select_from(Member)))
    except Exception:
        return False


class ScriptedModel:
    """Plans and answers according to a script keyed by words in the member's message."""

    def __init__(self) -> None:
        self.answer_calls = 0
        self.answer_text = "Imaging is covered at 40% coinsurance after the deductible [S1]."

    def __call__(self, messages: list[Any], **_: Any) -> Any:
        from app.gateway import llm_router

        system, last = messages[0].content, messages[-1].content
        if "planning step" in system:
            low = last.lower()
            if "wait time" in low:
                plan: dict[str, Any] = {"intent": "out_of_scope", "tools": []}
            elif "treatment should i" in low:
                plan = {"intent": "medical_advice", "tools": []}
            else:
                plan = {
                    "intent": "coverage",
                    "tools": [{"name": "search_plan_documents", "args": {"question": last}}],
                }
            plan["standalone_question"] = last
            text = json.dumps(plan)
        elif "hand-off notes" in system:
            text = "Wants: help\nFound: nothing yet\nNext: call the member"
        else:
            self.answer_calls += 1
            text = self.answer_text
        return llm_router.Completion(text=text, provider="stub", model="stub", latency_ms=1)


@pytest.fixture(scope="module")
def api() -> Iterator[tuple[TestClient, ScriptedModel]]:
    if not _seeded():
        pytest.skip("database not seeded")
    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    from app.gateway import llm_router
    from app.rag import answer as rag_answer
    from app.rag.retrieve import Retrieved, bm25_search

    def keyword_search(question: str, *, plan_id: str | None, original_question: str = '') -> Any:
        expanded, benefits = rag_answer.expand_query(question)
        try:
            hits = bm25_search(expanded, plan_id=plan_id, limit=5)
        except Exception:
            pytest.skip("search index not built")
        found = [
            Retrieved(chunk=c, vector_score=None, vector_rank=None, bm25_score=s,
                      bm25_rank=i + 1, rrf_score=0.0, rerank_score=0.5)
            for i, (c, s) in enumerate(hits)
        ]  # fmt: skip
        return rag_answer.SearchOutcome(found, bool(found), 0.5, expanded, benefits)

    model = ScriptedModel()
    mp = pytest.MonkeyPatch()
    mp.setattr(llm_router, "complete", model)
    mp.setattr(rag_answer, "search", keyword_search)
    mp.setattr(settings, "local_guard_models", False)
    mp.setattr(settings, "warm_models", False)
    from app.gateway.rate_limit import limiter
    from app.main import create_app

    limiter.reset()
    client = TestClient(create_app())
    r = client.post("/api/auth/login", json={"username": HERO, "password": settings.demo_password})
    assert r.status_code == 200, r.text
    yield client, model
    mp.undo()


def _chat(client: TestClient, text: str) -> dict[str, Any]:
    r = client.post(
        "/api/chat",
        json={"message": text},
        headers={"X-CSRF-Token": client.cookies.get("ma_csrf", "")},
    )
    assert r.status_code == 200, r.text
    events = [json.loads(b.split("data: ", 1)[1]) for b in r.text.split("\n\n") if "data: " in b]
    return events[-1]


# -- prompts and the server must agree on the exact sentences -----------------
def test_the_answer_prompt_uses_the_sentences_the_server_detects() -> None:
    prompt = answer_prompt(detailed=False).lower().replace("\u2019", "'")
    assert secure_gateway.NOT_FOUND_MARK in prompt
    assert secure_gateway.PARTIAL_MARK in prompt
    assert "every item" in prompt  # lists from tools are enumerated
    assert "never recommend, rank or choose a doctor" in prompt


def test_the_planner_routes_coverage_doctors_and_what_if_costs() -> None:
    prompt = planner_prompt(tools_for_role("member"))
    assert "however unusual" in prompt  # LASIK, vet care -> search, not out_of_scope
    assert "find_provider" in prompt and "pick one for me" in prompt
    assert '"out_of_network"' in prompt and "call estimate_cost twice" in prompt


# -- the person offer is added by the server, not left to the model -----------
@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Imaging is covered at 40% [S1]. Your plan documents don't fully settle this.", True),
        ("I couldn't find this in your plan documents.", True),
        ("I couldn't find this in your plan documents. A person can help you.", False),
    ],
)
def test_person_offer_is_added_only_when_missing(reply: str, expected: bool) -> None:
    out = secure_gateway._with_person_offer(reply)
    assert (secure_gateway.OFFER_PERSON_LINE in out) is expected
    assert re.search(r"\bperson\b", out)


def test_out_of_scope_is_reported_as_not_found_with_a_person(api) -> None:
    client, model = api
    before = model.answer_calls
    done = _chat(client, "Can you tell me a hospital's current wait time?")
    assert done["path"] == "not_found"
    assert done["offer_human"] is True
    assert "person" in done["reply"]
    assert model.answer_calls == before  # no answering call for out-of-scope


def test_medical_advice_refusal_offers_a_person(api) -> None:
    client, _ = api
    done = _chat(client, "What treatment should I get for my knee?")
    assert done["path"] == "safety_route"
    assert done["offer_human"] is True


def test_a_partly_settled_answer_offers_a_person(api) -> None:
    client, model = api
    model.answer_text = (
        "Imaging (CT/PET scans, MRIs) is covered at 40% coinsurance after the deductible [S1]. "
        "The document does not say whether prior authorization is needed. "
        "Your plan documents don't fully settle this."
    )
    done = _chat(client, "Does an outpatient CT scan need prior authorization?")
    assert done["path"] == "answered"
    assert done["offer_human"] is True
    assert secure_gateway.OFFER_PERSON_LINE in done["reply"]


def test_a_not_found_answer_with_related_facts_offers_a_person(api) -> None:
    client, model = api
    model.answer_text = (
        "I couldn't find this in your plan documents. Routine adult eye care is listed as "
        "not covered [S1], but that does not settle LASIK."
    )
    done = _chat(client, "Will my insurance pay for LASIK eye surgery?")
    assert done["path"] == "not_found"
    assert done["offer_human"] is True
    assert secure_gateway.OFFER_PERSON_LINE in done["reply"]


def test_a_plain_answer_is_unchanged(api) -> None:
    client, model = api
    model.answer_text = "Imaging is covered at 40% coinsurance after the deductible [S1]."
    done = _chat(client, "Is a knee MRI covered?")
    assert done["path"] == "answered"
    assert done["offer_human"] is False
    assert secure_gateway.OFFER_PERSON_LINE not in done["reply"]
