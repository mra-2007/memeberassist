"""Provider/refill cards in the done event, and the appeal-claim pin.

Plumbing only: a bare ``_Run`` with hand-built tool executions, so no
database and no model are needed.
"""

from __future__ import annotations

from typing import Any

from app.gateway.secure_gateway import _Run
from app.gateway.tool_registry import Execution, ToolResult

PROVIDER = {"name": "Dr A", "specialty": "Cardiology", "city": "Dallas",
            "phone": None, "in_network": True}  # fmt: skip
REFILL = {"drug_name": "Metformin", "last_fill": "2026-11-01", "next_due": "2026-12-01",
          "days_until_due": -10, "status": "overdue"}  # fmt: skip


def _run(name: str, data: dict[str, Any], ok: bool = True) -> Execution:
    return Execution(
        name=name, ok=ok, result=data, raw=ToolResult(ok=ok, data=data), args_masked={}
    )


def _bare(executions: list[Execution] = (), masked: str = "") -> _Run:  # type: ignore[assignment]
    run = _Run.__new__(_Run)
    run.executions = list(executions)
    run.masked = masked
    run.trace = {}
    return run


def test_provider_and_refill_results_become_cards() -> None:
    run = _bare([
        _run("find_provider", {"providers": [PROVIDER], "count": 1}),
        _run("get_my_refills", {"refills": [REFILL], "count": 1}),
    ])  # fmt: skip
    assert run._cards() == {"providers": [PROVIDER], "refills": [REFILL]}


def test_no_cards_when_the_tools_did_not_run_or_failed() -> None:
    assert _bare([_run("get_claim", {"claim": {}})])._cards() == {}
    assert _bare([_run("find_provider", {}, ok=False)])._cards() == {}


def test_empty_result_still_gives_an_empty_card_list() -> None:
    run = _bare([_run("get_my_refills", {"refills": [], "count": 0})])
    assert run._cards() == {"refills": []}


def test_appeal_uses_the_claim_the_member_named() -> None:
    run = _bare(masked="Draft an appeal letter for claim <CLAIM_3>.")
    assert run._pin_appeal_claim({"claim_ref": "<CLAIM_1>"}) == {"claim_ref": "<CLAIM_3>"}
    assert run.trace["appeal_claim_pinned"] == {"model": "<CLAIM_1>", "used": "<CLAIM_3>"}
    assert run._pin_appeal_claim({"which": "latest_denied"}) == {"claim_ref": "<CLAIM_3>"}


def test_appeal_args_untouched_without_exactly_one_named_claim() -> None:
    args = {"which": "latest_denied"}
    assert (
        _bare(masked="Draft an appeal for my latest denied claim.")._pin_appeal_claim(args) == args
    )
    two = _bare(masked="Appeal <CLAIM_1> or <CLAIM_2>?")
    assert two._pin_appeal_claim({"claim_ref": "<CLAIM_2>"}) == {"claim_ref": "<CLAIM_2>"}
