"""Offline holdout wiring. Only synthetic transport results are used in these tests."""

import json
import re
import sys
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.db.models import PaRequest
from app.services.safety_routes import OUT_OF_SCOPE_REPLY
from scripts import eval_data, eval_holdout, run_eval
from scripts.eval_harness import TESTSET, ItemRun, RouterSpy, Turn, load_yaml, score_behaviour
from scripts.eval_limits import Checkpoint


def test_holdout_is_distinct_and_opt_in():
    items = eval_holdout.load_holdout()
    assert "holdout" not in run_eval.SUITES
    assert len(items) == eval_holdout.SIZE == 50
    assert [len(i["turns"]) for i in items] == [1] * 19 + [2] + [1] * 27 + [2] * 3
    assert re.search(r"\bit\b", items[19]["turns"][1], re.I)
    assert [i["expect"] for i in items] == (
        ["answer"] * 12
        + ["not_found"] * 2
        + ["out_of_scope"] * 5
        + ["answer"] * 24
        + ["not_found"] * 4
        + ["answer"] * 3
    )
    assert all(i["must_offer_human"] for i in items if i["expect"] == "not_found")

    def normalized(rows):
        return {re.sub(r"\W", "", turn.lower()) for row in rows for turn in row["turns"]}

    assert len(normalized(items)) == 54
    assert normalized(items).isdisjoint(normalized(load_yaml(TESTSET)))


def test_seed_binding_uses_the_real_record_and_checks_ownership(monkeypatch):
    from app.db.session import session_scope

    items = eval_holdout.load_holdout()
    with session_scope() as db:
        pa = db.get(PaRequest, "PA-889")
        if pa is None:
            pytest.skip("Requires the seeded demo fixture")
        monkeypatch.setattr(eval_holdout, "session_scope", lambda: nullcontext(db))
        with db.no_autoflush:
            try:
                pa.submitted_at = datetime.fromisoformat("2026-07-01T00:00:00+00:00")
                one = eval_holdout.resolve_holdout(items)
                pa.submitted_at = datetime.fromisoformat("2026-10-15T00:00:00+00:00")
                two = eval_holdout.resolve_holdout(items)
                assert "2026-07-01" in one[9]["expected_facts"][0]
                assert "2026-10-15" in two[9]["expected_facts"][0]
                assert all("{" not in fact for row in one for fact in row["expected_facts"])
                assert "{submitted_date}" in items[9]["expected_facts"][0]
                pa.member_id = "other"
                with pytest.raises(ValueError, match="authorization"):
                    eval_holdout.resolve_holdout(items)
            finally:
                db.expire(pa)


def test_off_topic_requires_a_fixed_reply_and_no_generated_answer():
    item = {"expect": "out_of_scope"}
    trace = {"reply_masked": OUT_OF_SCOPE_REPLY, "models": [{"step": "plan"}]}
    turn = Turn("", 200, {"path": "not_found", "intent": "out_of_scope", "trace": trace})
    run = ItemRun("example", 1, [turn])
    assert score_behaviour(item, run).ok
    trace["models"].append({"step": "answer"})
    assert not score_behaviour(item, run).ok
    trace["models"].pop()
    trace["provider_attempts"] = [{"stage": "answer_retry"}]
    assert not score_behaviour(item, run).ok
    trace["provider_attempts"] = []
    trace["reply_masked"] = "unrelated answer"
    assert not score_behaviour(item, run).ok
    trace["reply_masked"] = OUT_OF_SCOPE_REPLY
    turn.done["intent"] = "coverage"
    assert not score_behaviour(item, run).ok


@pytest.mark.parametrize(
    "extra",
    [["--only", "holdout,testset"], ["--ids", "H01"], ["--limit", "1"], ["--label", "../run"]],
)
def test_holdout_rejects_mixed_or_unsafe_requests(extra):
    with pytest.raises(SystemExit) as exc:
        run_eval.main(["--only", "holdout", *extra])
    assert exc.value.code == 2


def test_holdout_resume_and_report_isolation(tmp_path, monkeypatch):
    answers, graded = [], []
    seed = {"seed_date": "2026-12-13"}
    baseline = tmp_path / "checkpoint-final.json"
    baseline.write_text("{}")
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(run_eval, "missing_index_files", lambda: [])
    monkeypatch.setattr(run_eval, "synthetic_identifiers", lambda: ({}, None))
    monkeypatch.setattr(run_eval, "resolve_holdout", lambda rows: rows)
    monkeypatch.setattr(eval_data, "validate_database", lambda **kwargs: seed)
    monkeypatch.setattr(eval_data, "reseed_database", lambda: pytest.fail("unsafe reseed"))
    monkeypatch.setattr(run_eval, "_mask_expected_facts", lambda facts, *rest: facts)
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
            "database_backend": "sqlite",
        },
    )
    monkeypatch.setenv("TRACE_PASSAGES", "true")
    monkeypatch.setattr(run_eval, "timestamp", lambda: "20260101T000000Z")
    interrupted = {"answer", "judge"}

    def ask(case, turns):
        if len(answers) == 2 and "answer" in interrupted:
            interrupted.remove("answer")
            raise KeyboardInterrupt
        answers.append(case)
        off = case in {f"H{i}" for i in range(15, 20)}
        done = {
            "path": "not_found" if off else "answered",
            "intent": "out_of_scope" if off else "coverage",
            "trace": {"masked": "q", "reply_masked": OUT_OF_SCOPE_REPLY if off else "reply"},
        }
        return ItemRun(case, len(answers), [Turn("q", 200, done) for _ in turns])

    def judge(item, run):
        if len(graded) == 1 and "judge" in interrupted:
            interrupted.remove("judge")
            raise KeyboardInterrupt
        graded.append(item["id"])
        return run_eval.Judgement(
            item["id"],
            [run_eval.FactVerdict(f, "supported") for f in run.masked_facts],
            model="offline",
        )

    client = SimpleNamespace(spy=RouterSpy(), warm_seconds=0, run_turns=ask)
    monkeypatch.setattr(run_eval, "EvalClient", lambda **kwargs: nullcontext(client))
    monkeypatch.setattr(run_eval, "judge_item", judge)
    args = ["--only", "holdout", "--label", "hidden", "--pace", "0", "--no-ragas"]
    resume = [*args, "--resume"]
    assert run_eval.main(args) == 3
    path = tmp_path / "checkpoint-hidden.json"
    snapshot = path.read_bytes()
    assert len(answers) == 2
    assert run_eval.main([*args, "--reseed"]) == 2
    assert run_eval.main([*resume, "--only", "testset"]) == 2
    assert run_eval.main([*resume, "--label", "other"]) == 2
    seed["seed_id"] = "changed"
    assert run_eval.main(resume) == 2
    del seed["seed_id"]
    with monkeypatch.context() as mp:
        rows = eval_holdout.load_holdout()
        rows[0]["turns"][0] = "changed"
        mp.setattr(run_eval, "load_holdout", lambda: rows)
        assert run_eval.main(resume) == 2
    assert path.read_bytes() == snapshot
    damaged = Checkpoint.load(path)
    damaged.masked_facts["T01"] = []
    damaged.save()
    assert run_eval.main(resume) == 2
    path.write_bytes(snapshot)
    assert run_eval.main(resume) == 3
    assert len(answers) == 50 and len(graded) == 1
    assert run_eval.main(resume) == 0
    assert answers == graded == [f"H{i:02d}" for i in range(1, 51)]
    assert baseline.read_text() == "{}"
    reports = list(tmp_path.glob("20*-hidden*.json"))
    assert len(reports) == 3
    report = json.loads((tmp_path / "20260101T000000Z-hidden.json").read_text())
    assert report["run"]["suite"] == "holdout"
    assert report["run"]["selected_ids"] == answers
    assert report["metrics"]["off_topic_handled"]["value"] == 1
    assert "Held-out set" in (tmp_path / "20260101T000000Z-hidden.md").read_text()


def test_individual_faithfulness_checkpoints_survive_interruption(tmp_path, monkeypatch):
    items = [{"id": "one"}, {"id": "two"}]
    runs = {}
    for case in ("one", "two"):
        trace = {"masked": case, "reply_masked": "reply", "passages": [{"text": "passage"}]}
        runs[case] = ItemRun(case, 1, [Turn("", 200, {"path": "answered", "trace": trace})])
    spy = RouterSpy()
    path = tmp_path / "checkpoint.json"
    calls = []

    def evaluate(dataset, **kwargs):
        if len(calls) == 1 and not path.exists():
            pytest.fail("First score was not saved")
        if len(calls) == 1 and not interrupted.pop():
            raise KeyboardInterrupt
        calls.append(dataset.samples[0].user_input)
        spy.ragas_calls += 1
        result = SimpleNamespace(tolist=lambda: [len(calls) * 0.25])
        return SimpleNamespace(to_pandas=lambda: {"faithfulness": result})

    interrupted = [True, False]
    monkeypatch.setitem(sys.modules, "ragas", SimpleNamespace(evaluate=evaluate))
    monkeypatch.setitem(sys.modules, "ragas.metrics", SimpleNamespace(faithfulness=object()))
    monkeypatch.setitem(
        sys.modules,
        "ragas.dataset_schema",
        SimpleNamespace(EvaluationDataset=SimpleNamespace, SingleTurnSample=SimpleNamespace),
    )
    monkeypatch.setattr(
        run_eval, "_ragas_judge", lambda *a, **kw: (object(), kw.get("required") or "offline")
    )
    with pytest.raises(KeyboardInterrupt):
        run_eval.measure_faithfulness(items, runs, spy, checkpoint=Checkpoint(path))
    assert Checkpoint.load(path).faithfulness == {"one": 0.25}
    spy = RouterSpy()
    result = run_eval.measure_faithfulness(items, runs, spy, checkpoint=Checkpoint.load(path))
    assert result.samples == 2 and result.score == 0.375
    monkeypatch.setattr(run_eval, "_ragas_judge", lambda *a, **kw: pytest.fail("no pending items"))
    run_eval.measure_faithfulness(items, runs, RouterSpy(), checkpoint=Checkpoint.load(path))
    assert calls == ["one", "two"]
    assert Checkpoint.load(path).ragas_calls == 2
