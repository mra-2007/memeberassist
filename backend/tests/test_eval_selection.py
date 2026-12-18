"""Offline tests of selection through the CLI runner and report comparison."""

import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from scripts import eval_data, run_eval
from scripts.compare_eval import compare
from scripts.eval_harness import ItemRun, RouterSpy, Turn
from scripts.eval_limits import Checkpoint


def test_selected_run_is_fresh_and_resume_is_bound_to_exact_ids(tmp_path, monkeypatch):
    answers, judgments = [], []
    seed = {"seed_date": "2026-12-13"}
    baseline = tmp_path / "checkpoint-final.json"
    baseline.write_text('{"selected_ids": []}')
    original = baseline.read_bytes()
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(run_eval, "missing_index_files", lambda: [])
    monkeypatch.setattr(run_eval, "synthetic_identifiers", lambda: ({}, None))
    monkeypatch.setattr(eval_data, "validate_database", lambda **kwargs: seed)
    monkeypatch.setattr(eval_data, "reseed_database", lambda: pytest.fail("unexpected reseed"))
    monkeypatch.setenv("TRACE_PASSAGES", "true")
    monkeypatch.setattr(
        run_eval,
        "_environment",
        lambda: {
            "main_chain": [],
            "gemini_main_model": "",
            "groq_main_model": "",
            "ner_backend": "",
            "index": {},
            "confidence_threshold": 0,
            "database_backend": "postgresql",
        },
    )

    def ask(item_id, turns):
        answers.append(item_id)
        turn = Turn(
            "q", 200, {"path": "answered", "trace": {"masked": "q", "reply_masked": "reply"}}
        )
        return ItemRun(item_id, len(answers), [turn])

    def judge(item, run):
        if item["id"] == "T03" and not interrupted.pop():
            raise KeyboardInterrupt
        judgments.append(item["id"])
        return run_eval.Judgement(
            item["id"],
            [run_eval.FactVerdict(f, "supported") for f in run.masked_facts],
            model="offline",
        )

    interrupted = [True, False]
    client = SimpleNamespace(spy=RouterSpy(), warm_seconds=0, run_turns=ask)
    monkeypatch.setattr(run_eval, "EvalClient", lambda **kwargs: nullcontext(client))
    monkeypatch.setattr(run_eval, "judge_item", judge)
    monkeypatch.setattr(run_eval, "_mask_expected_facts", lambda facts, *args: facts)
    args = ["--only", "testset", "--no-ragas", "--pace", "0", "--label", "targeted"]
    selected = [*args, "--ids", "T03,T01"]
    assert run_eval.main(selected) == 3
    path = tmp_path / "checkpoint-targeted.json"
    saved = Checkpoint.load(path)
    assert saved.selected_ids == ["T01", "T03"]
    assert set(saved.judgements) == {"T01"}
    assert answers == ["T01", "T03"]
    snapshot = path.read_bytes()
    assert run_eval.main([*args, "--resume"]) == 2
    assert run_eval.main([*args, "--ids", "T01,T02", "--resume"]) == 2
    assert run_eval.main([*selected, "--reseed"]) == 2
    assert run_eval.main([*selected, "--label", "final", "--reseed"]) == 2
    assert path.read_bytes() == snapshot
    assert run_eval.main([*args, "--ids", "T01,T03", "--resume"]) == 0
    assert answers == judgments == ["T01", "T03"]
    report = json.loads(next(tmp_path.glob("*Z-targeted.json")).read_text())
    assert report["run"]["selected_ids"] == ["T01", "T03"]
    assert [r["id"] for r in report["testset"]] == ["T01", "T03"]
    assert baseline.read_bytes() == original


@pytest.mark.parametrize(
    "args",
    [
        ["--ids", "T01"],
        ["--ids", "T99", "--label", "valid"],
        ["--ids", "T01", "--label", "../final"],
    ],
)
def test_invalid_selection_is_refused_before_execution(args):
    with pytest.raises(SystemExit) as error:
        run_eval.main(["--only", "testset", *args])
    assert error.value.code == 2


def test_compare_uses_matching_ids_and_separates_evidence_changes():
    def row(case):
        return {
            "id": case,
            "path": "answered",
            "tools": ["get_claim"],
            "reply_masked": "private",
            "judgement": {"item_id": case, "verdicts": [{"verdict": "missing"}]},
        }

    before = {"run": {"label": "final"}, "testset": [row("T01"), row("T15"), row("T18")]}
    after = {
        "run": {"label": "targeted", "selected_ids": ["T15", "T18"]},
        "testset": [row("T18"), row("T15")],
        "faithfulness_evidence": {"T18": {"get_claim": 1}},
    }
    text = compare(before, after)
    assert "T01" not in text and "private" not in text
    assert "seeded service date" in text and "get_claim x 1" in text
    assert "0/2 → 0/2" in text
    after["testset"].pop()
    with pytest.raises(ValueError, match="entire selected set"):
        compare(before, after)
