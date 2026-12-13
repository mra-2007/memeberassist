"""Phase 16 — sentiment tracking.

The first part checks the rolling score, mood and escalation rule as plain
arithmetic (no model, no database). The second part runs scripted
conversations through the real chat API with the emotion model and the LLM
stubbed: an angry conversation escalates to a person, a calm one does not.
It needs the seeded database and skips cleanly without it.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.services import sentiment
from tests.test_gateway_api import _chat, _seeded, api  # noqa: F401  (shared fixture)

# ---- the arithmetic ---------------------------------------------------------


def test_rolling_score_weights_recent_messages() -> None:
    assert sentiment.rolling_score([]) == 0.0
    assert sentiment.rolling_score([0.4]) == 0.4
    assert sentiment.rolling_score([0.0, 1.0]) == 0.5
    assert sentiment.rolling_score([0.0, 0.0, 1.0]) > sentiment.rolling_score([1.0, 0.0, 0.0])


def test_mood_levels() -> None:
    assert sentiment.mood(0.05) == sentiment.CALM
    assert sentiment.mood(0.4) == sentiment.TENSE
    assert sentiment.mood(0.8) == sentiment.FRUSTRATED


def test_tone_only_changes_when_the_member_is_not_calm() -> None:
    assert sentiment.tone_instruction(sentiment.CALM) is None
    assert "acknowledges" in (sentiment.tone_instruction(sentiment.TENSE) or "")
    assert "apology" in (sentiment.tone_instruction(sentiment.FRUSTRATED) or "")


def test_calm_conversation_never_escalates() -> None:
    assert not sentiment.should_escalate([0.02, 0.05, 0.01, 0.1, 0.03])


def test_one_outburst_in_a_calm_conversation_does_not_escalate() -> None:
    assert not sentiment.should_escalate([0.05, 0.9])
    assert not sentiment.should_escalate([0.05, 0.05, 0.9])


def test_two_very_angry_messages_escalate_as_before() -> None:
    assert sentiment.should_escalate([0.7, 0.8])


def test_rising_irritation_escalates_sooner() -> None:
    # Mean of the last two is 0.525: under the 0.6 core bar, but the
    # conversation was already tense, so the bar is lower.
    scores = [0.2, 0.5, 0.55]
    assert sum(scores[-2:]) / 2 < 0.6
    assert sentiment.escalation_threshold(scores) == pytest.approx(0.45)
    assert sentiment.should_escalate(scores)


def test_snapshot_shape() -> None:
    snap = sentiment.snapshot([0.2, 0.5]).as_dict()
    assert set(snap) == {"rolling_frustration", "mood", "escalation_threshold"}
    assert snap["mood"] == sentiment.TENSE


# ---- scripted conversations through the API ---------------------------------

ANGRY = [
    ("Can you check my latest claim?", 0.2),
    ("Why is my claim still not sorted, this is annoying", 0.5),
    ("This claim mess is ridiculous, nobody ever helps", 0.55),
]
CALM = [
    ("Hi, could you look at my latest claim?", 0.03),
    ("Thanks. What about my other claim?", 0.02),
    ("Great, and one more claim question please", 0.05),
]


@pytest.fixture
def scripted(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, isolated_db: None
) -> Any:
    """The chat API with the emotion model replaced by a lookup table."""
    from app.ai import signals

    chat_api = request.getfixturevalue("api")

    table = dict(ANGRY + CALM)
    assert len(table) == len(ANGRY) + len(CALM), "script texts must be unique"
    monkeypatch.setattr(signals, "score_emotion", lambda text: ("anger", table.get(text, 0.0)))
    return chat_api


def _run(scripted: Any, script: list[tuple[str, float]]) -> list[dict[str, Any]]:
    client, _ = scripted
    done: list[dict[str, Any]] = []
    conversation = None
    for text, _score in script:
        event = _chat(client, text, conversation)
        conversation = event["conversation_id"]
        done.append(event)
    return done


db = pytest.mark.skipif(not _seeded(), reason="database not seeded")


@db
def test_scripted_angry_conversation_escalates(scripted: Any) -> None:
    done = _run(scripted, ANGRY)
    assert all(d["handoff_id"] is None for d in done[:-1])
    assert done[-1]["handoff_id"], done[-1]["path"]
    assert done[-1]["trace"]["signals"]["mood"] == sentiment.TENSE


@db
def test_scripted_calm_conversation_does_not_escalate(scripted: Any) -> None:
    done = _run(scripted, CALM)
    assert all(d["handoff_id"] is None for d in done)
    assert done[-1]["trace"]["signals"]["mood"] == sentiment.CALM


@db
def test_tense_member_gets_a_softer_tone(scripted: Any) -> None:
    _client, stub = scripted
    before = len(stub.seen)
    _run(scripted, ANGRY[:2])
    assert any("Tone: the member sounds" in text for text in stub.seen[before:])
