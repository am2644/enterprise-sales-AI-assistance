"""Aggregation and output helpers for evaluation runs (pure, offline-testable)."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank percentile (deterministic, no interpolation)."""
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if pct <= 0:
        return ordered[0]
    index = math.ceil(pct / 100.0 * len(ordered)) - 1
    index = max(0, min(index, len(ordered) - 1))
    return ordered[index]


def latency_stats(values: list[Any]) -> dict[str, Any]:
    numbers = [float(value) for value in values if value is not None]
    if not numbers:
        return {"count": 0, "avg": 0.0, "p50": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0}
    return {
        "count": len(numbers),
        "avg": round(sum(numbers) / len(numbers), 1),
        "p50": round(percentile(numbers, 50), 1),
        "p95": round(percentile(numbers, 95), 1),
        "min": round(min(numbers), 1),
        "max": round(max(numbers), 1),
    }


def compute_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(records)
    passed = sum(1 for record in records if record.get("automated_pass"))
    categories: list[dict[str, Any]] = []
    for category in sorted({record["category"] for record in records}):
        cat_records = [record for record in records if record["category"] == category]
        cat_passed = sum(1 for record in cat_records if record.get("automated_pass"))
        count = len(cat_records)
        categories.append(
            {
                "category": category,
                "name": cat_records[0].get("category_name") or category,
                "total": count,
                "passed": cat_passed,
                "failed": count - cat_passed,
                "pass_rate": round(100.0 * cat_passed / count, 1) if count else 0.0,
            }
        )

    turn_latencies: list[int] = []
    for record in records:
        for turn in record.get("turn_details", []):
            latency = turn.get("latency_ms")
            if latency is not None:
                turn_latencies.append(int(latency))

    prompt_total = sum(int(record.get("prompt_tokens") or 0) for record in records)
    completion_total = sum(int(record.get("completion_tokens") or 0) for record in records)
    total_tokens = sum(int(record.get("total_tokens") or 0) for record in records)
    turns_executed = len(turn_latencies)

    failed_scenarios: list[dict[str, Any]] = []
    for record in records:
        if record.get("automated_pass"):
            continue
        failed_checks = {
            name: check["detail"]
            for name, check in (record.get("automated_checks") or {}).items()
            if not check.get("passed") and check.get("required", True)
        }
        failed_scenarios.append(
            {
                "id": record["id"],
                "category": record["category"],
                "title": record.get("title"),
                "user": record.get("user"),
                "failed_checks": failed_checks,
            }
        )

    informational_failures: list[dict[str, Any]] = []
    for record in records:
        informational = {
            name: check["detail"]
            for name, check in (record.get("automated_checks") or {}).items()
            if check.get("required") is False and not check.get("passed")
        }
        if informational:
            informational_failures.append(
                {
                    "id": record["id"],
                    "title": record.get("title"),
                    "checks": informational,
                }
            )

    cleanup_ok = all(
        (record.get("db_assertions") or {}).get("cleanup", {}).get("ok", False)
        for record in records
    ) if records else True
    manual_pending = sum(
        1
        for record in records
        if (record.get("manual_review") or {}).get("status") == "pending"
    )

    return {
        "total_scenarios": total,
        "passed": passed,
        "failed": total - passed,
        "automated_pass_rate": round(100.0 * passed / total, 1) if total else 0.0,
        "by_category": categories,
        "turns_executed": turns_executed,
        "latency_ms": latency_stats(turn_latencies),
        "scenario_latency_ms": latency_stats(
            [record.get("latency_ms", 0) for record in records]
        ),
        "tokens": {
            "prompt_tokens_total": prompt_total,
            "completion_tokens_total": completion_total,
            "total_tokens_total": total_tokens,
            "avg_prompt_per_turn": (
                round(prompt_total / turns_executed, 1) if turns_executed else 0.0
            ),
            "avg_completion_per_turn": (
                round(completion_total / turns_executed, 1) if turns_executed else 0.0
            ),
            "avg_total_per_turn": (
                round(total_tokens / turns_executed, 1) if turns_executed else 0.0
            ),
            "avg_total_per_scenario": round(total_tokens / total, 1) if total else 0.0,
        },
        "failed_scenarios": failed_scenarios,
        "informational_failures": informational_failures,
        "db_cleanup_ok": cleanup_ok,
        "manual_review_pending": manual_pending,
        "manual_review_total": total,
    }


def _failed_check_names(record: dict[str, Any]) -> str:
    return "; ".join(
        name
        for name, check in (record.get("automated_checks") or {}).items()
        if not check.get("passed") and check.get("required", True)
    )


def render_summary_markdown(
    summary: dict[str, Any],
    records: list[dict[str, Any]],
    run_meta: dict[str, Any] | None = None,
) -> str:
    meta = run_meta or {}
    lines: list[str] = []
    lines.append("# Eval Suite Summary")
    lines.append("")
    if meta:
        lines.append(f"- Run ID: `{meta.get('run_id', 'n/a')}`")
        lines.append(f"- Finished at: `{meta.get('finished_at', 'n/a')}`")
        lines.append(f"- Model: `{meta.get('model', 'n/a')}`")
    lines.append(
        f"- Automated pass rate: **{summary['passed']}/{summary['total_scenarios']} "
        f"({summary['automated_pass_rate']}%)**"
    )
    lines.append(f"- DB cleanup verified: **{summary['db_cleanup_ok']}**")
    lines.append(
        f"- Manual review slots pending: **{summary['manual_review_pending']}/"
        f"{summary['manual_review_total']}**"
    )
    lines.append("")
    lines.append("## By category")
    lines.append("")
    lines.append("| Category | Name | Passed | Total | Pass rate |")
    lines.append("|---|---|---:|---:|---:|")
    for item in summary["by_category"]:
        lines.append(
            f"| {item['category']} | {item['name']} | {item['passed']} | "
            f"{item['total']} | {item['pass_rate']}% |"
        )
    lines.append("")
    lines.append("## Scenarios")
    lines.append("")
    lines.append("| ID | Cat | Title | User | Pass | Latency (ms) | Tokens | Failed checks |")
    lines.append("|---:|---|---|---|---|---:|---:|---|")
    for record in records:
        state = "PASS" if record.get("automated_pass") else "FAIL"
        lines.append(
            f"| {record['id']} | {record['category']} | {record.get('title', '')} | "
            f"{record.get('user', '')} | {state} | {record.get('latency_ms', 0)} | "
            f"{record.get('total_tokens', 0)} | {_failed_check_names(record)} |"
        )
    lines.append("")
    latency = summary["latency_ms"]
    tokens = summary["tokens"]
    lines.append("## Latency and token usage")
    lines.append("")
    lines.append(
        f"- Turns executed: {summary['turns_executed']}; "
        f"avg {latency['avg']} ms, P50 {latency['p50']} ms, P95 {latency['p95']} ms, "
        f"max {latency['max']} ms"
    )
    lines.append(
        f"- Tokens: prompt={tokens['prompt_tokens_total']}, "
        f"completion={tokens['completion_tokens_total']}, "
        f"total={tokens['total_tokens_total']} "
        f"(avg {tokens['avg_total_per_turn']} per turn)"
    )
    lines.append("")
    if summary["failed_scenarios"]:
        lines.append("## Failed scenarios")
        lines.append("")
        for item in summary["failed_scenarios"]:
            lines.append(f"### Scenario {item['id']} — {item['title']}")
            lines.append("")
            for name, detail in item["failed_checks"].items():
                lines.append(f"- `{name}`: {detail}")
            lines.append("")
    if summary.get("informational_failures"):
        lines.append("## Informational (diagnostic) check failures")
        lines.append("")
        for item in summary["informational_failures"]:
            lines.append(f"### Scenario {item['id']} — {item['title']}")
            lines.append("")
            for name, detail in item["checks"].items():
                lines.append(f"- `{name}`: {detail}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_run_outputs(output_path: str | Path, payload: dict[str, Any]) -> dict[str, str]:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    summary = payload["summary"]
    records = payload["scenarios"]

    csv_path = path.parent / "summary.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "id",
                "category",
                "title",
                "user",
                "turns_count",
                "automated_pass",
                "failed_checks",
                "latency_ms",
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
            ]
        )
        for record in records:
            writer.writerow(
                [
                    record["id"],
                    record["category"],
                    record.get("title", ""),
                    record.get("user", ""),
                    len(record.get("turns") or []),
                    str(bool(record.get("automated_pass"))).lower(),
                    _failed_check_names(record),
                    record.get("latency_ms", 0),
                    record.get("prompt_tokens", 0),
                    record.get("completion_tokens", 0),
                    record.get("total_tokens", 0),
                ]
            )

    md_path = path.parent / "summary.md"
    md_path.write_text(
        render_summary_markdown(summary, records, payload.get("run")),
        encoding="utf-8",
    )
    return {"json": str(path), "csv": str(csv_path), "markdown": str(md_path)}
