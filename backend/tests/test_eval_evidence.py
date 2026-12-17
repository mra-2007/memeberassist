"""Offline evidence plumbing through the router observer and checkpoint."""

import json

import pytest

from app.gateway import llm_router
from app.gateway.llm_router import Message
from app.gateway.system_prompt import answer_prompt
from scripts.eval_harness import RouterSpy, Turn
from scripts.eval_limits import Checkpoint
from scripts.run_eval import _run_from_dict, faithfulness_contexts


def _prompt(data: dict) -> Message:
    return Message(
        "user", f"Member's question: cost?\n\n<tool_results>\n{json.dumps(data)}\n</tool_results>"
    )


def _turn(*names: str) -> Turn:
    trace = {
        "masked": "cost?",
        "reply_masked": "See the estimate [S1]",
        "models": [{"step": "answer"}],
        "tools": [{"name": name, "ok": True} for name in names],
        "passages": [{"text": "Plan page"}],
    }
    return Turn("original", 200, {"path": "answered", "trace": trace})


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.setattr(
        llm_router,
        "complete",
        lambda messages, **kw: llm_router.Completion("ok", "test", "test", 1),
    )
    spy = RouterSpy({"name": "Synthetic Person"})
    spy.install()
    try:
        yield spy
    finally:
        spy.remove()


def test_only_current_successful_answer_evidence_survives_resume(observer, tmp_path):
    system = Message("system", answer_prompt(detailed=False))
    old = _prompt({"estimate_cost": {"ok": True, "range": "old"}})
    llm_router.complete([system, old])
    current = _prompt(
        {
            "estimate_cost": [
                {"ok": True, "range": "$5"},
                {"ok": True, "range": "$10"},
                {"ok": False, "error": "failed"},
            ],
            "get_claim": {"ok": True, "claim": {"claim_id": "<CLAIM_1>", "status": "DENIED"}},
            "get_benefits_balance": {"ok": True, "member_accumulator": {"deductible_left": "$200"}},
            "search_plan_documents": {"ok": True, "searched_for": "unrelated search"},
            "draft_appeal_letter": {"ok": True, "letter": "private"},
        }
    )
    llm_router.complete(
        [
            system,
            old,
            Message("assistant", "previous reply"),
            current,
            Message("assistant", "(withheld)"),
            Message("user", "rewrite"),
        ]
    )
    turn = _turn("get_claim", "estimate_cost", "get_benefits_balance", "draft_appeal_letter")
    turn.tool_evidence = observer.take_evidence(turn)
    checkpoint = Checkpoint(tmp_path / "saved.json")
    checkpoint.testset_runs["T25"] = [turn.checkpoint()]
    checkpoint.save()
    loaded = Checkpoint.load(checkpoint.path)
    restored = _run_from_dict("T25", 1, loaded.testset_runs["T25"]).final
    contexts = faithfulness_contexts(restored)
    assert contexts[0] == "Plan page"
    assert [json.loads(row) for row in contexts[1:]] == [
        {"estimate_cost": {"ok": True, "range": "$5"}},
        {"estimate_cost": {"ok": True, "range": "$10"}},
        {"get_claim": {"ok": True, "claim": {"claim_id": "<CLAIM_1>", "status": "DENIED"}}},
        {"get_benefits_balance": {"ok": True, "member_accumulator": {"deductible_left": "$200"}}},
    ]
    assert not observer.take_evidence(_turn("estimate_cost"))
    restored.trace["passages"] = []
    assert faithfulness_contexts(restored) == []


def test_ignores_unrelated_calls_failures_and_unmasked_data(observer):
    system = Message("system", answer_prompt(detailed=True))
    prompt = _prompt({"get_claim": {"ok": True, "claim": {"status": "DENIED"}}})
    turn = _turn("get_claim")
    llm_router.complete([Message("system", "judge"), prompt])
    assert not observer.take_evidence(turn)
    llm_router.complete([system, prompt])
    assert not observer.take_evidence(_turn("estimate_cost"))
    llm_router.complete([system, Message("user", prompt.content + prompt.content)])
    assert not observer.take_evidence(turn)
    for value in ("CLM-12345", "Synthetic Person"):
        with pytest.raises(llm_router.UnmaskedTextError):
            llm_router.complete([system, _prompt({"get_claim": {"ok": True, "claim": value}})])
        assert not observer.take_evidence(turn)
    turn.tool_evidence = {
        "get_claim": [
            {"ok": True, "claim": {"id": "CLM-12345"}},
            {"ok": True, "email": "person@example.org"},
        ]
    }
    assert faithfulness_contexts(turn) == ["Plan page"]
    assert turn.checkpoint()["tool_evidence"] == {}


def test_chat_associates_only_the_final_turns_results(observer):
    from types import SimpleNamespace

    from scripts.eval_harness import EvalClient

    requests = iter(("$8", "$35"))

    def post(*args, **kwargs):
        amount = next(requests)
        llm_router.complete(
            [
                Message("system", answer_prompt(detailed=False)),
                _prompt({"estimate_cost": {"ok": True, "range": amount}}),
            ]
        )
        done = dict(_turn("estimate_cost").done, type="done", conversation_id=15)
        return SimpleNamespace(status_code=200, text="data: " + json.dumps(done))

    client = EvalClient()
    client.spy = observer
    client._client = SimpleNamespace(cookies={}, post=post)
    run = client.run_turns("case", ["first", "second"])
    assert run.conversation_id == 15
    assert "$8" in faithfulness_contexts(run.turns[0])[1]
    assert json.loads(faithfulness_contexts(run.final)[1]) == {
        "estimate_cost": {"ok": True, "range": "$35"}
    }
