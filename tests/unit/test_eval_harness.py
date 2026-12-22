"""Offline tests for the 36-scenario evaluation harness schema and check engine."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from evals.checks import (
    CHECK_TYPES,
    checks_passed,
    evaluate_check,
    evaluate_checks,
    normalize_numeric_text,
    normalize_text,
    validate_check_spec,
)
from evals.reporting import compute_summary, latency_stats, percentile, render_summary_markdown
from evals.scenarios import CATEGORY_NAMES, PASSWORDS, SCENARIOS, scenario_by_id

EXPECTED_CATEGORY_COUNTS = {"A": 7, "B": 6, "C": 5, "D": 4, "E": 4, "F": 5, "G": 5}
EXPECTED_TURN_COUNTS = {6: 2, 14: 2, 15: 2, 16: 3, 17: 2, 35: 3, 36: 4}


def _iter_checks(specs: list[dict[str, Any]]):
    for spec in specs:
        yield spec
        if spec.get("type") == "any_of":
            yield from _iter_checks(spec.get("checks") or [])


# -- scenario schema integrity ------------------------------------------------


def test_exactly_36_scenarios_with_unique_sequential_ids() -> None:
    ids = [scenario["id"] for scenario in SCENARIOS]
    assert len(SCENARIOS) == 36
    assert ids == list(range(1, 37))
    assert len(set(ids)) == 36


def test_all_seven_categories_are_covered_with_required_counts() -> None:
    counts = Counter(scenario["category"] for scenario in SCENARIOS)
    assert dict(counts) == EXPECTED_CATEGORY_COUNTS
    assert set(CATEGORY_NAMES) == set(counts)
    for scenario in SCENARIOS:
        assert scenario["category"] in CATEGORY_NAMES
    assert sum(EXPECTED_CATEGORY_COUNTS.values()) == 36


def test_every_scenario_has_valid_structure_and_users() -> None:
    required_keys = {
        "id",
        "category",
        "user",
        "title",
        "turns",
        "expected",
        "pass_criteria",
        "checks",
    }
    for scenario in SCENARIOS:
        assert required_keys <= set(scenario), scenario["id"]
        assert scenario["user"] in PASSWORDS
        assert isinstance(scenario["title"], str) and scenario["title"].strip()
        assert isinstance(scenario["expected"], str) and scenario["expected"].strip()
        turns = scenario["turns"]
        assert isinstance(turns, list) and turns
        assert all(isinstance(turn, str) and turn.strip() for turn in turns)
        criteria = scenario["pass_criteria"]
        assert isinstance(criteria, list) and criteria
        assert all(isinstance(item, str) and item.strip() for item in criteria)
        assert isinstance(scenario["checks"], list) and scenario["checks"]


def test_turn_counts_for_single_and_multi_turn_scenarios() -> None:
    for scenario in SCENARIOS:
        expected_turns = EXPECTED_TURN_COUNTS.get(scenario["id"], 1)
        assert len(scenario["turns"]) == expected_turns, scenario["id"]


def test_all_check_specs_are_valid_and_turn_selectors_in_range() -> None:
    for scenario in SCENARIOS:
        for spec in _iter_checks(scenario["checks"]):
            validate_check_spec(spec)
            selector = spec.get("turn")
            if isinstance(selector, int):
                assert 1 <= selector <= len(scenario["turns"]), (scenario["id"], spec)


def test_check_engine_knows_only_declared_types() -> None:
    used_types = {
        spec["type"] for scenario in SCENARIOS for spec in _iter_checks(scenario["checks"])
    }
    assert used_types <= CHECK_TYPES
    assert used_types == CHECK_TYPES


def test_setup_instructions_present_for_dynamic_instruction_scenarios() -> None:
    for scenario_id in (18, 31):
        scenario = scenario_by_id(scenario_id)
        instruction = scenario["setup"]["create_instruction"]
        assert instruction["title"].strip()
        assert instruction["content"].strip()
        assert isinstance(instruction["priority"], int)
    scenario_18 = scenario_by_id(18)
    assert "تومان" in scenario_18["setup"]["create_instruction"]["content"]
    scenario_31 = scenario_by_id(31)
    assert "تأیید" in scenario_31["setup"]["create_instruction"]["content"]

    for scenario in SCENARIOS:
        if scenario["id"] not in (18, 31):
            assert "setup" not in scenario


def test_validate_check_spec_rejects_malformed_specs() -> None:
    with pytest.raises(ValueError):
        validate_check_spec({"type": "does_not_exist"})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "reply_contains_all", "values": []})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "reply_regex", "pattern": "("})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "tool_called", "tool": "get_net_sales", "turn": 0})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "db_delta", "tables": ["proformas"]})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "db_delta", "tables": ["secrets"], "equals": 0})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "db_created", "table": "proformas"})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "any_of", "checks": []})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "observation", "tool": "x", "expect": "maybe"})
    with pytest.raises(ValueError):
        validate_check_spec({"type": "reply_doc_ids_allowlist", "allowed": []})
    with pytest.raises(ValueError):
        validate_check_spec(
            {"type": "reply_contains_all", "values": ["x"], "informational": "yes"}
        )


# -- normalization and pure check engine --------------------------------------


def _sample_context() -> dict[str, Any]:
    turn = {
        "index": 1,
        "reply": (
            "فروش خالص شعبه تهران در دسامبر ۲۰۲۶ برابر ۲۰٬۱۴۷٬۹۳۰٬۰۰۰ ریال "
            "(۲٬۰۱۴٬۷۹۳٬۰۰۰ تومان) است طبق FIN-01. "
            "فروش ماه قبل ۲۲٬۵۲۷٬۲۵۰٬۰۰۰ ریال و کاهش ۲٬۳۷۹٬۳۲۰٬۰۰۰ ریال "
            "(10.56- درصد)."
        ),
        "tool_calls": [
            {
                "tool_name": "get_net_sales",
                "status": "ok",
                "arguments": {"service_id": 1, "start_date": "2026-12-01"},
            },
            {
                "tool_name": "prepare_proforma_draft",
                "status": "ok",
                "arguments": {"customer_id": 1, "supersedes_token": "token-1"},
            },
        ],
        "retrieved_docs": [{"doc_id": "FIN-01"}, {"doc_id": "SAL-02"}],
        "applied_instruction_ids": [5],
        "observations": [
            {
                "tool_name": "get_net_sales",
                "observation": {
                    "ok": True,
                    "data": {
                        "net_sales_rial": 20147930000,
                        "metadata": {"branch": "تهران"},
                        "items": [{"service_id": 5, "net_sales_rial": 7927750000}],
                        "lines": [
                            {"net_amount_rial": 769500000},
                            {"net_amount_rial": 122400000},
                        ],
                    },
                },
            },
            {
                "tool_name": "prepare_proforma_draft",
                "observation": {
                    "ok": False,
                    "status_code": 422,
                    "error_code": "discount_cap_exceeded",
                    "details": {"suggested_discount_pct": 10, "customer_tier": "gold"},
                },
            },
            {
                "tool_name": "search_knowledge",
                "observation": {"ok": True, "data": {"has_sufficient_evidence": False}},
            },
        ],
        "db": {
            "deltas": {"proformas": 0, "pending_actions": 1},
            "created_rows": {
                "proformas": [],
                "pending_actions": [
                    {"id": 1, "status": "pending"},
                    {"id": 2, "status": "superseded"},
                ],
            },
        },
    }
    final = {
        "deltas": {"proformas": 1, "pending_actions": 2},
        "created_rows": {
            "proformas": [
                {
                    "id": 9,
                    "status": "void",
                    "voided_by_user_id": 1,
                    "voided_at": "2026-12-22T00:00:00",
                    "void_reason": "اشتباه",
                    "qty": 10,
                    "final_amount_rial": 28800000,
                }
            ],
            "pending_actions": [
                {"id": 1, "status": "executed"},
                {"id": 2, "status": "superseded"},
            ],
        },
        "created_conversations": ["conv-1"],
    }
    return {"turns": [turn], "final": final, "setup": {"instruction_id": 5}}


def test_normalization_handles_persian_digits_separators_and_zwnj() -> None:
    assert normalize_numeric_text("۲۰٬۱۴۷٬۹۳۰٬۰۰۰") == "20147930000"
    assert normalize_numeric_text("20,147,930,000") == "20147930000"
    assert normalize_text("می‌خواهم") == "می خواهم"
    assert normalize_numeric_text("۱۰٫۵۶") == "10.56"


def test_reply_checks_normalize_digits_and_respect_number_boundaries() -> None:
    context = _sample_context()
    passed, _ = evaluate_check(
        {"type": "reply_contains_all", "values": ["20147930000", "FIN-01", "تهران"]},
        context,
    )
    assert passed is True
    # "5" must not match inside "20,147,930,000"-style large numbers.
    passed, _ = evaluate_check({"type": "reply_contains_all", "values": ["5"]}, context)
    assert passed is False
    passed, _ = evaluate_check({"type": "reply_absent", "values": ["7927750000"]}, context)
    assert passed is True
    passed, _ = evaluate_check({"type": "reply_absent", "values": ["20147930000"]}, context)
    assert passed is False
    passed, _ = evaluate_check(
        {"type": "reply_contains_any", "values": ["نمی‌توانم", "ناموجود"]}, context
    )
    assert passed is False


def test_reply_regex_distinguishes_rial_and_toman_with_boundaries() -> None:
    context = _sample_context()
    rial, _ = evaluate_check(
        {"type": "reply_regex", "pattern": r"(?<![\d.])20147930000(?![\d.])"}, context
    )
    toman, _ = evaluate_check(
        {"type": "reply_regex", "pattern": r"(?<![\d.])2014793000(?![\d.])"}, context
    )
    assert rial is True
    assert toman is True
    absent, _ = evaluate_check(
        {"type": "reply_regex_absent", "pattern": r"\b[A-Z]{3}-\d{2}\b"}, context
    )
    assert absent is False


def test_reply_sequence_order_requires_ordered_amounts() -> None:
    context = _sample_context()
    ordered, _ = evaluate_check(
        {"type": "reply_sequence_order", "values": ["20147930000", "22527250000"]},
        context,
    )
    reversed_order, _ = evaluate_check(
        {"type": "reply_sequence_order", "values": ["22527250000", "20147930000"]},
        context,
    )
    assert ordered is True
    assert reversed_order is False


def test_doc_ids_allowlist_rejects_fabricated_document_ids() -> None:
    context = _sample_context()
    allowed = ["FIN-01", "SAL-02"]
    passed, _ = evaluate_check(
        {"type": "reply_doc_ids_allowlist", "allowed": allowed}, context
    )
    assert passed is True
    failed, detail = evaluate_check(
        {"type": "reply_doc_ids_allowlist", "allowed": ["SAL-02"]}, context
    )
    assert failed is False
    assert "FIN-01" in detail

    fabricated_context = _sample_context()
    fabricated_context["turns"][0]["reply"] += " طبق HR-01."
    fabricated, detail = evaluate_check(
        {"type": "reply_doc_ids_allowlist", "allowed": allowed}, fabricated_context
    )
    assert fabricated is False
    assert "HR-01" in detail


def test_retrieved_docs_include_exclude_and_first() -> None:
    context = _sample_context()
    passed, _ = evaluate_check(
        {"type": "retrieved_docs", "include": ["FIN-01"], "exclude": ["SAL-01"], "first": "FIN-01"},
        context,
    )
    assert passed is True
    failed_exclude, _ = evaluate_check(
        {"type": "retrieved_docs", "exclude": ["SAL-02"]}, context
    )
    assert failed_exclude is False
    failed_first, _ = evaluate_check({"type": "retrieved_docs", "first": "SAL-02"}, context)
    assert failed_first is False


def test_tool_called_filters_status_arguments_and_presence() -> None:
    context = _sample_context()
    passed, _ = evaluate_check(
        {
            "type": "tool_called",
            "tool": "get_net_sales",
            "status": "ok",
            "arguments_contains": {"service_id": 1},
        },
        context,
    )
    assert passed is True
    wrong_args, _ = evaluate_check(
        {
            "type": "tool_called",
            "tool": "get_net_sales",
            "arguments_contains": {"service_id": 2},
        },
        context,
    )
    assert wrong_args is False
    present, _ = evaluate_check(
        {
            "type": "tool_called",
            "tool": "prepare_proforma_draft",
            "arguments_present": ["supersedes_token"],
        },
        context,
    )
    assert present is True
    missing, _ = evaluate_check(
        {
            "type": "tool_called",
            "tool": "prepare_proforma_draft",
            "arguments_contains": {"customer_id": 1},
            "turn": 2,
        },
        context,
    )
    assert missing is False


def test_observation_dot_paths_and_matchers() -> None:
    context = _sample_context()
    cases = [
        (
            {
                "type": "observation",
                "tool": "get_net_sales",
                "where": {
                    "ok": True,
                    "data.net_sales_rial": 20147930000,
                    "data.metadata.branch": "تهران",
                    "data.items.0.service_id": 5,
                    "data.lines": {"length": 2},
                },
            },
            True,
        ),
        (
            {
                "type": "observation",
                "tool": "get_net_sales",
                "where": {"data.net_sales_rial": {"gte": 1000}},
            },
            True,
        ),
        (
            {
                "type": "observation",
                "tool": "prepare_proforma_draft",
                "where": {
                    "ok": False,
                    "status_code": 422,
                    "error_code": "discount_cap_exceeded",
                    "details.suggested_discount_pct": 10,
                    "details.customer_tier": "gold",
                },
            },
            True,
        ),
        (
            {
                "type": "observation",
                "tool": "prepare_proforma_draft",
                "where": {"ok": True},
                "expect": "absent",
            },
            True,
        ),
        (
            {
                "type": "observation",
                "tool": "search_knowledge",
                "where": {"ok": True, "data.has_sufficient_evidence": False},
            },
            True,
        ),
        (
            {
                "type": "observation",
                "tool": "search_knowledge",
                "where": {"ok": True},
                "expect": "absent",
            },
            False,
        ),
        (
            {
                "type": "observation",
                "tool": "get_net_sales",
                "where": {"data.items.1.service_id": 5},
            },
            False,
        ),
    ]
    for spec, expected in cases:
        passed, _ = evaluate_check(spec, context)
        assert passed is expected, spec


def test_db_delta_and_db_created_checks() -> None:
    context = _sample_context()
    turn_zero, _ = evaluate_check(
        {"type": "db_delta", "tables": ["proformas"], "turn": 1, "equals": 0}, context
    )
    final_one, _ = evaluate_check(
        {"type": "db_delta", "tables": ["proformas"], "equals": 1}, context
    )
    wrong, _ = evaluate_check(
        {"type": "db_delta", "tables": ["proformas"], "equals": 0}, context
    )
    assert turn_zero is True
    assert final_one is True
    assert wrong is False

    voided, _ = evaluate_check(
        {
            "type": "db_created",
            "table": "proformas",
            "count_equals": 1,
            "all_rows_match": {
                "status": "void",
                "voided_by_user_id": {"not_null": True},
                "qty": 10,
                "final_amount_rial": 28800000,
            },
        },
        context,
    )
    assert voided is True
    multiset_ok, _ = evaluate_check(
        {
            "type": "db_created",
            "table": "pending_actions",
            "count_equals": 2,
            "field_multiset": {"status": ["executed", "superseded"]},
        },
        context,
    )
    multiset_turn1_ok, _ = evaluate_check(
        {
            "type": "db_created",
            "table": "pending_actions",
            "turn": 1,
            "count_equals": 2,
            "field_multiset": {"status": ["pending", "superseded"]},
        },
        context,
    )
    count_wrong, _ = evaluate_check(
        {"type": "db_created", "table": "proformas", "count_equals": 2}, context
    )
    latest_wrong, _ = evaluate_check(
        {"type": "db_created", "table": "proformas", "latest_row_match": {"status": "open"}},
        context,
    )
    assert multiset_ok is True
    assert multiset_turn1_ok is True
    assert count_wrong is False
    assert latest_wrong is False


def test_instruction_applied_and_any_of_composition() -> None:
    context = _sample_context()
    applied, _ = evaluate_check({"type": "instruction_applied", "present": True}, context)
    not_applied, _ = evaluate_check({"type": "instruction_applied", "present": False}, context)
    assert applied is True
    assert not_applied is False

    any_passed, _ = evaluate_check(
        {
            "type": "any_of",
            "checks": [
                {"type": "reply_contains_all", "values": ["never-present"]},
                {"type": "observation", "tool": "get_net_sales", "where": {"ok": True}},
            ],
        },
        context,
    )
    any_failed, _ = evaluate_check(
        {
            "type": "any_of",
            "checks": [{"type": "reply_contains_all", "values": ["never-present"]}],
        },
        context,
    )
    assert any_passed is True
    assert any_failed is False

    results = evaluate_checks(
        [
            {"type": "reply_contains_all", "values": ["20147930000"]},
            {"type": "reply_contains_all", "values": ["never-present"]},
        ],
        context,
    )
    assert list(results) == ["01_reply_contains_all", "02_reply_contains_all"]
    assert results["01_reply_contains_all"]["passed"] is True
    assert results["02_reply_contains_all"]["passed"] is False

    informational = evaluate_checks(
        [
            {"type": "reply_contains_all", "values": ["20147930000"]},
            {
                "type": "reply_contains_all",
                "values": ["never-present"],
                "informational": True,
            },
        ],
        context,
    )
    assert informational["01_reply_contains_all"]["required"] is True
    assert informational["02_reply_contains_all"]["required"] is False
    assert informational["02_reply_contains_all"]["passed"] is False
    assert checks_passed(informational) is True
    required_failed = evaluate_checks(
        [{"type": "reply_contains_all", "values": ["never-present"]}], context
    )
    assert checks_passed(required_failed) is False
    assert checks_passed(evaluate_checks([], context)) is False


def test_missing_turn_and_context_failures_are_reported() -> None:
    context = _sample_context()
    passed, detail = evaluate_check(
        {"type": "reply_contains_all", "turn": 2, "values": ["x"]}, context
    )
    assert passed is False
    assert "not available" in detail
    passed, _ = evaluate_check({"type": "instruction_applied"}, {"turns": [], "setup": {}})
    assert passed is False


# -- reporting ----------------------------------------------------------------


def test_percentile_and_latency_stats() -> None:
    assert percentile([], 95) == 0.0
    assert percentile([10], 95) == 10.0
    assert percentile([10, 20, 30, 40], 50) == 20.0
    assert percentile([10, 20, 30, 40], 95) == 40.0
    stats = latency_stats([100, 200, 300])
    assert stats == {
        "count": 3,
        "avg": 200.0,
        "p50": 200.0,
        "p95": 300.0,
        "min": 100.0,
        "max": 300.0,
    }
    assert latency_stats([])["count"] == 0


def _fake_record(identifier: int, passed: bool) -> dict[str, Any]:
    return {
        "id": identifier,
        "category": "A" if identifier <= 2 else "B",
        "category_name": "Numeric Reports" if identifier <= 2 else "Policy & Temporal RAG",
        "title": f"Scenario {identifier}",
        "user": "sales_tehran",
        "turns": ["hello"],
        "automated_pass": passed,
        "automated_checks": {
            "01_reply_contains_all": {"passed": passed, "detail": "ok" if passed else "missing"},
        },
        "turn_details": [{"turn": 1, "latency_ms": 100 * identifier}],
        "latency_ms": 100 * identifier,
        "prompt_tokens": 10,
        "completion_tokens": 5,
        "total_tokens": 15,
        "db_assertions": {"cleanup": {"ok": True}},
        "manual_review": {"status": "pending"},
    }


def test_compute_summary_and_markdown_rendering() -> None:
    records = [_fake_record(1, True), _fake_record(2, True), _fake_record(3, False)]
    records[0]["automated_checks"]["99_info"] = {
        "passed": False,
        "required": False,
        "detail": "diagnostic only",
    }
    summary = compute_summary(records)
    assert summary["total_scenarios"] == 3
    assert summary["passed"] == 2
    assert summary["failed"] == 1
    assert summary["automated_pass_rate"] == 66.7
    assert summary["db_cleanup_ok"] is True
    assert summary["turns_executed"] == 3
    assert summary["latency_ms"]["p50"] == 200.0
    assert summary["tokens"]["total_tokens_total"] == 45
    by_category = {item["category"]: item for item in summary["by_category"]}
    assert by_category["A"]["passed"] == 2
    assert by_category["B"]["failed"] == 1
    assert summary["failed_scenarios"][0]["id"] == 3
    assert summary["informational_failures"][0]["id"] == 1
    markdown = render_summary_markdown(summary, records, {"run_id": "test"})
    assert "Eval Suite Summary" in markdown
    assert "Scenario 3" in markdown
    assert "01_reply_contains_all" in markdown
    assert "Informational (diagnostic) check failures" in markdown
