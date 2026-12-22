"""Deterministic check engine for the 36-scenario evaluation suite.

Check specs live in :mod:`evals.scenarios` and are evaluated against a scenario
context collected during the live run: API replies, tool calls, tool
observations read from ``app.messages``, and database snapshots.

Everything in this module is pure Python (no database or network access), so
the schema of the suite and the semantics of every check type can be verified
offline by the unit test suite.
"""

from __future__ import annotations

import json
import re
from typing import Any

_MISSING = object()

_DIGIT_TRANSLATION = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_CHAR_TRANSLATION = str.maketrans(
    {
        "ي": "ی",
        "ك": "ک",
        "٫": ".",
        "‌": " ",
        "‍": " ",
        "‎": " ",
        "‏": " ",
        " ": " ",
    }
)
_WHITESPACE = re.compile(r"\s+")
_DIGIT_SEPARATORS = re.compile(r"(?<=\d)[,٬،  ](?=\d)")
_DOC_ID_PATTERN = re.compile(r"\b[A-Z]{2,5}-\d{2,3}\b")

CHECK_TYPES = frozenset(
    {
        "reply_contains_all",
        "reply_contains_any",
        "reply_absent",
        "reply_regex",
        "reply_regex_absent",
        "reply_sequence_order",
        "reply_doc_ids_allowlist",
        "retrieved_docs",
        "tool_called",
        "observation",
        "db_delta",
        "db_created",
        "instruction_applied",
        "any_of",
    }
)

_REPLY_VALUE_TYPES = frozenset(
    {"reply_contains_all", "reply_contains_any", "reply_absent", "reply_sequence_order"}
)
_TURN_SELECTOR_TYPES = frozenset(
    {
        "reply_contains_all",
        "reply_contains_any",
        "reply_absent",
        "reply_regex",
        "reply_regex_absent",
        "reply_sequence_order",
        "reply_doc_ids_allowlist",
        "retrieved_docs",
        "tool_called",
        "observation",
        "db_delta",
        "db_created",
        "instruction_applied",
    }
)
_DB_TABLES = frozenset(
    {
        "proformas",
        "pending_actions",
        "proforma_audit_log",
        "behavioral_instructions",
        "conversations",
        "messages",
        "agent_traces",
    }
)
_DB_CREATED_TABLES = frozenset(
    {"proformas", "pending_actions", "proforma_audit_log", "behavioral_instructions"}
)


def normalize_text(value: Any) -> str:
    """Normalize Persian digits/letters and whitespace for text comparisons."""
    text = "" if value is None else str(value)
    text = text.translate(_DIGIT_TRANSLATION).translate(_CHAR_TRANSLATION)
    return _WHITESPACE.sub(" ", text).strip()


def normalize_numeric_text(value: Any) -> str:
    """Text normalization plus removal of thousands separators inside numbers."""
    return _DIGIT_SEPARATORS.sub("", normalize_text(value))


def _value_present(text: str, value: Any) -> bool:
    needle_numeric = normalize_numeric_text(value)
    if needle_numeric.isdigit():
        pattern = rf"(?<![\d.]){re.escape(needle_numeric)}(?![\d.])"
        return re.search(pattern, normalize_numeric_text(text)) is not None
    return normalize_text(value) in normalize_text(text)


def _find_index(text: str, value: Any) -> int:
    needle_numeric = normalize_numeric_text(value)
    if needle_numeric.isdigit():
        match = re.search(
            rf"(?<![\d.]){re.escape(needle_numeric)}(?![\d.])",
            normalize_numeric_text(text),
        )
        return match.start() if match else -1
    return normalize_text(text).find(normalize_text(value))


def _resolve_turns(selector: Any, context: dict[str, Any]) -> list[dict[str, Any]]:
    turns = context.get("turns", [])
    if selector in (None, "last"):
        return turns[-1:]
    if selector == "all":
        return list(turns)
    if isinstance(selector, int) and not isinstance(selector, bool):
        if 1 <= selector <= len(turns):
            return [turns[selector - 1]]
        return []
    return []


def _db_snapshot_for(context: dict[str, Any], selector: Any) -> dict[str, Any]:
    if selector in (None, "final"):
        return context.get("final", {})
    if isinstance(selector, int) and not isinstance(selector, bool):
        turns = context.get("turns", [])
        if 1 <= selector <= len(turns):
            return turns[selector - 1].get("db", {})
    return {}


def _resolve_path(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, list):
            try:
                index = int(part)
            except ValueError:
                return _MISSING
            if index < 0 or index >= len(current):
                return _MISSING
            current = current[index]
        elif isinstance(current, dict):
            if part not in current:
                return _MISSING
            current = current[part]
        else:
            return _MISSING
    return current


def _value_matches(actual: Any, expected: Any) -> bool:
    if actual is _MISSING:
        return False
    if isinstance(expected, dict):
        if "equals" in expected:
            return bool(actual == expected["equals"])
        if "neq" in expected:
            return bool(actual != expected["neq"])
        if "not_null" in expected:
            return (actual is not None) == bool(expected["not_null"])
        if "gte" in expected:
            return actual is not None and actual >= expected["gte"]
        if "gt" in expected:
            return actual is not None and actual > expected["gt"]
        if "lte" in expected:
            return actual is not None and actual <= expected["lte"]
        if "length" in expected:
            return isinstance(actual, (list, dict, str)) and len(actual) == expected["length"]
        if "contains" in expected:
            return isinstance(actual, str) and expected["contains"] in actual
        if "in" in expected:
            return actual in expected["in"]
        raise ValueError(f"Unsupported matcher: {expected!r}")
    return bool(actual == expected)


def _reply_values_check(
    spec: dict[str, Any], context: dict[str, Any], mode: str
) -> tuple[bool, str]:
    values = spec.get("values") or []
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    details: list[str] = []
    passed = True
    for turn in turns:
        reply = turn.get("reply", "")
        found = [value for value in values if _value_present(reply, value)]
        index = turn.get("index")
        if mode == "all":
            missing = [value for value in values if value not in found]
            ok = not missing
            detail = f"turn {index}: missing={missing}" if missing else f"turn {index}: ok"
        elif mode == "any":
            ok = bool(found)
            detail = f"turn {index}: found={found}" if ok else f"turn {index}: none of {values}"
        else:
            ok = not found
            detail = (
                f"turn {index}: absent ok"
                if ok
                else f"turn {index}: forbidden values found={found}"
            )
        passed = passed and ok
        details.append(detail)
    return passed, "; ".join(details)


def _reply_regex_check(
    spec: dict[str, Any], context: dict[str, Any], expect_match: bool
) -> tuple[bool, str]:
    pattern = spec["pattern"]
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    details: list[str] = []
    passed = True
    for turn in turns:
        matched = re.search(pattern, normalize_numeric_text(turn.get("reply", ""))) is not None
        ok = matched if expect_match else not matched
        passed = passed and ok
        verb = "matched" if matched else "did not match"
        details.append(f"turn {turn.get('index')}: pattern {verb}")
    return passed, "; ".join(details)


def _reply_sequence_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    values = spec.get("values") or []
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    details: list[str] = []
    passed = True
    for turn in turns:
        reply = turn.get("reply", "")
        positions = [_find_index(reply, value) for value in values]
        ok = all(position >= 0 for position in positions) and positions == sorted(positions)
        if ok and len(set(positions)) != len(positions):
            ok = False
        passed = passed and ok
        details.append(f"turn {turn.get('index')}: positions={positions} values={values}")
    return passed, "; ".join(details)


def _reply_doc_ids_allowlist_check(
    spec: dict[str, Any], context: dict[str, Any]
) -> tuple[bool, str]:
    allowed = set(spec.get("allowed") or [])
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    details: list[str] = []
    passed = True
    for turn in turns:
        found = sorted(
            set(_DOC_ID_PATTERN.findall(normalize_numeric_text(turn.get("reply", ""))))
        )
        unknown = [doc_id for doc_id in found if doc_id not in allowed]
        ok = not unknown
        passed = passed and ok
        details.append(f"turn {turn.get('index')}: doc_ids={found} unknown={unknown}")
    return passed, "; ".join(details)


def _retrieved_docs_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    include = spec.get("include") or []
    exclude = spec.get("exclude") or []
    first = spec.get("first")
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    details: list[str] = []
    passed = True
    for turn in turns:
        doc_ids = [str(doc.get("doc_id")) for doc in turn.get("retrieved_docs") or []]
        missing = [doc_id for doc_id in include if doc_id not in doc_ids]
        forbidden = [doc_id for doc_id in exclude if doc_id in doc_ids]
        first_ok = first is None or (bool(doc_ids) and doc_ids[0] == first)
        ok = not missing and not forbidden and first_ok
        passed = passed and ok
        details.append(
            f"turn {turn.get('index')}: docs={doc_ids} missing={missing} "
            f"forbidden={forbidden} first_ok={first_ok}"
        )
    return passed, "; ".join(details)


def _tool_called_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    turns = _resolve_turns(spec.get("turn", "all"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'all')!r} not available"
    tool = spec["tool"]
    matches: list[dict[str, Any]] = []
    for turn in turns:
        for call in turn.get("tool_calls") or []:
            if call.get("tool_name") != tool:
                continue
            if "status" in spec and call.get("status") != spec["status"]:
                continue
            args = call.get("arguments")
            required = spec.get("arguments_contains") or {}
            if required:
                if not isinstance(args, dict) or any(
                    args.get(key) != value for key, value in required.items()
                ):
                    continue
            present = spec.get("arguments_present") or []
            if present:
                if not isinstance(args, dict) or any(
                    args.get(key) in (None, "") for key in present
                ):
                    continue
            matches.append(call)
    min_count = int(spec.get("min_count", 1))
    ok = len(matches) >= min_count
    detail = f"tool={tool} matches={len(matches)} min={min_count}"
    if not ok:
        observed = [
            f"{call.get('tool_name')}:{call.get('status')}"
            for turn in turns
            for call in turn.get("tool_calls") or []
        ]
        detail += f" observed_calls={observed}"
    return ok, detail


def _observation_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    tool = spec["tool"]
    where = spec.get("where") or {}
    expect = spec.get("expect", "exists")
    turns = _resolve_turns(spec.get("turn", "all"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'all')!r} not available"
    candidates: list[dict[str, Any]] = []
    for turn in turns:
        for observation in turn.get("observations") or []:
            if observation.get("tool_name") == tool:
                candidates.append(observation)
    matching: list[dict[str, Any]] = []
    for observation in candidates:
        payload = observation.get("observation")
        if not isinstance(payload, dict):
            continue
        if all(
            _value_matches(_resolve_path(payload, path), expected)
            for path, expected in where.items()
        ):
            matching.append(observation)
    if expect == "exists":
        ok = len(matching) >= int(spec.get("min_count", 1))
    elif expect == "absent":
        ok = not matching
    else:
        raise ValueError(f"Unsupported observation expect: {expect!r}")
    detail = (
        f"tool={tool} expect={expect} where={json.dumps(where, ensure_ascii=False)} "
        f"matched={len(matching)}/{len(candidates)}"
    )
    if not ok and candidates:
        sample = json.dumps(candidates[-1].get("observation"), ensure_ascii=False)
        detail += f" last_observation={sample[:600]}"
    elif not ok:
        detail += " (no observations recorded for this tool)"
    return ok, detail


def _db_delta_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    tables = spec.get("tables") or [spec["table"]]
    expected = spec.get("equals", 0)
    selector = spec.get("turn", "final")
    db = _db_snapshot_for(context, selector)
    deltas = db.get("deltas") or {}
    if not db:
        return False, f"no db snapshot for turn {selector!r}"
    actual = {table: deltas.get(table) for table in tables}
    ok = all(value == expected for value in actual.values())
    return ok, f"turn={selector} deltas={actual} expected={expected}"


def _row_matches(row: dict[str, Any], expected_fields: dict[str, Any]) -> bool:
    return all(
        _value_matches(row.get(field, _MISSING), expected)
        for field, expected in expected_fields.items()
    )


def _db_created_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    table = spec["table"]
    selector = spec.get("turn", "final")
    db = _db_snapshot_for(context, selector)
    if not db:
        return False, f"no db snapshot for turn {selector!r}"
    rows = (db.get("created_rows") or {}).get(table, [])
    problems: list[str] = []
    if "count_equals" in spec and len(rows) != spec["count_equals"]:
        problems.append(f"count={len(rows)} expected={spec['count_equals']}")
    if "all_rows_match" in spec:
        for index, row in enumerate(rows):
            if not _row_matches(row, spec["all_rows_match"]):
                problems.append(
                    f"row[{index}] does not match {spec['all_rows_match']}"
                )
    if "latest_row_match" in spec:
        if not rows:
            problems.append("latest row missing")
        elif not _row_matches(rows[-1], spec["latest_row_match"]):
            problems.append(f"latest row does not match {spec['latest_row_match']}")
    if "field_multiset" in spec:
        for field, expected_values in spec["field_multiset"].items():
            actual_values = sorted(str(row.get(field)) for row in rows)
            expected_sorted = sorted(str(value) for value in expected_values)
            if actual_values != expected_sorted:
                problems.append(f"{field} multiset={actual_values} expected={expected_sorted}")
    ok = not problems
    detail = f"table={table} turn={selector} count={len(rows)}"
    if problems:
        detail += " problems=" + "; ".join(problems)
        detail += " rows=" + json.dumps(rows, ensure_ascii=False, default=str)[:600]
    else:
        detail += " ok"
    return ok, detail


def _instruction_applied_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    instruction_id = (context.get("setup") or {}).get("instruction_id")
    if instruction_id is None:
        return False, "no setup instruction id recorded"
    turns = _resolve_turns(spec.get("turn", "last"), context)
    if not turns:
        return False, f"turn {spec.get('turn', 'last')!r} not available"
    present = bool(spec.get("present", True))
    outcomes = [
        (instruction_id in (turn.get("applied_instruction_ids") or [])) is present
        for turn in turns
    ]
    return all(outcomes), f"instruction_id={instruction_id} present={present} per_turn={outcomes}"


def _any_of_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    sub_specs = spec.get("checks") or []
    if not sub_specs:
        return False, "any_of requires at least one sub-check"
    details: list[str] = []
    passed = False
    for index, sub_spec in enumerate(sub_specs, start=1):
        sub_passed, sub_detail = evaluate_check(sub_spec, context)
        state = "PASS" if sub_passed else "FAIL"
        details.append(f"sub{index}({sub_spec.get('type')})={state}: {sub_detail}")
        passed = passed or sub_passed
    return passed, " | ".join(details)


_CHECK_EVALUATORS = {
    "reply_contains_all": lambda spec, ctx: _reply_values_check(spec, ctx, "all"),
    "reply_contains_any": lambda spec, ctx: _reply_values_check(spec, ctx, "any"),
    "reply_absent": lambda spec, ctx: _reply_values_check(spec, ctx, "absent"),
    "reply_regex": lambda spec, ctx: _reply_regex_check(spec, ctx, True),
    "reply_regex_absent": lambda spec, ctx: _reply_regex_check(spec, ctx, False),
    "reply_sequence_order": _reply_sequence_check,
    "reply_doc_ids_allowlist": _reply_doc_ids_allowlist_check,
    "retrieved_docs": _retrieved_docs_check,
    "tool_called": _tool_called_check,
    "observation": _observation_check,
    "db_delta": _db_delta_check,
    "db_created": _db_created_check,
    "instruction_applied": _instruction_applied_check,
    "any_of": _any_of_check,
}


def evaluate_check(spec: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    check_type = spec["type"]
    evaluator = _CHECK_EVALUATORS.get(check_type)
    if evaluator is None:
        raise ValueError(f"Unknown check type: {check_type!r}")
    return evaluator(spec, context)


def evaluate_checks(
    check_specs: list[dict[str, Any]], context: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    results: dict[str, dict[str, Any]] = {}
    for index, spec in enumerate(check_specs, start=1):
        name = spec.get("name") or f"{index:02d}_{spec['type']}"
        passed, detail = evaluate_check(spec, context)
        results[name] = {
            "passed": bool(passed),
            "required": not bool(spec.get("informational", False)),
            "detail": detail,
        }
    return results


def checks_passed(checks_out: dict[str, dict[str, Any]]) -> bool:
    """A scenario passes when every required check passes.

    Informational checks (``"informational": true``) are still evaluated and
    recorded for diagnostics, but never decide ``automated_pass``.
    """
    required = [
        check for check in checks_out.values() if check.get("required", True)
    ]
    return bool(required) and all(bool(check.get("passed")) for check in required)


def validate_check_spec(spec: Any) -> None:
    """Raise ``ValueError`` when a declarative check spec is malformed."""
    if not isinstance(spec, dict):
        raise ValueError(f"Check spec must be an object, got {type(spec).__name__}")
    check_type = spec.get("type")
    if check_type not in CHECK_TYPES:
        raise ValueError(f"Unsupported check type: {check_type!r}")

    if check_type in _REPLY_VALUE_TYPES:
        values = spec.get("values")
        if not isinstance(values, list) or not values:
            raise ValueError(f"{check_type} requires a non-empty 'values' list")
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError(f"{check_type} values must be non-blank strings")
    elif check_type in ("reply_regex", "reply_regex_absent"):
        pattern = spec.get("pattern")
        if not isinstance(pattern, str) or not pattern:
            raise ValueError(f"{check_type} requires a non-empty 'pattern'")
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"Invalid regex in {check_type}: {exc}") from exc
    elif check_type == "reply_doc_ids_allowlist":
        allowed = spec.get("allowed")
        if (
            not isinstance(allowed, list)
            or not allowed
            or not all(isinstance(doc_id, str) and doc_id for doc_id in allowed)
        ):
            raise ValueError("reply_doc_ids_allowlist requires a non-empty 'allowed' list")
    elif check_type == "retrieved_docs":
        if not (spec.get("include") or spec.get("exclude") or spec.get("first")):
            raise ValueError("retrieved_docs requires include/exclude/first")
        for key in ("include", "exclude"):
            values = spec.get(key)
            if values is not None and (
                not isinstance(values, list)
                or not all(isinstance(value, str) and value for value in values)
            ):
                raise ValueError(f"retrieved_docs {key} must be a list of doc ids")
    elif check_type == "tool_called":
        if not isinstance(spec.get("tool"), str) or not spec["tool"]:
            raise ValueError("tool_called requires a non-empty 'tool'")
        if "status" in spec and spec["status"] not in ("ok", "error", "blocked"):
            raise ValueError("tool_called status must be ok/error/blocked")
    elif check_type == "observation":
        if not isinstance(spec.get("tool"), str) or not spec["tool"]:
            raise ValueError("observation requires a non-empty 'tool'")
        if spec.get("expect", "exists") not in ("exists", "absent"):
            raise ValueError("observation expect must be 'exists' or 'absent'")
        where = spec.get("where")
        if where is not None and not isinstance(where, dict):
            raise ValueError("observation where must be a dict")
    elif check_type == "db_delta":
        tables = spec.get("tables") or ([spec["table"]] if spec.get("table") else [])
        if not tables or not all(isinstance(table, str) for table in tables):
            raise ValueError("db_delta requires table names")
        if any(table not in _DB_TABLES for table in tables):
            raise ValueError(f"db_delta unknown table in {tables}")
        expected = spec.get("equals")
        if not isinstance(expected, int) or isinstance(expected, bool):
            raise ValueError("db_delta requires an integer 'equals'")
    elif check_type == "db_created":
        if spec.get("table") not in _DB_CREATED_TABLES:
            raise ValueError(f"db_created unsupported table: {spec.get('table')!r}")
        if not any(
            key in spec
            for key in ("count_equals", "all_rows_match", "latest_row_match", "field_multiset")
        ):
            raise ValueError("db_created requires at least one assertion")
    elif check_type == "instruction_applied":
        if "present" in spec and not isinstance(spec["present"], bool):
            raise ValueError("instruction_applied present must be boolean")
    elif check_type == "any_of":
        subs = spec.get("checks")
        if not isinstance(subs, list) or not subs:
            raise ValueError("any_of requires a non-empty 'checks' list")
        for sub in subs:
            validate_check_spec(sub)

    if "informational" in spec and not isinstance(spec["informational"], bool):
        raise ValueError("informational must be boolean")

    if "turn" in spec and check_type in _TURN_SELECTOR_TYPES:
        selector = spec["turn"]
        allowed_words = {"last", "all"}
        if check_type in ("db_delta", "db_created"):
            allowed_words.add("final")
        valid_int = (
            isinstance(selector, int) and not isinstance(selector, bool) and selector >= 1
        )
        if not valid_int and selector not in allowed_words:
            raise ValueError(f"Invalid turn selector {selector!r} for {check_type}")
