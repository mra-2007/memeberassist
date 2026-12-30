"""The latency benchmark is saved as a file and separates provider failures."""

from __future__ import annotations

import json

from scripts import measure_latency


def _turn(total: int, attempts: list[dict]) -> dict:
    return {
        "round": 1,
        "question": "Is a knee MRI covered?",
        "from_documents": True,
        "path": "answered",
        "available": True,
        "total_ms": total,
        "wall_ms": total,
        "lost_to_providers_ms": measure_latency.lost_to_providers_ms(attempts),
        "stages_ms": {},
        "provider_attempts": attempts,
    }


def test_failed_calls_are_counted_apart_and_written_to_disk(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(measure_latency, "RESULTS_DIR", tmp_path)
    failed = {"stage": "answer", "provider": "gemini", "ms": 30_000, "outcome": "retryable_error"}
    good = {"stage": "answer", "provider": "groq", "ms": 3_000, "outcome": "answered"}
    turns = [_turn(35_000, [failed, good]), _turn(4_000, [good | {"quota_wait_ms": 500}])]
    json_path, md_path = measure_latency.save_report({"timestamp": "20260101T000000Z"}, turns)
    summary = json.loads(json_path.read_text())["summary"]
    assert summary["document_questions"]["p90_ms"] == 35_000
    assert summary["document_questions_without_failed_calls"]["p90_ms"] == 5_000
    assert summary["failed_provider_calls"] == 1
    assert summary["providers_that_answered"] == ["groq"]
    assert "30000 (retryable_error)" in md_path.read_text()
