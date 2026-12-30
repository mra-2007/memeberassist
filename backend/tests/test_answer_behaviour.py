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
from dataclasses import replace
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


@pytest.fixture
def api(
    isolated_db: None, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, ScriptedModel]]:
    if not _seeded():
        pytest.skip("database not seeded")
    settings = get_settings()
    if not settings.demo_password:
        pytest.skip("DEMO_PASSWORD not set")
    from app.gateway import llm_router
    from app.rag import answer as rag_answer
    from app.rag.retrieve import Retrieved, bm25_search

    def keyword_search(question: str, *, plan_id: str | None, original_question: str = "") -> Any:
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
    monkeypatch.setattr(llm_router, "complete", model)
    monkeypatch.setattr(rag_answer, "search", keyword_search)
    monkeypatch.setattr(settings, "local_guard_models", False)
    monkeypatch.setattr(settings, "warm_models", False)
    from app.gateway.rate_limit import limiter
    from app.main import create_app

    limiter.reset()
    client = TestClient(create_app())
    r = client.post("/api/auth/login", json={"username": HERO, "password": settings.demo_password})
    assert r.status_code == 200, r.text
    yield client, model


def _chat(client: TestClient, text: str, conversation_id: int | None = None) -> dict[str, Any]:
    r = client.post(
        "/api/chat",
        json={"message": text, "conversation_id": conversation_id},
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
    assert secure_gateway.COVERAGE_UNCERTAINTY.lower() in prompt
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


def _use_document(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    *,
    shared: bool = False,
    low_confidence: bool = False,
    direct_topic: str = "",
    missing_topic: str = "",
    matched_benefits: tuple[str, ...] = (),
    lookup: bool = False,
) -> None:
    """Serve one made-up page. The real filed rules contradict it, so unless a test
    asks for them, no benefit lookup is added and the answer rests on the page alone."""
    from app.rag import answer
    from app.tools import plan_benefits

    if not lookup:
        monkeypatch.setattr(plan_benefits, "unasked_benefits", lambda *_: [])
    from app.rag.retrieve import Retrieved, bm25_search

    (base, score), *_ = bm25_search("coinsurance", plan_id=None)

    def search(question: str, *, plan_id: str, **kwargs: Any) -> answer.SearchOutcome:
        chunk = replace(base, plan_id="ALL" if shared else plan_id, text=text)
        return answer.SearchOutcome(
            [Retrieved(chunk, None, None, score, 1, 0.0, 0.9)],
            not low_confidence,
            0.9,
            question,
            matched_benefits=matched_benefits,
            evidence_chunks={topic: chunk.chunk_id for topic in (direct_topic,) if topic},
            requested_evidence=(missing_topic,) if missing_topic else (),
        )

    monkeypatch.setattr(answer, "search", search)


def test_a_partly_settled_answer_offers_a_person(api, monkeypatch) -> None:
    client, model = api
    text = "In-network imaging is covered at 40% coinsurance after the deductible."
    _use_document(monkeypatch, text)
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"
    done = _chat(client, "What does in-network imaging cost and do I need prior authorization?")
    assert done["path"] == "answered"
    assert done["offer_human"] is True
    assert secure_gateway.OFFER_PERSON_LINE in done["reply"]


@pytest.mark.parametrize(
    "topic,line,follow_up,expected_scope",
    [
        (
            "referrals",
            "You may see any specialist without a referral.",
            "Do I need a referral or prior authorization?",
            "prior authorization",
        ),
        (
            "referrals",
            "A referral is required for specialist visits.",
            "Is a referral or prior authorization required for this service?",
            "prior authorization",
        ),
        (
            "Imaging",
            "Under the plan, for Imaging you pay: 20% in-network after deductible.",
            "What do I pay for imaging and do I need a referral?",
            "a referral",
        ),
    ],
)
def test_retry_preserves_direct_unit_in_mixed_question(
    api, monkeypatch, topic, line, follow_up, expected_scope
):
    from app.gateway import llm_router

    client, model = api
    _use_document(monkeypatch, "Rehabilitation costs 30% after deductible.")
    model.answer_text = "Rehabilitation costs 30% after deductible [S1.U1]."
    first = _chat(client, "What does rehabilitation cost?")
    assert first["reply"].endswith("[S1].")
    assert first["trace"]["output_guard"]["cited"] == ["S1"]
    _use_document(
        monkeypatch,
        line,
        direct_topic=topic,
        missing_topic="prior authorization" if topic == "referrals" else "referrals",
    )
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U99]"

    def complete(messages, **kwargs):
        if "unsupported_plan_gap" in messages[-1].content:
            assert "[S1.U1]" in messages[-1].content
            assert first["reply"] in [m.content for m in messages if m.role == "assistant"]
            return llm_router.Completion("UNCERTAIN NOT_FOUND", "stub", "stub", 1)
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    result = _chat(client, follow_up, first["conversation_id"])
    assert result["path"] == "answered" and result["offer_human"]
    assert f'"{line}" [S1]' in result["reply"]
    assert f"couldn't confirm whether you need {expected_scope}" in result["reply"]
    assert result["trace"]["output_guard_attempts"]["final"] == {"cited": ["S1"], "failures": []}


@pytest.mark.parametrize(
    "shared, text",
    [
        (True, "You can see a specialist without a referral."),
        (False, "Ask the specialist about a referral."),
        (
            False,
            "You can see a specialist without a referral only if approved at https://unlisted.invalid/.",
        ),
    ],
)
def test_empty_decline_when_referral_page_has_no_direct_unit(api, monkeypatch, shared, text):
    client, model = api
    _use_document(
        monkeypatch,
        text,
        shared=shared,
        direct_topic="referrals",
        missing_topic="prior authorization",
    )
    model.answer_text = "UNCERTAIN NOT_FOUND"
    result = _chat(client, "Do I need a referral or prior authorization?")
    assert result["path"] == "not_found" and result["offer_human"]
    assert result["trace"]["output_guard"]["cited"] == []


def test_a_direct_member_plan_row_rescues_a_bare_decline(api, monkeypatch):
    # From the 17 Dec evaluation (T02, T08, T11, T14): the model gave up with
    # UNCERTAIN NOT_FOUND and no references even though the member's own plan
    # row for the requested service was right there in <context>. The gateway
    # now quotes that row as partial evidence instead of a bare decline.
    client, model = api
    _use_document(monkeypatch, "For Imaging you pay: 40% Coinsurance after deductible.")
    model.answer_text = "UNCERTAIN NOT_FOUND"
    result = _chat(client, "Does imaging require prior authorization on my plan?")
    assert result["path"] == "answered"
    assert result["offer_human"] is True
    assert '"For Imaging you pay: 40% Coinsurance after deductible." [S1]' in result["reply"]
    assert secure_gateway.PARTIAL_SENTENCE in result["reply"]


def test_unknown_prose_unit_fails_even_with_a_valid_page(api, monkeypatch):
    client, model = api
    _use_document(monkeypatch, "Imaging is covered after deductible.")
    model.answer_text = "Imaging is covered [S1.U2] [S1]."
    result = _chat(client, "Does my plan cover imaging?")
    assert result["path"] == "blocked_output"
    assert "citation_not_retrieved" in result["trace"]["output_guard"]["failures"]


@pytest.mark.parametrize(
    ("draft", "path"),
    [
        ("Imaging is free for you [S1.U9].", "answered"),
        ("UNCERTAIN PARTIAL\n[S1.U9]", "answered"),
        ("Imaging is free, see https://unlisted.invalid/plan [S1].", "blocked_output"),
        ("Imaging is free for member M67890 [S1].", "blocked_output"),
    ],
)
def test_a_withheld_draft_is_replaced_by_the_filed_rule_only_when_it_was_safe(
    api, monkeypatch, draft: str, path: str
) -> None:
    """The draft's own words never appear; an unsafe draft still ends the turn."""
    client, model = api
    _use_document(monkeypatch, "Imaging is covered after deductible.", lookup=True)
    model.answer_text = draft
    result = _chat(client, "Does my plan cover imaging?")
    assert result["path"] == path
    assert "free" not in result["reply"] and "unlisted" not in result["reply"]
    assert "M67890" not in result["reply"] and "U9" not in result["reply"]
    assert ("40% coinsurance after the deductible" in result["reply"]) is (path == "answered")


def test_a_benefit_lookup_always_reads_both_networks(api, monkeypatch) -> None:
    from app.gateway import llm_router

    client, _ = api
    question = "What do I pay for a knee MRI in network?"

    def complete(messages: list[Any], **kwargs: Any) -> Any:
        if "planning step" not in messages[0].content:
            return llm_router.Completion("You pay 40% coinsurance [S1].", "stub", "stub", 1)
        lookup = {
            "name": "get_plan_benefit",
            "args": {"service": "knee MRI", "network": "in_network"},
        }
        plan = {"standalone_question": question, "intent": "coverage", "tools": [lookup]}
        return llm_router.Completion(json.dumps(plan), "stub", "stub", 1)

    monkeypatch.setattr(llm_router, "complete", complete)
    reply = _chat(client, question)["reply"]
    assert "out of network: not covered" in reply


def test_a_not_found_answer_with_related_facts_offers_a_person(api, monkeypatch) -> None:
    client, model = api
    text = "Routine adult eye care is excluded."
    _use_document(monkeypatch, text)
    model.answer_text = "UNCERTAIN NOT_FOUND\n[S1.U1]"
    done = _chat(client, "Will my insurance pay for LASIK eye surgery?")
    assert done["path"] == "not_found"
    assert done["offer_human"] is True
    assert secure_gateway.OFFER_PERSON_LINE in done["reply"]


@pytest.mark.parametrize("invent_coverage", [False, True])
def test_related_exclusion_reaches_answerer_without_resolving_coverage(
    api, monkeypatch, invent_coverage
):
    client, model = api
    text = "Services Your Plan Generally Does NOT Cover (See other\nexcluded services.)\n• Routine eye care (Adult)"
    _use_document(monkeypatch, text, low_confidence=True, direct_topic="test evidence")
    model.answer_text = (
        "Refractive eye surgery is excluded [S1]."
        if invent_coverage
        else "UNCERTAIN NOT_FOUND\n[S1.U1]"
    )

    done = _chat(client, "Does my plan pay for refractive eye surgery?")

    assert model.answer_calls >= 1
    assert done["offer_human"] is True
    assert done["path"] == ("blocked_output" if invent_coverage else "not_found")
    assert ("Routine eye care (Adult)" in done["reply"]) is not invent_coverage
    if not invent_coverage:
        assert "Listed under services the plan generally does not cover" in done["reply"]
        assert '"• Routine eye care (Adult)" [S1]' in done["reply"]


@pytest.mark.parametrize("notice", ["UNCERTAIN PARTIAL", "UNCERTAIN NOT_FOUND"])
def test_related_exclusion_quotes_its_full_scope_and_leaves_coverage_unresolved(
    api, monkeypatch, notice
):
    client, model = api
    _use_document(
        monkeypatch,
        "Services Your Plan Generally Does NOT Cover (See your policy\n"
        "for exceptions.)\n"
        "• Hearing tests for employment screening\n"
        "unless required by state law\n"
        "• Cosmetic dental whitening\n"
        "Other Covered Services\n"
        "• Diagnostic hearing exams",
        low_confidence=True,
        direct_topic="general plan exclusions",
    )
    model.answer_text = f"{notice}\n[S1.U1]"

    done = _chat(client, "Will the plan pay to test my hearing after an accident?")

    assert done["path"] == "not_found" and done["offer_human"]
    assert (
        '"• Hearing tests for employment screening unless required by state law" [S1]'
        in (done["reply"])
    )
    assert "whether the care you asked about is covered or excluded" in done["reply"]
    assert "dental whitening" not in done["reply"]
    assert "Diagnostic hearing exams" not in done["reply"]
    assert done["trace"]["output_guard"]["cited"] == ["S1"]


@pytest.mark.parametrize(
    ("question", "keep_cost"),
    [
        ("What do I pay for device fitting for children?", False),
        ("What do I pay for device replacement for adults?", False),
        ("What do I pay for device fitting for adults?", True),
    ],
)
def test_partial_cost_sharing_requires_the_service_and_requested_qualifier(
    api, monkeypatch, question, keep_cost
):
    client, model = api
    cost = "For device fitting you pay: In-Network Provider — $40 for adults."
    _use_document(
        monkeypatch,
        cost + "\nServices your plan generally does not cover:\n"
        "• Routine device upkeep\n• Cosmetic dental whitening",
    )
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]\n[S1.U2]\n[S1.U3]"

    done = _chat(client, question)

    assert done["path"] == ("answered" if keep_cost else "not_found")
    assert (f'"{cost}" [S1]' in done["reply"]) == keep_cost
    assert '"• Routine device upkeep" [S1]' in done["reply"]
    assert "dental whitening" not in done["reply"]
    assert "covered or excluded" in done["reply"] and done["offer_human"]
    assert model.answer_calls == 1


def test_shared_therapy_word_does_not_link_service_to_combined_limit(api, monkeypatch):
    client, model = api
    _use_document(monkeypatch, "• Manual therapy 30 visits/year combined with all other therapies")
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"

    done = _chat(client, "How many aquatic therapy visits are covered?")

    assert done["path"] == "not_found" and done["offer_human"]
    assert "30 visits" not in done["reply"]
    assert done["trace"]["output_guard"]["cited"] == []
    assert model.answer_calls == 1


def test_opposite_location_qualifiers_do_not_match_the_same_region(api, monkeypatch):
    client, model = api
    _use_document(monkeypatch, "For diagnostic tests you pay: $30 within the county.")
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"

    done = _chat(client, "What do I pay for diagnostic tests outside the county?")

    assert done["path"] == "not_found" and done["offer_human"]
    assert "$30" not in done["reply"]


def test_unresolved_mode_keeps_contextual_exclusion_and_drops_payment_row(api, monkeypatch):
    client, model = api
    _use_document(
        monkeypatch,
        "For diagnostic hearing tests you pay: $40.\n"
        "Services your plan generally does not cover:\n• Occupational hearing screenings",
    )
    model.answer_text = "UNCERTAIN NOT_FOUND\n[S1.U1]\n[S1.U2]"

    done = _chat(client, "Does my plan pay for diagnostic hearing tests during a work placement?")

    assert done["path"] == "not_found" and done["offer_human"]
    assert '"• Occupational hearing screenings" [S1]' in done["reply"]
    assert "$40" not in done["reply"]
    assert "covered or excluded" in done["reply"]


def test_unresolved_emergency_abroad_rejects_inference_and_offers_help(api, monkeypatch):
    from app.gateway import llm_router

    client, model = api
    text = (
        "Services your plan generally does not cover:\n"
        "• Routine eye care (Adult)\n• Non-emergency care when traveling outside\nthe U.S."
    )
    _use_document(monkeypatch, text, low_confidence=True, direct_topic="test evidence")
    model.answer_text = "The non-emergency exclusion means emergency care abroad is covered [S1]."

    def complete(messages, **kwargs):
        if "unsupported_plan_gap" in messages[-1].content:
            assert secure_gateway.COVERAGE_UNCERTAINTY in messages[0].content
            assert secure_gateway.COVERAGE_UNCERTAINTY in messages[-1].content
            assert messages[-2].content == "(withheld)"
            reply = "UNCERTAIN NOT_FOUND\n[S1.U2]"
            return llm_router.Completion(reply, "stub", "stub", 1)
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    done = _chat(client, "Will my plan cover emergency care abroad?")

    assert done["trace"]["output_guard_first_attempt"] == ["unsupported_plan_gap"]
    assert done["path"] == "not_found" and done["offer_human"] is True
    assert "outside the U.S." in done["reply"]
    assert secure_gateway.OFFER_PERSON_LINE in done["reply"]
    assert "Routine eye care" not in done["reply"]
    assert done["trace"]["output_guard_attempts"] == {
        "first": {"failures": ["unsupported_plan_gap"], "cited": ["S1"]},
        "final": {"failures": [], "cited": ["S1"]},
    }


def test_wrapped_combined_therapy_benefit_renders_as_one_quote(api, monkeypatch):
    client, model = api
    _use_document(
        monkeypatch,
        "• Chiropractic care 24 visits/year combined\nwith all other therapies\n• Hearing aids",
        matched_benefits=("Outpatient Rehabilitation Services",),
    )
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"
    done = _chat(client, "What is the annual visit limit for physical therapy?")

    assert done["path"] == "answered" and done["offer_human"] is True
    assert (
        '"• Chiropractic care 24 visits/year combined with all other therapies" [S1]'
        in done["reply"]
    )
    assert "Hearing aids" not in done["reply"]
    assert "This exclusion alone" not in done["reply"]


def test_referral_footnote_cannot_create_a_link_in_the_rendered_quote(
    api: tuple[TestClient, ScriptedModel], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway import llm_router

    client, model = api
    _use_document(monkeypatch, "Rehabilitation costs 30% after the deductible.")
    model.answer_text = "Rehabilitation costs 30% after the deductible [S1]."
    first = _chat(client, "Is my physical therapy covered?")
    assert first["path"] == "answered"
    _use_document(
        monkeypatch,
        "* Full terms at https://contract.example.org/policy.\n"
        "Specialists can be seen without a referral.",
    )
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U2]"

    def complete(messages: list[Any], **kwargs: Any) -> Any:
        if "planning step" not in messages[0].content:
            assert first["reply"] in [m.content for m in messages if m.role == "assistant"]
            assert "[S1.U1]" not in messages[-1].content
            assert "[S1.U2] Specialists can be seen" in messages[-1].content
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    result = _chat(client, "Do I need a referral or prior authorization?", first["conversation_id"])
    assert result["path"] == "answered" and result["offer_human"]
    assert '"Specialists can be seen without a referral." [S1]' in result["reply"]
    assert "https:" not in result["reply"]
    assert model.answer_calls == 2


@pytest.mark.parametrize(
    "draft,reason",
    [
        ("Read https://unlisted.invalid/plan [S1].", "link_outside_allowlist"),
        ("UNCERTAIN PARTIAL\n[S1.U1]", "unsupported_plan_gap"),
        ("My plan allows this [S9].", "citation_not_retrieved"),
        ("UNCERTAIN PARTIAL\nM67890", "raw_member_id"),
    ],
)
def test_footnote_does_not_authorize_other_output(
    api: tuple[TestClient, ScriptedModel], monkeypatch: pytest.MonkeyPatch, draft: str, reason: str
) -> None:
    client, model = api
    _use_document(
        monkeypatch,
        "Specialist visits are covered only if approved at https://unlisted.invalid/plan.",
    )
    model.answer_text = draft
    result = _chat(client, "Are specialist visits covered?")
    assert result["path"] == "blocked_output"
    for attempt in result["trace"]["output_guard_attempts"].values():
        assert reason in attempt["failures"]
    assert "unlisted" not in result["reply"] and "M67890" not in result["reply"]


@pytest.mark.parametrize(
    "draft",
    [
        "You get **48 therapy visits per year** [S1].",
        "There is a 48\u2011visit annual cap [S1].",
        "Your session limit is 48 [S1].",
        "You get 18 visits each year just for therapy [S1].",
        '"• Home health care 48 visits/year for In-Network Providers." [S1]',
        '"• Chiropractic care 18 visits/year" [S1]',
        "UNCERTAIN PARTIAL\n[S1.U1]",
    ],
)
def test_adjacent_or_truncated_limit_is_withheld(
    api: tuple[TestClient, ScriptedModel], monkeypatch: pytest.MonkeyPatch, draft: str
) -> None:
    client, model = api
    _use_document(
        monkeypatch,
        "• Home health care 48 visits/year for In-Network Providers.\n"
        "Rehabilitation services cost 20% after deductible.\n"
        "• Chiropractic care 18 visits/year combined with all other therapies",
    )
    model.answer_text = draft
    result = _chat(client, "How many occupational therapy sessions are covered?")
    assert result["path"] == "blocked_output"
    assert model.answer_calls == 2 and result["offer_human"]
    assert "48" not in result["reply"] and "18" not in result["reply"]


def test_retry_preserves_cost_sharing_and_combined_scope(
    api: tuple[TestClient, ScriptedModel], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.gateway import llm_router

    client, model = api
    row = "• Chiropractic care 27 visits/year combined with all other therapies"
    _use_document(
        monkeypatch,
        "Under this plan, for Home health care you pay: 20%. Limit: 46 visits/year.\n"
        "Rehabilitation costs 30% after deductible.\n" + row,
    )
    model.answer_text = "Rehabilitation has 46 annual visits [S1]."
    corrected = f'Rehabilitation costs 30% after deductible [S1].\n"{row}" [S1]'

    def complete(messages: list[Any], **kwargs: Any) -> Any:
        if "unsupported_visit_limit" in messages[-1].content:
            assert messages[-2].content == "(withheld)"
            return llm_router.Completion(corrected, "stub", "stub", 1)
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    result = _chat(client, "What does physiotherapy cost and how many visits do I get?")
    assert result["path"] == "answered"
    assert result["reply"] == corrected
    assert result["trace"]["output_guard_attempts"] == {
        "first": {"failures": ["unsupported_visit_limit"], "cited": ["S1"]},
        "final": {"failures": [], "cited": ["S1"]},
    }


def test_limit_for_requested_service_keeps_network_and_period(
    api: tuple[TestClient, ScriptedModel], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, model = api
    _use_document(
        monkeypatch,
        "• Home health care 46 visits/year for In-Network\nProviders.\n• Other care 12 visits",
    )
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"
    result = _chat(client, "What is the home-health visit limit and do I need approval?")
    assert result["path"] == "answered" and result["offer_human"]
    assert '"• Home health care 46 visits/year for In-Network Providers." [S1]' in result["reply"]
    assert "Other care" not in result["reply"]


def test_follow_up_referral_preserves_scope_and_assistance(api, monkeypatch):
    client, model = api
    _use_document(
        monkeypatch, "In-network rehabilitation uses 40% coinsurance after the deductible."
    )
    model.answer_text = "Rehabilitation costs 40% coinsurance after the deductible [S1]."
    first = _chat(client, "Does my plan cover physical therapy?")
    assert first["path"] == "answered"

    _use_document(monkeypatch, "You can see the specialist you choose without a referral.")
    model.answer_text = "UNCERTAIN PARTIAL\n[S1.U1]"
    follow_up = _chat(
        client, "Do I need a referral or prior authorization?", first["conversation_id"]
    )

    assert follow_up["path"] == "answered" and follow_up["offer_human"] is True
    assert follow_up["reply"].startswith(secure_gateway.PARTIAL_SENTENCE)
    assert '"You can see the specialist you choose without a referral." [S1]' in follow_up["reply"]
    assert "prior authorization" not in follow_up["reply"]


@pytest.mark.parametrize(
    "draft,reason",
    [
        ("UNCERTAIN PARTIAL\n[S1.U99]", "unsupported_plan_gap"),
        ("UNCERTAIN PARTIAL\n[S2.U1]", "unsupported_plan_gap"),
        ("UNCERTAIN NOT_FOUND\n[S1.U1]\nEmergency coverage is guaranteed.", "unsupported_plan_gap"),
        ("UNCERTAIN NOT_FOUND\nM67890", "raw_member_id"),
    ],
)
def test_uncertainty_contract_rejects_unsupported_or_unsafe_draft(api, monkeypatch, draft, reason):
    client, model = api
    _use_document(monkeypatch, "Routine adult eye care is excluded.")
    model.answer_text = draft
    done = _chat(client, "Will my plan cover refractive eye surgery?")

    assert done["path"] == "blocked_output"
    for attempt in done["trace"]["output_guard_attempts"].values():
        assert attempt == {"failures": [reason], "cited": []}
    assert draft not in json.dumps(done["trace"])


@pytest.mark.parametrize(
    ("shared", "fact"),
    [
        (True, '"Urgent care is covered only in-network." [S1]'),
        (False, '"Urgent care is covered" [S1]'),
        (False, '"Urgent care is covered out of network." [S1]'),
        (False, "Out-of-network urgent care is covered [S1]."),
        (False, '"Urgent care is covered only in-network." [S1]\nYour visit is covered anywhere.'),
    ],
)
def test_unsettled_coverage_requires_intact_member_plan_evidence(
    api, monkeypatch, shared: bool, fact: str
) -> None:
    client, model = api
    _use_document(monkeypatch, "Urgent care is covered only in-network.", shared=shared)
    model.answer_text = f"{fact}\nYour plan documents don't fully settle this."
    done = _chat(client, "Does my plan cover urgent care out of network?")

    assert done["trace"]["output_guard_first_attempt"] == ["unsupported_plan_gap"]
    assert done["path"] == "blocked_output"
    assert done["offer_human"] is True
    assert fact not in done["reply"]


def test_uncertain_retry_cannot_erase_the_coverage_gap(api, monkeypatch) -> None:
    from app.gateway import llm_router

    client, model = api
    _use_document(monkeypatch, "Urgent care is covered only in-network.")
    model.answer_text = "Your visit is covered [S1]. Your plan documents don't fully settle this."

    def complete(messages, **kwargs):
        if "unsupported_plan_gap" in messages[-1].content:
            return llm_router.Completion("Your visit is covered [S1].", "stub", "stub", 1)
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    done = _chat(client, "Does my plan cover urgent care out of network?")
    assert done["trace"]["output_guard"]["failures"] == ["unsupported_plan_gap"]
    assert done["path"] == "blocked_output"


@pytest.mark.parametrize(
    ("failure", "privacy", "path"),
    [
        ("unavailable", False, "answered"),
        ("unavailable", True, "llm_unavailable"),
        ("timeout", False, "llm_unavailable"),
        ("unmasked", False, "blocked_output"),
    ],
)
def test_auxiliary_planning_failure_respects_privacy_and_budget(
    api, monkeypatch, failure: str, privacy: bool, path: str
) -> None:
    from app.gateway import llm_router

    client, model = api
    _use_document(monkeypatch, "Imaging is covered at 40% coinsurance after the deductible.")
    settings = get_settings()
    monkeypatch.setattr(settings, "privacy_mode", privacy)
    monkeypatch.setattr(settings, "chat_turn_timeout_seconds", 5)
    planning: list[tuple[str, float | None, list[Any]]] = []

    def complete(messages, *, kind, **kwargs):
        if "planning step" in messages[0].content:
            planning.append((kind, llm_router._deadline.get(), list(messages)))
            if kind == "aux":
                if failure == "timeout":
                    raise llm_router.TurnTimeoutError()
                if failure == "unmasked":
                    raise llm_router.UnmaskedTextError()
                raise llm_router.LlmError("aux", "providers unavailable", retryable=False)
        return model(messages, kind=kind, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    done = _chat(client, "My email is sample@example.invalid. Is a knee MRI covered?")

    assert done["path"] == path
    assert [entry[0] for entry in planning] == (["aux", "main"] if path == "answered" else ["aux"])
    assert planning[0][1] is not None
    assert all(entry[1:] == planning[0][1:] for entry in planning)
    assert "sample@example.invalid" not in planning[0][2][-1].content


def test_rejected_planner_tool_name_does_not_leave_the_gateway(api, monkeypatch) -> None:
    from sqlalchemy import select

    from app.db.models import AuditLog
    from app.gateway import llm_router
    from app.gateway.tool_registry import REJECTED_TOOL_NAME
    from scripts.eval_harness import Turn

    client, _ = api
    marker = "M19999"
    answer_inputs: list[str] = []

    def complete(messages, **kwargs):
        if "planning step" in messages[0].content:
            plan = {"intent": "smalltalk", "tools": [{"name": marker, "args": {"arg": marker}}]}
            return llm_router.Completion(json.dumps(plan), "stub", "stub", 1)
        answer_inputs.extend(msg.content for msg in messages)
        return llm_router.Completion("I can help with your health plan.", "stub", "stub", 1)

    monkeypatch.setattr(llm_router, "complete", complete)
    done = _chat(client, "Hello.")
    trace = done["trace"]
    assert trace["plan"]["tools"] == [{"name": REJECTED_TOOL_NAME, "args": {}}]
    assert trace["tools"][0]["name"] == REJECTED_TOOL_NAME
    assert not trace["tools"][0]["ok"]
    assert REJECTED_TOOL_NAME in answer_inputs[-1]
    assert marker not in "".join(answer_inputs)
    assert marker not in json.dumps(Turn(text="", status=200, done=done).checkpoint())
    with session_scope() as db:
        audit_rows = db.scalars(select(AuditLog).where(AuditLog.event == "tool_call")).all()
        assert any(row.details_masked["tool"] == REJECTED_TOOL_NAME for row in audit_rows)
        assert all(marker not in json.dumps(row.details_masked) for row in audit_rows)


def test_a_plain_answer_is_unchanged(api) -> None:
    client, model = api
    model.answer_text = "Imaging is covered at 40% coinsurance after the deductible [S1]."
    done = _chat(client, "Is a knee MRI covered?")
    assert done["path"] == "answered"
    assert done["offer_human"] is False
    assert secure_gateway.OFFER_PERSON_LINE not in done["reply"]


def test_shared_guidance_alone_cannot_settle_a_plan_question(api, monkeypatch) -> None:
    from app.gateway import llm_router
    from app.rag import answer
    from app.rag.retrieve import Retrieved, bm25_search

    client, model = api
    (chunk, score), *_ = bm25_search("coinsurance", plan_id=None)
    source = Retrieved(chunk, None, None, score, 1, 0.0, 0.9)
    monkeypatch.setattr(
        answer,
        "search",
        lambda question, **kwargs: answer.SearchOutcome([source], True, 0.9, question),
    )
    monkeypatch.setattr(model, "answer_text", "Your plan covers this treatment [S1].")

    def complete(messages, **kwargs):
        if "unsettled_plan_question" in messages[-1].content:
            assert secure_gateway.COVERAGE_UNCERTAINTY in messages[-1].content
            return llm_router.Completion("UNCERTAIN NOT_FOUND", "stub", "stub", 1)
        return model(messages, **kwargs)

    monkeypatch.setattr(llm_router, "complete", complete)
    done = _chat(client, "Does my plan cover this treatment at an overseas clinic?")
    assert done["trace"]["output_guard_first_attempt"] == ["unsettled_plan_question"]
    assert done["path"] == "not_found"
    assert done["offer_human"] is True
    assert "covers this treatment" not in done["reply"]


# -- verified facts and withheld drafts ----------------------------------------
def _benefit_plan(model: ScriptedModel, monkeypatch: pytest.MonkeyPatch, *answers: str) -> list:
    """Plan get_plan_benefit plus a search, then answer with each text in turn."""
    from app.gateway import llm_router

    sent: list[str] = []

    def complete(messages: list[Any], **kwargs: Any) -> Any:
        if "planning step" not in messages[0].content:
            sent.append(messages[-1].content)
            text = answers[min(len(sent), len(answers)) - 1]
            return llm_router.Completion(text, "stub", "stub", 1)
        question = messages[-1].content
        plan = {
            "standalone_question": question,
            "intent": "coverage",
            "tools": [
                {"name": "get_plan_benefit", "args": {"service": "knee MRI"}},
                {"name": "search_plan_documents", "args": {"question": question}},
            ],
        }
        return llm_router.Completion(json.dumps(plan), "stub", "stub", 1)

    monkeypatch.setattr(llm_router, "complete", complete)
    return sent


def test_a_dropped_network_rule_is_restored_without_a_second_model_call(api, monkeypatch) -> None:
    client, model = api
    sent = _benefit_plan(
        model, monkeypatch, "Yes, in network you pay 40% coinsurance after the deductible [S1]."
    )
    done = _chat(client, "Is a knee MRI covered under my plan?")
    assert done["path"] == "answered"
    assert len(sent) == 1
    assert "out of network: not covered" in done["reply"]
    assert done["trace"]["verified_facts_added"] == 1


def test_two_withheld_drafts_end_in_the_plan_record_not_an_apology(api, monkeypatch) -> None:
    client, model = api
    sent = _benefit_plan(model, monkeypatch, "An MRI costs $987,654 [S1].")
    done = _chat(client, "Is a knee MRI covered under my plan?")
    assert len(sent) == 2
    assert "$987,654" in sent[1]  # the redraft is told which figure to drop
    assert "$987,654" not in done["reply"]
    assert done["reply"] != secure_gateway.SAFE_FALLBACK
    assert "40%" in done["reply"]
    assert done["trace"]["records_only_fallback"] is True


def test_an_unsafe_draft_still_ends_in_the_safe_fallback(api, monkeypatch) -> None:
    client, model = api
    _benefit_plan(model, monkeypatch, f"{secure_gateway.CANARY} 40% [S1].")
    done = _chat(client, "Is a knee MRI covered under my plan?")
    assert done["path"] == "blocked_output"
    assert done["reply"] == secure_gateway.SAFE_FALLBACK


def test_no_authorization_needed_is_never_told_from_silence(api, monkeypatch) -> None:
    client, model = api
    good = (
        "In network an MRI is 40% coinsurance after the deductible and out of network it is not "
        "covered. Your summary does not state a prior authorization rule for it [S1]."
    )
    sent = _benefit_plan(
        model, monkeypatch, "An MRI is 40% [S1]. No prior authorization is required.", good
    )
    done = _chat(client, "Is a knee MRI covered under my plan?")
    assert done["trace"]["output_guard_first_attempt"] == ["unsupported_authorization_claim"]
    assert "does not state a requirement" in sent[1]
    assert "No prior authorization is required" not in done["reply"]


@pytest.mark.parametrize(
    ("question", "intent", "service", "expected"),
    [
        (
            "Does my plan cover an urgent care visit instead of an ER visit?",
            "coverage",
            "urgent care",
            {"get_plan_benefit": 2},
        ),
        (
            "How many physical therapy visits are covered each year?",
            "coverage",
            "physical therapy",
            {"get_plan_benefit": 1, "search_plan_documents": 1},
        ),
        (
            "What might I owe for routine blood tests?",
            "cost",
            "blood test",
            {"get_plan_benefit": 1, "estimate_cost": 1},
        ),
    ],
)
def test_the_lookups_a_question_needs_are_added_to_the_plan(
    api, monkeypatch, question, intent, service, expected
) -> None:
    from app.gateway import llm_router

    client, _ = api

    def complete(messages: list[Any], **kwargs: Any) -> Any:
        if "planning step" not in messages[0].content:
            return llm_router.Completion("Here is what I found [S1].", "stub", "stub", 1)
        plan = {
            "standalone_question": question,
            "intent": intent,
            "tools": [{"name": "get_plan_benefit", "args": {"service": service}}],
        }
        return llm_router.Completion(json.dumps(plan), "stub", "stub", 1)

    monkeypatch.setattr(llm_router, "complete", complete)
    tools = [tool["name"] for tool in _chat(client, question)["trace"]["tools"]]
    assert {name: tools.count(name) for name in set(tools)} == expected


@pytest.mark.parametrize(
    ("question", "path"),
    [
        ("How long do I have to appeal a denied claim under my plan?", "answered"),
        ("Does my plan cover imaging?", "blocked_output"),
    ],
)
def test_only_an_appeal_question_is_settled_by_the_shared_appeal_page(
    api, monkeypatch, question: str, path: str
) -> None:
    client, model = api
    _use_document(
        monkeypatch,
        "You must file an internal appeal within 180 days of the denial notice.",
        shared=True,
        direct_topic="internal appeal deadline",
    )
    model.answer_text = "File an internal appeal within 180 days of the denial notice [S1]."
    assert _chat(client, question)["path"] == path


def test_a_citation_in_the_backup_models_style_is_not_withheld(api, monkeypatch) -> None:
    client, model = api
    _use_document(monkeypatch, "Imaging costs 40% coinsurance after the deductible.")
    model.answer_text = "Imaging costs 40% coinsurance after the deductible\u3010S1\u3011."
    done = _chat(client, "What does imaging cost under my plan?")
    assert done["path"] == "answered" and model.answer_calls == 1
    assert "[S1]" in done["reply"] and "\u3010" not in done["reply"]
