"""No code the model sends the gateway may ever be shown to a member.

The language model and the tools are stubbed: these tests check what the server
does with a reply, whatever the question was about.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.gateway.output_guard import check_output
from app.gateway.vault import Vault
from tests.test_clarify import _member_conversation
from tests.test_clarify import db as db  # the in-memory database fixture


def _failures(reply: str, **options: Any) -> tuple[str, ...]:
    return check_output(
        reply, vault=Vault(), canary="c-1", source_labels=["S1"], source_urls=[],
        require_citation=False, **options,
    ).failures  # fmt: skip


@pytest.mark.parametrize(
    "reply",
    [
        "UNCERTAIN NOT_FOUND",
        "UNCERTAIN PARTIAL\n[S1.U1]",
        "The plan does not say.\n\nUNCERTAIN NOT_FOUND",
        "**UNCERTAIN** PARTIAL",
        "PARTIAL\nYou pay 40% [S1].",
        "Status: not_found.",
        "You pay 40% (S1.U2).",
    ],
)
def test_the_guard_refuses_every_internal_marker(reply: str) -> None:
    assert _failures(reply) == ("internal_marker",)
    assert _failures(reply, markers_allowed=True) == ()


@pytest.mark.parametrize(
    "reply",
    [
        "I couldn't find this in your plan documents.",
        "It is uncertain whether this is covered. Partial coverage is possible [S1].",
        "Your claim was not found to be payable, and a partial payment was made.",
    ],
)
def test_ordinary_words_are_not_markers(reply: str) -> None:
    assert _failures(reply) == ()


RULES = [
    {"network": "in_network", "covered": True, "coinsurance": "35%", "copay": None,
     "after_deductible": True, "cost_sharing_type": "coinsurance_after_deductible"},
    {"network": "out_of_network", "covered": False, "coinsurance": "100%",
     "cost_sharing_type": "not_covered"},
]  # fmt: skip


@pytest.fixture
def ask(db: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Ask one cost question with scripted drafts and, optionally, a benefit on record."""
    from app.config import get_settings
    from app.gateway import llm_router, secure_gateway
    from app.gateway.tool_registry import Execution, ToolResult

    monkeypatch.setattr(get_settings(), "local_guard_models", False)
    monkeypatch.setattr(get_settings(), "search_prefetch", False)
    user, conversation = _member_conversation(db)

    def run(*drafts: str, on_record: bool) -> tuple[dict[str, Any], int]:
        answers: list[str] = []

        def complete(messages: list[Any], **_: Any) -> Any:
            if "planning step" in messages[0].content:
                text = json.dumps(
                    {
                        "standalone_question": "What would crutches cost me?",
                        "intent": "cost",
                        "tools": [{"name": "get_plan_benefit", "args": {"service": "crutches"}}],
                    }
                )
            else:
                text = drafts[min(len(answers), len(drafts) - 1)]
                answers.append(text)
            return llm_router.Completion(text, "stub", "stub", 1)

        def execute(name: str, args: Any, _ctx: Any) -> Any:
            found = on_record and name == "get_plan_benefit"
            row = {"service_asked": "crutches", "plan_benefit": "Equipment", "rules": RULES}
            result = row if found else {"error": "no match"}
            return Execution(name, found, result, ToolResult(ok=found), args or {})

        monkeypatch.setattr(llm_router, "complete", complete)
        monkeypatch.setattr(secure_gateway, "execute", execute)
        *_, done = secure_gateway.handle_message(
            db=db, user=user, conversation=conversation, text="What would crutches cost me?"
        )
        return done, len(answers)

    yield run
    secure_gateway.reset_states()


@pytest.mark.parametrize("draft", ["UNCERTAIN NOT_FOUND", "UNCERTAIN PARTIAL\n[S1.U1]"])
def test_a_marker_on_a_cost_question_becomes_the_members_own_record(ask: Any, draft: str) -> None:
    done, calls = ask(draft, on_record=True)
    assert done["path"] == "answered" and calls == 1
    assert "35%" in done["reply"] and "not covered" in done["reply"]
    assert _failures(done["reply"]) == ()


def test_a_marker_with_nothing_on_record_becomes_plain_words(ask: Any) -> None:
    done, _ = ask("UNCERTAIN NOT_FOUND", on_record=False)
    assert done["path"] == "not_found" and done["offer_human"] is True
    assert done["reply"].startswith("I couldn't find this in your plan documents.")


def test_a_marker_inside_a_sentence_is_redrafted(ask: Any) -> None:
    good = "In network you pay 35% after the deductible. Out of network it is not covered."
    done, calls = ask("It may be covered. UNCERTAIN PARTIAL", good, on_record=True)
    assert calls == 2
    assert "35%" in done["reply"] and "UNCERTAIN" not in done["reply"]


def test_a_marker_in_both_drafts_still_never_reaches_the_member(ask: Any) -> None:
    done, calls = ask("It may be covered. UNCERTAIN PARTIAL", on_record=False)
    assert calls == 2
    assert done["path"] == "blocked_output" and "UNCERTAIN" not in done["reply"]
