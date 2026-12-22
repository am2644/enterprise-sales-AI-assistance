"""CLI: run the 36-scenario live evaluation suite.

Usage:
    uv run python -m evals.run_evals
    uv run python -m evals.run_evals --category B --limit 3
    uv run python -m evals.run_evals --category A,C --output evals/results/latest.json
    uv run python -m evals.run_evals --only-id 16

The suite runs the real FastAPI application (in-process TestClient), real
PostgreSQL, live DeepSeek v4 flash chat completions, and the live AvalAI
embedding + rerank services.  Every scenario is executed in isolation and all
rows it creates (conversations, messages, traces, pending actions, proformas,
audit rows, setup instructions) are deleted afterwards so the database stays
clean.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from evals.harness import EvalHarness, plain_dsn
from evals.reporting import compute_summary, write_run_outputs
from evals.scenarios import CATEGORY_NAMES, SCENARIOS

DEFAULT_OUTPUT = "evals/results/latest.json"


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the live 36-scenario AI evaluation suite"
    )
    parser.add_argument(
        "--category",
        default=None,
        help="Comma-separated category letters to run (e.g. A or B,C)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Run only the first N selected scenarios",
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"Output JSON path (default: {DEFAULT_OUTPUT}); "
        "summary.csv and summary.md are written next to it",
    )
    parser.add_argument(
        "--only-id",
        type=int,
        action="append",
        default=None,
        help="Run only the scenario with this id (may be repeated)",
    )
    parser.add_argument(
        "--fail-on-failure",
        action="store_true",
        help="Exit with code 2 when any scenario fails an automated check",
    )
    return parser.parse_args(argv)


def _parse_categories(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    categories = [part.strip().upper() for part in raw.split(",") if part.strip()]
    if not categories:
        return None
    unknown = sorted(set(categories) - set(CATEGORY_NAMES))
    if unknown:
        raise SystemExit(
            f"Unknown category code(s): {', '.join(unknown)}. "
            f"Valid: {', '.join(sorted(CATEGORY_NAMES))}"
        )
    return categories


def select_scenarios(
    *,
    categories: list[str] | None,
    limit: int | None,
    only_ids: list[int] | None,
) -> list[dict[str, Any]]:
    scenarios = list(SCENARIOS)
    if categories:
        scenarios = [item for item in scenarios if item["category"] in categories]
    if only_ids:
        wanted = set(only_ids)
        scenarios = [item for item in scenarios if item["id"] in wanted]
    if limit is not None:
        scenarios = scenarios[: max(limit, 0)]
    return scenarios


def _preflight() -> dict[str, Any]:
    import psycopg
    from psycopg.rows import dict_row

    from app.core.config import get_settings

    settings = get_settings()
    if not settings.resolved_llm_api_key:
        raise SystemExit(
            "LLM_API_KEY is not configured. Set LLM_API_KEY (or AVALAI_API_KEY / "
            "OPENAI_API_KEY) in .env before running live evals."
        )
    if not settings.resolved_openai_api_key:
        raise SystemExit(
            "AVALAI_API_KEY / OPENAI_API_KEY is not configured; embedding and "
            "rerank calls require it."
        )
    try:
        with psycopg.connect(
            plain_dsn(settings.admin_database_url), autocommit=True, row_factory=dict_row
        ) as conn:
            chunks = int(
                conn.execute(
                    "SELECT count(*) AS n FROM app.knowledge_chunks"
                ).fetchone()["n"]
            )
            docs = int(
                conn.execute(
                    "SELECT count(DISTINCT doc_id) AS n FROM app.knowledge_chunks"
                ).fetchone()["n"]
            )
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(
            f"Cannot connect to PostgreSQL via ADMIN_DATABASE_URL: {exc}"
        ) from exc
    if docs < 7 or chunks < 7:
        raise SystemExit(
            f"Knowledge base is not fully ingested (found {docs}/7 docs, {chunks} chunks). "
            "Run: uv run python -m app.rag.ingest --force"
        )
    return {
        "model": settings.llm_model,
        "llm_base_url": settings.resolved_llm_base_url,
        "llm_temperature": settings.llm_temperature,
        "embedding_model": settings.openai_embedding_model,
        "rerank_model": settings.rerank_model,
        "base_date": settings.base_date.isoformat(),
        "knowledge_docs": docs,
        "knowledge_chunks": chunks,
    }


def _print_summary(summary: dict[str, Any], paths: dict[str, str]) -> None:
    print("", flush=True)
    print(
        f"[evals] automated pass rate: {summary['passed']}/{summary['total_scenarios']} "
        f"({summary['automated_pass_rate']}%)",
        flush=True,
    )
    for item in summary["by_category"]:
        print(
            f"[evals]   {item['category']} {item['name']}: "
            f"{item['passed']}/{item['total']} ({item['pass_rate']}%)",
            flush=True,
        )
    latency = summary["latency_ms"]
    tokens = summary["tokens"]
    print(
        f"[evals] turns={summary['turns_executed']} latency(ms): avg={latency['avg']} "
        f"p50={latency['p50']} p95={latency['p95']} max={latency['max']}",
        flush=True,
    )
    print(
        f"[evals] tokens: prompt={tokens['prompt_tokens_total']} "
        f"completion={tokens['completion_tokens_total']} "
        f"total={tokens['total_tokens_total']} "
        f"(avg {tokens['avg_total_per_turn']}/turn)",
        flush=True,
    )
    print(
        f"[evals] db cleanup ok: {summary['db_cleanup_ok']}; "
        f"manual review pending: {summary['manual_review_pending']}/"
        f"{summary['manual_review_total']}",
        flush=True,
    )
    if summary["failed_scenarios"]:
        print("[evals] failed scenarios:", flush=True)
        for item in summary["failed_scenarios"]:
            print(
                f"[evals]   S{item['id']:02d} ({item['category']}): "
                f"{', '.join(item['failed_checks'])}",
                flush=True,
            )
    if summary.get("informational_failures"):
        print(
            "[evals] informational check failures (diagnostic only):",
            flush=True,
        )
        for item in summary["informational_failures"]:
            print(
                f"[evals]   S{item['id']:02d}: {', '.join(item['checks'])}",
                flush=True,
            )
    print(
        f"[evals] wrote {paths['json']} | {paths['csv']} | {paths['markdown']}",
        flush=True,
    )


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    categories = _parse_categories(args.category)
    scenarios = select_scenarios(
        categories=categories, limit=args.limit, only_ids=args.only_id
    )
    if not scenarios:
        print("No scenarios selected.", file=sys.stderr)
        return 1

    preflight = _preflight()
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.main import app

    settings = get_settings()
    run_id = uuid4().hex[:12]
    started_at = datetime.now(UTC)
    started_monotonic = time.perf_counter()
    print(
        f"[evals] run_id={run_id} scenarios={len(scenarios)}/{len(SCENARIOS)} "
        f"model={preflight['model']} base_url={preflight['llm_base_url']}",
        flush=True,
    )
    print(
        f"[evals] preflight: {preflight['knowledge_docs']} knowledge docs / "
        f"{preflight['knowledge_chunks']} chunks; live DB + LLM + RAG",
        flush=True,
    )

    records: list[dict[str, Any]] = []
    with TestClient(app) as client:
        with EvalHarness(client=client, admin_dsn=settings.admin_database_url) as harness:
            for position, scenario in enumerate(scenarios, start=1):
                record = harness.run_scenario(scenario)
                records.append(record)
                state = "PASS" if record["automated_pass"] else "FAIL"
                failed = [
                    name
                    for name, check in record["automated_checks"].items()
                    if not check["passed"] and check.get("required", True)
                ]
                informational = [
                    name
                    for name, check in record["automated_checks"].items()
                    if not check["passed"] and not check.get("required", True)
                ]
                cleanup_ok = record["db_assertions"]["cleanup"]["ok"]
                print(
                    f"[{position:02d}/{len(scenarios):02d}] S{record['id']:02d} "
                    f"({record['category']}) {state} latency={record['latency_ms']}ms "
                    f"tools={len(record['tool_calls'])} tokens={record['total_tokens']} "
                    f"cleanup={'ok' if cleanup_ok else 'FAIL'}"
                    + (f" failed={failed}" if failed else "")
                    + (f" info_failed={informational}" if informational else ""),
                    flush=True,
                )
                if record.get("harness_error"):
                    print(
                        f"           harness_error={record['harness_error']}", flush=True
                    )

    finished_at = datetime.now(UTC)
    summary = compute_summary(records)
    payload: dict[str, Any] = {
        "run": {
            "run_id": run_id,
            "started_at": started_at.isoformat(),
            "finished_at": finished_at.isoformat(),
            "duration_ms": int(round((time.perf_counter() - started_monotonic) * 1000)),
            **preflight,
            "filters": {
                "categories": categories,
                "limit": args.limit,
                "only_ids": args.only_id,
            },
            "scenario_count": len(records),
            "total_scenarios_defined": len(SCENARIOS),
            "execution": {
                "api": "FastAPI TestClient (real ASGI app, no dependency overrides)",
                "database": "PostgreSQL via DATABASE_URL (real)",
                "llm": "live DeepSeek chat completions",
                "rag": "live AvalAI embeddings + rerank",
            },
        },
        "summary": summary,
        "scenarios": records,
    }
    paths = write_run_outputs(args.output, payload)
    _print_summary(summary, paths)
    if args.fail_on_failure and summary["failed"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
