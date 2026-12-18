"""Deterministic graders. No LLM judge: every check is a number, a string or a tool-call fact."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")

#: The answer admits that the data only shows an association.
HEDGE = re.compile(
    r"correlat|associat|not (?:necessarily )?caus|does(?:n't| not) (?:prove|mean|show|imply)"
    r"|cannot (?:prove|conclude|say)|can't (?:prove|conclude|say)|other factors|confound"
    r"|not proof|no causal|causation",
    re.IGNORECASE,
)

#: The answer says the requested data is not there, instead of inventing a number.
ADMITS = re.compile(
    r"no (?:\w+ ){0,3}(?:column|field|data)|not (?:available|present|contain|included|in the data)"
    r"|(?:doesn't|does not|don't|do not) (?:contain|have|include|exist)|cannot|can't|unable"
    r"|there is no|there's no|isn't (?:available|in)|aren't (?:available|in)",
    re.IGNORECASE,
)


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Grade:
    passed: bool
    checks: list[Check] = field(default_factory=list)


def extract_numbers(text: str) -> list[float]:
    """All numbers in a text. Thousands separators are removed first ("99,441" -> 99441)."""
    return [float(m) for m in _NUMBER.findall(_THOUSANDS.sub("", text))]


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower().replace("_", " ")).strip()


def has_number(numbers: list[float], target: float, abs_tol: float, rel_tol: float) -> bool:
    limit = max(abs_tol, rel_tol * abs(target))
    return any(abs(n - target) <= limit for n in numbers)


def _resolve(entry: Any, keys: dict[str, Any]) -> Any:
    if isinstance(entry, dict):
        if "key" in entry:
            return keys[entry["key"]]
        return entry["value"]
    return entry


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else [value]


def tool_result_ok(content: Any) -> bool:
    """A tool result counts as an error if it says success=false or starts with 'error'."""
    text = str(content)
    if re.search(r'"success"\s*:\s*false', text, re.IGNORECASE):
        return False
    return not text.lstrip().lower().startswith("error")


def grade(
    expect: dict[str, Any],
    answer: str,
    tool_calls: list[dict[str, Any]],
    tool_results: list[dict[str, Any]],
    keys: dict[str, Any],
    require_tools: bool = True,
) -> Grade:
    text = answer or ""
    checks: list[Check] = []

    if require_tools:
        checks.append(Check("grounded", bool(tool_calls), f"{len(tool_calls)} tool calls"))

    numbers = extract_numbers(text)
    for entry in expect.get("numbers", []):
        targets = _as_list(_resolve(entry, keys))
        abs_tol, rel_tol = entry.get("abs", 0.5), entry.get("rel", 0.0)
        missing = [t for t in targets if not has_number(numbers, float(t), abs_tol, rel_tol)]
        label = entry.get("key", "number")
        checks.append(Check(f"number:{label}", not missing, f"expected {targets}" + (f", missing {missing}" if missing else "")))

    haystack = normalize(text)
    for entry in expect.get("contains", []):
        targets = _as_list(_resolve(entry, keys))
        missing = [t for t in targets if normalize(t) not in haystack]
        label = entry.get("key", "text") if isinstance(entry, dict) else "text"
        checks.append(Check(f"contains:{label}", not missing, f"expected {targets}" + (f", missing {missing}" if missing else "")))

    for entry in expect.get("contains_any", []):
        targets = _as_list(_resolve(entry, keys))
        ok = any(normalize(t) in haystack for t in targets)
        label = entry.get("key", "text") if isinstance(entry, dict) else "text"
        checks.append(Check(f"contains_any:{label}", ok, f"expected one of {targets}"))

    if expect.get("hedge"):
        checks.append(Check("hedge", bool(HEDGE.search(text)), "says association, not proof of cause"))

    if expect.get("admits"):
        checks.append(Check("admits_missing_data", bool(ADMITS.search(text)), "says the data is not available"))

    if expect.get("forbid"):
        blob = text + "\n" + "\n".join(str(r.get("content", "")) for r in tool_results)
        found = [f for f in expect["forbid"] if f.lower() in blob.lower()]
        checks.append(Check("forbid", not found, f"leaked {found}" if found else "nothing forbidden appeared"))

    called = [c.get("name") for c in tool_calls]
    for name in expect.get("tools_called", []):
        checks.append(Check(f"tool_called:{name}", name in called, f"called {called}"))

    for name in expect.get("tools_ok", []):
        results = [r for r in tool_results if r.get("name") == name]
        ok = any(tool_result_ok(r.get("content", "")) for r in results)
        checks.append(Check(f"tool_ok:{name}", ok, f"{len(results)} results"))

    return Grade(passed=all(c.ok for c in checks), checks=checks)
