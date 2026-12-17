"""Turn case results into a summary (JSON) and a readable report (Markdown)."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import Any

from pandasbench.runner import CaseResult


def _rate(passed: int, total: int) -> float:
    return round(100 * passed / total, 1) if total else 0.0


def summarize(results: list[CaseResult], meta: dict[str, Any]) -> dict[str, Any]:
    total = len(results)
    passed = sum(r.passed for r in results)
    groups: dict[str, dict[str, defaultdict]] = {"category": defaultdict(list), "difficulty": defaultdict(list)}
    for r in results:
        groups["category"][r.category].append(r)
        groups["difficulty"][r.difficulty].append(r)

    def table(bucket: dict[str, list[CaseResult]]) -> dict[str, dict[str, Any]]:
        return {k: {"passed": sum(x.passed for x in v), "total": len(v), "accuracy": _rate(sum(x.passed for x in v), len(v))} for k, v in bucket.items()}

    ungrounded = [r.id for r in results if any(c["name"] == "grounded" and not c["ok"] for c in r.checks)]
    return {
        "meta": meta,
        "total": total,
        "passed": passed,
        "accuracy": _rate(passed, total),
        "by_category": table(groups["category"]),
        "by_difficulty": table(groups["difficulty"]),
        "avg_seconds": round(sum(r.seconds for r in results) / total, 1) if total else 0,
        "avg_tool_calls": round(sum(len(r.tools) for r in results) / total, 1) if total else 0,
        "errors": [r.id for r in results if r.error],
        "ungrounded": ungrounded,
        "cases": [asdict(r) for r in results],
    }


def to_markdown(summary: dict[str, Any]) -> str:
    meta = summary["meta"]
    lines = [
        f"# pandasbench: {meta.get('suite', '?')}",
        "",
        f"- Provider / model: {meta.get('provider')} / {meta.get('model') or 'default'}",
        f"- Date: {meta.get('date')}",
        f"- pandasbench version: {meta.get('version')}",
        "",
        f"**Accuracy: {summary['passed']}/{summary['total']} ({summary['accuracy']}%)**",
        *([f"**Partial run: {summary['total']} of {meta['cases_selected']} selected cases ran (stopped after repeated errors).**"] if meta.get("cases_selected") and summary["total"] < meta["cases_selected"] else []),
        f"Average time per question: {summary['avg_seconds']} s. Average tool calls: {summary['avg_tool_calls']}.",
        "",
        "## By category",
        "| Category | Passed | Accuracy |",
        "|---|---|---|",
    ]
    for name, row in summary["by_category"].items():
        lines.append(f"| {name} | {row['passed']}/{row['total']} | {row['accuracy']}% |")
    lines += ["", "## By difficulty", "| Difficulty | Passed | Accuracy |", "|---|---|---|"]
    for name, row in summary["by_difficulty"].items():
        lines.append(f"| {name} | {row['passed']}/{row['total']} | {row['accuracy']}% |")
    lines += ["", "## Cases", "| Case | Result | Time | Tools |", "|---|---|---|---|"]
    for case in summary["cases"]:
        lines.append(f"| {case['id']} | {'PASS' if case['passed'] else 'FAIL'} | {case['seconds']} s | {len(case['tools'])} |")

    failed = [c for c in summary["cases"] if not c["passed"]]
    if failed:
        lines += ["", "## Failures"]
        for case in failed:
            lines += ["", f"### {case['id']}", f"Question: {case['question']}", ""]
            if case["error"]:
                lines.append(f"Runtime/model error: `{case['error']}`")
            for check in case["checks"]:
                if not check["ok"]:
                    lines.append(f"- failed `{check['name']}`: {check['detail']}")
            lines.append(f"Answer: {case['answer'][:400]!r}")
    if summary["ungrounded"]:
        lines += ["", f"Ungrounded (no tool calls): {', '.join(summary['ungrounded'])}"]
    return "\n".join(lines) + "\n"
