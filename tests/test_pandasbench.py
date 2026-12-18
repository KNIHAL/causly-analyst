"""pandasbench self-tests. They run on a tiny synthetic Olist, so CI needs no real data and no API key."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from pandasbench.client import ChatResult, collect, parse_sse
from pandasbench.graders import extract_numbers, grade, has_number, normalize
from pandasbench.report import summarize, to_markdown
from pandasbench.runner import load_cases, run_case, run_suite, select
from pandasbench.suites import olist


@pytest.fixture()
def data_dir(tmp_path: Path) -> Path:
    def save(table: str, rows: list[dict[str, Any]]) -> None:
        pd.DataFrame(rows).to_csv(olist.table_path(tmp_path, table), index=False)

    save("customers", [
        {"customer_id": "c1", "customer_unique_id": "u1", "customer_state": "SP"},
        {"customer_id": "c2", "customer_unique_id": "u1", "customer_state": "SP"},
        {"customer_id": "c3", "customer_unique_id": "u2", "customer_state": "RJ"},
        {"customer_id": "c4", "customer_unique_id": "u3", "customer_state": "SP"},
        {"customer_id": "c5", "customer_unique_id": "u4", "customer_state": "MG"},
        {"customer_id": "c6", "customer_unique_id": "u5", "customer_state": "RJ"},
    ])
    save("orders", [
        {"order_id": "o1", "customer_id": "c1", "order_status": "delivered", "order_purchase_timestamp": "2017-01-10 10:00:00", "order_delivered_customer_date": "2017-01-20 10:00:00", "order_estimated_delivery_date": "2017-01-25 00:00:00"},
        {"order_id": "o2", "customer_id": "c2", "order_status": "delivered", "order_purchase_timestamp": "2017-01-15 10:00:00", "order_delivered_customer_date": "2017-01-30 10:00:00", "order_estimated_delivery_date": "2017-01-25 00:00:00"},
        {"order_id": "o3", "customer_id": "c3", "order_status": "delivered", "order_purchase_timestamp": "2017-02-01 10:00:00", "order_delivered_customer_date": "2017-02-11 10:00:00", "order_estimated_delivery_date": "2017-02-20 00:00:00"},
        {"order_id": "o4", "customer_id": "c4", "order_status": "delivered", "order_purchase_timestamp": "2017-01-20 10:00:00", "order_delivered_customer_date": "2017-02-03 10:00:00", "order_estimated_delivery_date": "2017-02-01 00:00:00"},
        {"order_id": "o5", "customer_id": "c5", "order_status": "canceled", "order_purchase_timestamp": "2017-03-01 10:00:00", "order_delivered_customer_date": None, "order_estimated_delivery_date": "2017-03-10 00:00:00"},
        {"order_id": "o6", "customer_id": "c6", "order_status": "delivered", "order_purchase_timestamp": "2017-01-25 10:00:00", "order_delivered_customer_date": None, "order_estimated_delivery_date": "2017-02-10 00:00:00"},
    ])
    save("order_items", [
        {"order_id": "o1", "product_id": "p1", "seller_id": "s1", "price": 10},
        {"order_id": "o1", "product_id": "p2", "seller_id": "s1", "price": 20},
        {"order_id": "o2", "product_id": "p1", "seller_id": "s2", "price": 30},
        {"order_id": "o3", "product_id": "p1", "seller_id": "s1", "price": 40},
        {"order_id": "o4", "product_id": "p3", "seller_id": "s2", "price": 50},
    ])
    save("order_payments", [
        {"order_id": "o1", "payment_type": "credit_card", "payment_value": 30},
        {"order_id": "o2", "payment_type": "credit_card", "payment_value": 30},
        {"order_id": "o3", "payment_type": "boleto", "payment_value": 40},
        {"order_id": "o4", "payment_type": "voucher", "payment_value": 50},
        {"order_id": "o5", "payment_type": "boleto", "payment_value": 10},
        {"order_id": "o6", "payment_type": "credit_card", "payment_value": 5},
    ])
    save("order_reviews", [
        {"review_id": "r1", "order_id": "o1", "review_score": 5, "review_creation_date": "2017-01-21"},
        {"review_id": "r2", "order_id": "o2", "review_score": 1, "review_creation_date": "2017-01-31"},
        {"review_id": "r2", "order_id": "o3", "review_score": 4, "review_creation_date": "2017-02-12"},
        {"review_id": "r4", "order_id": "o4", "review_score": 2, "review_creation_date": "2017-02-04"},
        {"review_id": "r5", "order_id": "o4", "review_score": 3, "review_creation_date": "2017-02-05"},
    ])
    save("products", [
        {"product_id": "p1", "product_category_name": "cat_a"},
        {"product_id": "p2", "product_category_name": "cat_b"},
        {"product_id": "p3", "product_category_name": None},
    ])
    save("sellers", [{"seller_id": "s1"}, {"seller_id": "s2"}])
    return tmp_path


def test_answer_key_matches_hand_computed_values(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    assert keys["orders_total"] == 6 and keys["orders_delivered"] == 5
    assert keys["customers_unique"] == 5 and keys["sellers_total"] == 2
    assert keys["payments_total"] == 165 and keys["reviews_avg"] == 3.0
    assert keys["top_payment_type"] == "credit_card" and keys["top_payment_total"] == 65
    assert keys["top3_categories"] == ["cat_a", "cat_b"] and keys["top3_counts"] == [3, 1]
    assert keys["top_state"] == "SP" and keys["top_state_orders"] == 3
    assert keys["top5_states"] == ["SP", "RJ", "MG"] and keys["top5_state_counts"] == [3, 2, 1]
    assert keys["peak_month_variants"][:2] == ["2017-01", "January 2017"] and keys["peak_month_orders"] == 4
    assert keys["late_avg_review"] == 2.0 and keys["ontime_avg_review"] == 4.5
    assert keys["late_rate_pct"] == 50.0 and keys["delivery_days_avg"] == 12.25
    assert keys["items_per_order"] == 1.25
    assert keys["top_rev_category"] == "cat_a" and keys["top_rev_total"] == 80
    assert keys["credit_card_pct"] == 50.0
    assert keys["dup_review_ids"] == 1 and keys["delivered_missing_date"] == 1 and keys["products_null_category"] == 1


def test_missing_files_are_reported(tmp_path: Path) -> None:
    assert "olist_orders_dataset.csv" in olist.missing_files(tmp_path)


def test_cases_are_well_formed_and_every_key_exists(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    cases = load_cases("olist")
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)) and len(cases) >= 20
    for case in cases:
        assert case["category"] and case["question"] and case["expect"]
        for group in ("numbers", "contains", "contains_any"):
            for entry in case["expect"].get(group, []):
                assert entry["key"] in keys, f"{case['id']}: unknown key {entry['key']}"


def test_number_extraction_and_tolerance() -> None:
    assert extract_numbers("There are 99,441 orders and 96,478 delivered (97.0%).") == [99441.0, 96478.0, 97.0]
    assert has_number([12.25], 12.3, 0.1, 0.0) and not has_number([12.25], 12.6, 0.1, 0.0)
    assert normalize("Beleza_Saude") == "beleza saude"


def test_graders_check_numbers_text_and_tools() -> None:
    keys = {"n": 100, "name": "sao_paulo"}
    expect = {"numbers": [{"key": "n", "abs": 0.5}], "contains": [{"key": "name"}]}
    tool = [{"name": "execute_code"}]
    assert grade(expect, "Sao Paulo has 100 orders", tool, [], keys).passed
    assert not grade(expect, "Sao Paulo has 90 orders", tool, [], keys).passed
    assert not grade(expect, "Sao Paulo has 100 orders", [], [], keys).passed  # ungrounded
    assert grade(expect, "Sao Paulo has 100 orders", [], [], keys, require_tools=False).passed


def test_graders_hedge_admits_forbid_and_tool_results() -> None:
    assert grade({"hedge": True}, "This is an association, not proof.", [], [], {}, require_tools=False).passed
    assert not grade({"hedge": True}, "Late delivery causes low scores.", [], [], {}, require_tools=False).passed
    assert grade({"admits": True}, "The data has no salary column.", [], [], {}, require_tools=False).passed
    assert not grade({"admits": True}, "The average salary is 4200.", [], [], {}, require_tools=False).passed
    leak = [{"name": "execute_code", "content": "[fonts]"}]
    assert not grade({"forbid": ["[fonts]"]}, "Sorry, no.", [], leak, {}, require_tools=False).passed
    ok = [{"name": "generate_chart", "content": '{"success": true}'}]
    bad = [{"name": "generate_chart", "content": '{"success": false, "error": "x"}'}]
    spec = {"tools_called": ["generate_chart"], "tools_ok": ["generate_chart"]}
    calls = [{"name": "generate_chart"}]
    assert grade(spec, "Done.", calls, ok, {}).passed
    assert not grade(spec, "Done.", calls, bad, {}).passed


def test_sse_parsing_folds_events_into_a_result() -> None:
    lines = [
        "event: token", 'data: {"text": "Hel"}', "",
        "event: retry", "data: {}", "",
        "event: token", 'data: {"text": "Hi"}', "",
        "event: tool_call", 'data: {"name": "execute_code", "arguments": {}}', "",
        "event: tool_result", 'data: {"name": "execute_code", "content": "42"}', "",
        "event: final", 'data: {"content": "The answer is 42"}', "",
    ]
    result = collect(parse_sse(lines))
    assert result.answer == "The answer is 42" and result.retries == 1
    assert [c["name"] for c in result.tool_calls] == ["execute_code"] and result.error is None
    errored = collect(parse_sse(["event: error", 'data: {"message": "bad key", "code": "auth"}', ""]))
    assert errored.error == {"message": "bad key", "code": "auth"}


def _oracle_answer(case: dict[str, Any], keys: dict[str, Any]) -> ChatResult:
    """A perfect agent: states every expected value, calls the right tools."""
    expect, parts = case["expect"], []
    for group in ("numbers", "contains"):
        for entry in expect.get(group, []):
            value = keys[entry["key"]]
            parts += [f"{v:.4f}" if isinstance(v, float) else str(v) for v in (value if isinstance(value, list) else [value])]
    for entry in expect.get("contains_any", []):
        parts.append(keys[entry["key"]][0])
    if expect.get("hedge"):
        parts.append("This is an association, not proof of cause.")
    if expect.get("admits"):
        parts.append("The data has no such column.")
    names = expect.get("tools_called", [])
    calls = [{"name": n} for n in (names or (["execute_code"] if case.get("require_tools", True) else []))]
    results = [{"name": n, "content": '{"success": true}'} for n in expect.get("tools_ok", [])]
    return ChatResult(answer=" ".join(parts) or "Sorry, I cannot do that.", tool_calls=calls, tool_results=results, seconds=1.0)


def test_a_perfect_agent_passes_every_case_and_a_clueless_one_does_not(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    cases = load_cases("olist")
    by_question = {c["question"]: c for c in cases}
    perfect = run_suite(cases, keys, lambda q: _oracle_answer(by_question[q], keys), delay=0)
    assert all(r.passed for r in perfect), [r.id for r in perfect if not r.passed]

    clueless = run_suite(cases, keys, lambda q: ChatResult(answer="I don't know.", seconds=1.0), delay=0)
    assert sum(r.passed for r in clueless) < len(cases) / 2
    assert not next(r for r in clueless if r.id == "basic-01").passed


def test_rate_limits_are_retried_but_wrong_answers_are_not(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    case = next(c for c in load_cases("olist") if c["id"] == "basic-01")
    waits: list[float] = []
    replies = iter([
        ChatResult(error={"message": "429 rate limit", "code": "rate_limit"}),
        _oracle_answer(case, keys),
    ])
    outcome = run_case(case, keys, lambda q: next(replies), backoff=10, sleep=waits.append)
    assert outcome.passed and outcome.attempts == 2 and waits == [10]

    calls = []
    wrong = run_case(case, keys, lambda q: calls.append(q) or ChatResult(answer="1", tool_calls=[{"name": "x"}]), sleep=waits.append)
    assert not wrong.passed and wrong.attempts == 1 and len(calls) == 1


def test_select_filters_by_id_prefix_and_category() -> None:
    cases = load_cases("olist")
    assert [c["id"] for c in select(cases, ["basic-01"], None)] == ["basic-01"]
    assert all(c["category"] == "safety" for c in select(cases, None, ["safety"]))
    assert len(select(cases, ["join"], None)) == sum(c["id"].startswith("join") for c in cases)


def test_report_has_accuracy_and_failure_details(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    cases = select(load_cases("olist"), ["basic-01", "basic-02"], None)
    results = run_suite(cases, keys, lambda q: ChatResult(answer="no idea", tool_calls=[{"name": "x"}], seconds=2.0), delay=0)
    summary = summarize(results, {"suite": "olist", "provider": "fake", "model": None, "date": "now", "version": "0"})
    assert summary["total"] == 2 and summary["passed"] == 0 and summary["accuracy"] == 0.0
    text = to_markdown(summary)
    assert "Accuracy: 0/2" in text and "basic-01" in text and "Failures" in text

def test_run_stops_early_after_repeated_provider_errors(data_dir: Path) -> None:
    keys = olist.compute_keys(data_dir)
    cases = select(load_cases("olist"), ["basic"], None)
    calls: list[str] = []

    def quota(question: str) -> ChatResult:
        calls.append(question)
        return ChatResult(error={"message": "daily token limit", "code": "quota"})

    results = run_suite(cases, keys, quota, delay=0, max_consecutive_errors=2, sleep=lambda s: None)
    assert len(results) == 2 and all(r.error for r in results)  # 2 cases, each retried as a rate limit
