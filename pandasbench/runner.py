"""Run cases, grade them, collect results."""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from pandasbench.client import ChatResult
from pandasbench.graders import grade

CASES_DIR = Path(__file__).resolve().parent / "cases"
_RATE_LIMIT = re.compile(r"rate.?limit|429|quota|too many requests", re.IGNORECASE)


@dataclass
class CaseResult:
    id: str
    category: str
    difficulty: str
    question: str
    passed: bool
    answer: str
    tools: list[str]
    seconds: float
    attempts: int
    checks: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


def load_cases(suite: str) -> list[dict[str, Any]]:
    path = CASES_DIR / f"{suite}.json"
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def select(cases: list[dict[str, Any]], only: list[str] | None, category: list[str] | None) -> list[dict[str, Any]]:
    chosen = cases
    if only:
        chosen = [c for c in chosen if any(c["id"] == o or c["id"].startswith(o) for o in only)]
    if category:
        chosen = [c for c in chosen if c["category"] in category]
    return chosen


def _is_rate_limited(result: ChatResult) -> bool:
    return bool(result.error) and bool(_RATE_LIMIT.search(json.dumps(result.error)))


def run_case(
    case: dict[str, Any],
    keys: dict[str, Any],
    ask: Callable[[str], ChatResult],
    max_attempts: int = 3,
    backoff: float = 30,
    sleep: Callable[[float], None] = time.sleep,
) -> CaseResult:
    """Ask one question in a fresh conversation. Rate limits are retried; wrong answers are not."""
    result = ChatResult()
    attempts = 0
    for attempts in range(1, max_attempts + 1):
        result = ask(case["question"])
        if _is_rate_limited(result) and attempts < max_attempts:
            sleep(backoff * attempts)
            continue
        break

    error = json.dumps(result.error) if result.error else None
    graded = grade(
        case.get("expect", {}),
        result.answer,
        result.tool_calls,
        result.tool_results,
        keys,
        require_tools=case.get("require_tools", True),
    )
    return CaseResult(
        id=case["id"],
        category=case["category"],
        difficulty=case.get("difficulty", "medium"),
        question=case["question"],
        passed=graded.passed and error is None,
        answer=result.answer,
        tools=[str(c.get("name")) for c in result.tool_calls],
        seconds=round(result.seconds, 2),
        attempts=attempts,
        checks=[asdict(c) for c in graded.checks],
        error=error,
    )


def run_suite(
    cases: list[dict[str, Any]],
    keys: dict[str, Any],
    ask: Callable[[str], ChatResult],
    delay: float = 8,
    on_result: Callable[[CaseResult], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    max_consecutive_errors: int = 2,
) -> list[CaseResult]:
    """Run cases in order. Stops early after `max_consecutive_errors` provider/runtime errors in a row
    (for example a daily token limit), so a partial run still yields a usable report."""
    results: list[CaseResult] = []
    errors_in_a_row = 0
    for index, case in enumerate(cases):
        outcome = run_case(case, keys, ask, sleep=sleep)
        results.append(outcome)
        errors_in_a_row = errors_in_a_row + 1 if outcome.error else 0
        if on_result:
            on_result(outcome)
        if max_consecutive_errors and errors_in_a_row >= max_consecutive_errors:
            break
        if delay and index < len(cases) - 1:
            sleep(delay)
    return results