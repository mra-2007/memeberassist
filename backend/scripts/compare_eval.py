"""Compare a completed selected rerun with the same IDs in a saved baseline, offline."""

import argparse
import json
from pathlib import Path
from typing import Any


def _rows(report: dict[str, Any]) -> dict[str, Any]:
    rows = {row["id"]: row for row in report["testset"]}
    if len(rows) != len(report["testset"]) or report["run"]["label"].endswith("-partial"):
        raise ValueError("Comparison requires complete reports with unique IDs.")
    return rows


def _support(row: dict[str, Any]) -> tuple[int, int]:
    judge = row.get("judgement") or {}
    facts = judge.get("verdicts")
    if judge.get("error") or not facts or judge.get("item_id") != row["id"]:
        raise ValueError(f"Missing judgment for {row['id']}.")
    return sum(v["verdict"] == "supported" for v in facts), len(facts)


def _score(report: dict[str, Any], case: str) -> str:
    value = report.get("faithfulness", {}).get("per_item", {}).get(case)
    return "—" if value is None else f"{value:.3f}"


def compare(before: dict[str, Any], after: dict[str, Any]) -> str:
    """Keep application observations separate from changes to measurement inputs."""
    baseline, rerun = _rows(before), _rows(after)
    ids = after["run"].get("selected_ids")
    if not ids or sorted(ids) != sorted(rerun) or not rerun.keys() <= baseline.keys():
        raise ValueError("Expected the entire selected set in both reports.")
    if before["run"]["label"] == after["run"]["label"]:
        raise ValueError("Use different baseline and rerun labels.")
    lines = [
        "# Selected evaluation comparison",
        "",
        f"Before `{before['run']['label']}` → after `{after['run']['label']}` over {len(ids)} cases.",
        "Paths, tools and reply changes describe observed application output. "
        "Model variation and reseeding can also change a reply.",
        "The last column identifies changes to measurement inputs. "
        "A dash indicates no faithfulness score. Scores with different evidence coverage "
        "cannot establish an application improvement.",
        "",
        "| ID | Path | Tools | Masked reply | Supported facts | Faithfulness | Measurement changes |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    totals = [0, 0]
    for case in ids:
        old, new = baseline[case], rerun[case]
        support = [_support(old), _support(new)]
        for index, (count, total) in enumerate(support):
            totals[index] += int(count == total)
        changes = []
        if case == "T15":
            changes.append("seeded service date")
        for name, count in after.get("faithfulness_evidence", {}).get(case, {}).items():
            changes.append(f"{name} x {count}")
        tools = " → ".join(", ".join(row["tools"]) or "none" for row in (old, new))
        reply = "same" if old["reply_masked"] == new["reply_masked"] else "changed"
        facts = " → ".join(f"{a}/{b}" for a, b in support)
        lines.append(
            f"| {case} | {old['path']} → {new['path']} | {tools} | {reply} | {facts} | "
            f"{_score(before, case)} → {_score(after, case)} | {', '.join(changes) or '—'} |"
        )
    lines.extend(
        ["", f"All facts supported in {totals[0]}/{len(ids)} → {totals[1]}/{len(ids)} cases."]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        print(compare(json.loads(args.before.read_text()), json.loads(args.after.read_text())))
    except (KeyError, ValueError, OSError) as error:
        parser.error(str(error))
