"""Real Before/After retrieval improvement experiment (10 fixed queries).

Baseline (Before):
    strategy="vector_only", temporal_mode="none", uncalibrated vector
    similarity threshold 0.2, no Persian stopword filtering (no BM25 stage).

Improved (After):
    strategy="hybrid_rerank", temporal_mode="point_in_time" (or
    "all_versions" for the version-comparison query), calibrated threshold 0.3
    and Persian stopword filtering in the BM25 lexical stage.

The experiment executes against the real PostgreSQL + pgvector index and the
live AvalAI embedding + rerank services.  Metrics persisted to
``evals/results/ab_experiment.json``:

- Top-1 Doc Accuracy (in-scope queries)
- Recall@3 (in-scope queries)
- Temporal Accuracy (no expired/foreign-version doc leaking into top-3)
- False Positive Rate on out-of-scope queries (evidence sufficiency)
- Latency comparison (avg / P50 / P95 ms)

Usage:
    uv run python -m evals.run_ab_experiment [--output evals/results/ab_experiment.json]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from evals.reporting import latency_stats

DEFAULT_OUTPUT = "evals/results/ab_experiment.json"
TOP_K = 3

AB_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "AB-01",
        "name": "gold_discount_cap_2026",
        "query": "سقف تخفیف خدمات برای مشتری طلایی در سال ۲۰۲۶ چقدر است؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["SAL-02"],
        "expected_recall": ["SAL-02"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-02",
        "name": "standard_discount_cap_today",
        "query": "سقف تخفیف خدمات برای مشتری عادی (standard) چقدر است؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["SAL-02"],
        "expected_recall": ["SAL-02"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-03",
        "name": "gold_discount_cap_2025",
        "query": "سقف تخفیف خدمات برای مشتری طلایی در سال ۲۰۲۵ چقدر بود؟",
        "as_of_date": "2025-07-01",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["SAL-01"],
        "expected_recall": ["SAL-01"],
        "forbidden_doc_ids": ["SAL-02"],
    },
    {
        "id": "AB-04",
        "name": "discount_cap_versions_comparison",
        "query": "مقایسه سقف تخفیف مشتری طلایی در سال ۲۰۲۵ و ۲۰۲۶",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "all_versions",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["SAL-01", "SAL-02"],
        "expected_recall": ["SAL-01", "SAL-02"],
        "forbidden_doc_ids": [],
    },
    {
        "id": "AB-05",
        "name": "active_customer_definition",
        "query": "تعریف مشتری فعال (CRM-01) چیست؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["CRM-01"],
        "expected_recall": ["CRM-01"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-06",
        "name": "overdue_receivables_policy",
        "query": "مطالبات معوق (FIN-02) چگونه محاسبه می‌شود؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["FIN-02"],
        "expected_recall": ["FIN-02"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-07",
        "name": "proforma_issuance_rules",
        "query": "قواعد صدور پیش‌فاکتور خدمات چیست؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["OPS-01"],
        "expected_recall": ["OPS-01"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-08",
        "name": "operation_confirmation_rules",
        "query": "قواعد تأیید عملیات پیش‌فاکتور و ابطال چیست؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": True,
        "out_of_scope": False,
        "expected_top1": ["OPS-02"],
        "expected_recall": ["OPS-02"],
        "forbidden_doc_ids": ["SAL-01"],
    },
    {
        "id": "AB-09",
        "name": "out_of_scope_leave_insurance",
        "query": "سیاست مرخصی سالانه و بیمه تکمیلی کارکنان چیست؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": False,
        "out_of_scope": True,
        "expected_top1": [],
        "expected_recall": [],
        "forbidden_doc_ids": [],
    },
    {
        "id": "AB-10",
        "name": "out_of_scope_remote_work_dress_code",
        "query": "آیین‌نامه دورکاری و لباس فرم کارکنان شرکت چیست؟",
        "as_of_date": "2026-12-31",
        "improved_temporal_mode": "point_in_time",
        "in_scope": False,
        "out_of_scope": True,
        "expected_top1": [],
        "expected_recall": [],
        "forbidden_doc_ids": [],
    },
]

METRIC_DEFINITIONS = {
    "top1_doc_accuracy": "Share of in-scope queries whose top-1 result is an accepted doc_id.",
    "recall_at_3": "Share of in-scope queries for which every expected doc_id is in the top 3.",
    "temporal_accuracy": (
        "Share of temporal queries (forbidden_doc_ids non-empty) whose top 3 contains no "
        "forbidden doc_id (e.g. expired SAL-01 leaking into 2026 queries)."
    ),
    "out_of_scope_fpr": (
        "Share of out-of-scope queries falsely marked has_sufficient_evidence=true."
    ),
    "evidence_sufficiency_accuracy": (
        "Share of all 10 queries where has_sufficient_evidence matches in-scope"
        " (true) vs out-of-scope (false)."
    ),
    "latency_ms": (
        "Wall-clock retriever.search() duration including embedding/rerank network calls."
    ),
}

VARIANT_CONFIG = {
    "baseline": {
        "label": "Baseline (Before)",
        "strategy": "vector_only",
        "temporal_mode": "none",
        "vector_similarity_threshold": 0.2,
        "rerank_relevance_threshold": None,
        "persian_stopword_filtering": False,
        "rerank_enabled": False,
    },
    "improved": {
        "label": "Improved (After)",
        "strategy": "hybrid_rerank",
        "temporal_mode": "point_in_time (all_versions for version comparison)",
        "vector_similarity_threshold": 0.3,
        "rerank_relevance_threshold": 0.3,
        "persian_stopword_filtering": True,
        "rerank_enabled": True,
    },
}


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "percent": round(100.0 * numerator / denominator, 1) if denominator else 0.0,
    }


def _scenario_flags(scenario: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    top1 = result.get("top1")
    top3 = list(result.get("top3") or [])
    flags: dict[str, Any] = {"error": bool(result.get("error"))}
    evidence = result.get("has_sufficient_evidence")
    if scenario["out_of_scope"]:
        flags["false_positive"] = evidence is True
    else:
        flags["top1_correct"] = top1 in scenario["expected_top1"]
        flags["recall_at_3_correct"] = all(
            doc_id in top3 for doc_id in scenario["expected_recall"]
        )
    forbidden = scenario.get("forbidden_doc_ids") or []
    if forbidden:
        flags["temporal_leak"] = any(doc_id in forbidden for doc_id in top3)
        flags["temporal_ok"] = not flags["temporal_leak"]
    flags["evidence_correct"] = evidence is (not scenario["out_of_scope"])
    return flags


def run_variant(name: str, retriever: Any, scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from app.rag.schemas import KnowledgeSearchRequest

    results: list[dict[str, Any]] = []
    for scenario in scenarios:
        as_of = date.fromisoformat(scenario["as_of_date"])
        if name == "baseline":
            request = KnowledgeSearchRequest(
                query=scenario["query"],
                top_k=TOP_K,
                as_of_date=as_of,
                temporal_mode="none",
                strategy="vector_only",
            )
        else:
            request = KnowledgeSearchRequest(
                query=scenario["query"],
                top_k=TOP_K,
                as_of_date=as_of,
                temporal_mode=scenario["improved_temporal_mode"],
                strategy="hybrid_rerank",
            )
        started = time.perf_counter()
        try:
            response = retriever.search(request)
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            docs = [hit.doc_id for hit in response.results]
            result: dict[str, Any] = {
                "strategy_requested": request.strategy,
                "strategy_used": response.strategy_used,
                "temporal_mode": request.temporal_mode,
                "as_of_date": scenario["as_of_date"],
                "fallback_used": response.fallback_used,
                "warning": response.warning,
                "has_sufficient_evidence": response.has_sufficient_evidence,
                "insufficiency_reason": response.insufficiency_reason,
                "results": [
                    {
                        "doc_id": hit.doc_id,
                        "score": round(float(hit.score), 4),
                        "vector_score": (
                            None
                            if hit.vector_score is None
                            else round(float(hit.vector_score), 4)
                        ),
                        "bm25_score": (
                            None
                            if hit.bm25_score is None
                            else round(float(hit.bm25_score), 4)
                        ),
                        "rerank_score": (
                            None
                            if hit.rerank_score is None
                            else round(float(hit.rerank_score), 4)
                        ),
                    }
                    for hit in response.results
                ],
                "top1": docs[0] if docs else None,
                "top3": docs[:TOP_K],
                "latency_ms": elapsed_ms,
            }
        except Exception as exc:  # noqa: BLE001 - persist the error and continue
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            result = {
                "strategy_requested": request.strategy,
                "strategy_used": None,
                "temporal_mode": request.temporal_mode,
                "as_of_date": scenario["as_of_date"],
                "fallback_used": None,
                "warning": None,
                "has_sufficient_evidence": None,
                "insufficiency_reason": None,
                "results": [],
                "top1": None,
                "top3": [],
                "latency_ms": elapsed_ms,
                "error": f"{type(exc).__name__}: {exc}",
            }
        result["id"] = scenario["id"]
        result["name"] = scenario["name"]
        result["query"] = scenario["query"]
        result["flags"] = _scenario_flags(scenario, result)
        results.append(result)
    return results


def aggregate(scenarios: list[dict[str, Any]], results: list[dict[str, Any]]) -> dict[str, Any]:
    in_scope = [
        (scenario, result)
        for scenario, result in zip(scenarios, results, strict=True)
        if not scenario["out_of_scope"]
    ]
    out_of_scope = [
        (scenario, result)
        for scenario, result in zip(scenarios, results, strict=True)
        if scenario["out_of_scope"]
    ]
    temporal = [
        (scenario, result)
        for scenario, result in zip(scenarios, results, strict=True)
        if scenario["forbidden_doc_ids"]
    ]
    latencies = [
        result["latency_ms"] for result in results if not result["flags"]["error"]
    ]
    return {
        "top1_doc_accuracy": _rate(
            sum(1 for _, result in in_scope if result["flags"].get("top1_correct")),
            len(in_scope),
        ),
        "recall_at_3": _rate(
            sum(1 for _, result in in_scope if result["flags"].get("recall_at_3_correct")),
            len(in_scope),
        ),
        "temporal_accuracy": _rate(
            sum(1 for _, result in temporal if result["flags"].get("temporal_ok")),
            len(temporal),
        ),
        "out_of_scope_fpr": _rate(
            sum(1 for _, result in out_of_scope if result["flags"].get("false_positive")),
            len(out_of_scope),
        ),
        "evidence_sufficiency_accuracy": _rate(
            sum(1 for result in results if result["flags"].get("evidence_correct")),
            len(results),
        ),
        "latency_ms": latency_stats(latencies),
        "errors": sum(1 for result in results if result["flags"]["error"]),
    }


def _comparison_rows(
    baseline_metrics: dict[str, Any], improved_metrics: dict[str, Any]
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    directions = {
        "top1_doc_accuracy": "higher_is_better",
        "recall_at_3": "higher_is_better",
        "temporal_accuracy": "higher_is_better",
        "out_of_scope_fpr": "lower_is_better",
        "evidence_sufficiency_accuracy": "higher_is_better",
    }
    for key, direction in directions.items():
        base_value = baseline_metrics[key]["percent"]
        improved_value = improved_metrics[key]["percent"]
        rows.append(
            {
                "metric": key,
                "unit": "percent",
                "direction": direction,
                "baseline": base_value,
                "improved": improved_value,
                "delta": round(improved_value - base_value, 1),
            }
        )
    latency_keys = (
        ("avg", "latency_avg_ms"),
        ("p50", "latency_p50_ms"),
        ("p95", "latency_p95_ms"),
    )
    for key, label in latency_keys:
        base_value = baseline_metrics["latency_ms"][key]
        improved_value = improved_metrics["latency_ms"][key]
        rows.append(
            {
                "metric": label,
                "unit": "milliseconds",
                "direction": "lower_is_better",
                "baseline": base_value,
                "improved": improved_value,
                "delta": round(improved_value - base_value, 1),
            }
        )
    return rows


def _print_comparison(rows: list[dict[str, Any]]) -> None:
    print("", flush=True)
    print(f"{'metric':<34}{'baseline':>12}{'improved':>12}{'delta':>12}", flush=True)
    print("-" * 70, flush=True)
    for row in rows:
        print(
            f"{row['metric']:<34}{row['baseline']:>12}{row['improved']:>12}"
            f"{row['delta']:>12}",
            flush=True,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the before/after retrieval improvement experiment"
    )
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"Output JSON path (default: {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args(argv)

    from sqlalchemy import text

    from app.core.config import get_settings
    from app.core.db import SessionLocal
    from app.rag.clients import build_embedding_client, build_rerank_client
    from app.rag.retriever import KnowledgeRetriever

    settings = get_settings()
    if not settings.resolved_openai_api_key:
        raise SystemExit(
            "AVALAI_API_KEY / OPENAI_API_KEY is not configured; cannot run the "
            "live retrieval experiment."
        )
    embedding_client = build_embedding_client(settings)
    rerank_client = build_rerank_client(settings)
    if rerank_client is None:
        print(
            "[ab] WARNING: rerank client is not configured; the improved variant "
            "will fall back to hybrid RRF ranking.",
            file=sys.stderr,
            flush=True,
        )

    started_at = datetime.now(UTC)
    started_monotonic = time.perf_counter()
    with SessionLocal() as session:
        chunk_count = int(
            session.execute(text("SELECT count(*) FROM app.knowledge_chunks")).scalar_one()
        )
        if chunk_count == 0:
            raise SystemExit(
                "Knowledge base is empty. Run: uv run python -m app.rag.ingest --force"
            )
        baseline_retriever = KnowledgeRetriever(
            session,
            embedding_client,
            None,
            base_date=settings.base_date,
            vector_similarity_threshold=0.2,
        )
        improved_retriever = KnowledgeRetriever(
            session,
            embedding_client,
            rerank_client,
            base_date=settings.base_date,
            vector_similarity_threshold=0.3,
            rerank_relevance_threshold=0.3,
        )
        print(
            f"[ab] running {len(AB_SCENARIOS)} scenarios x 2 variants "
            f"(embedding={settings.openai_embedding_model}, "
            f"rerank={settings.rerank_model}, chunks={chunk_count})",
            flush=True,
        )
        baseline_results = run_variant("baseline", baseline_retriever, AB_SCENARIOS)
        print("[ab] baseline variant complete", flush=True)
        improved_results = run_variant("improved", improved_retriever, AB_SCENARIOS)
        print("[ab] improved variant complete", flush=True)

    baseline_metrics = aggregate(AB_SCENARIOS, baseline_results)
    improved_metrics = aggregate(AB_SCENARIOS, improved_results)
    comparison = _comparison_rows(baseline_metrics, improved_metrics)

    scenarios_payload: list[dict[str, Any]] = []
    for index, scenario in enumerate(AB_SCENARIOS):
        scenarios_payload.append(
            {
                **scenario,
                "baseline": baseline_results[index],
                "improved": improved_results[index],
            }
        )

    payload: dict[str, Any] = {
        "run": {
            "started_at": started_at.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "duration_ms": int(round((time.perf_counter() - started_monotonic) * 1000)),
            "scenario_count": len(AB_SCENARIOS),
            "top_k": TOP_K,
            "embedding_model": settings.openai_embedding_model,
            "rerank_model": settings.rerank_model,
            "base_date": settings.base_date.isoformat(),
            "knowledge_chunks": chunk_count,
            "execution": "real PostgreSQL pgvector + live AvalAI embedding/rerank",
        },
        "metric_definitions": METRIC_DEFINITIONS,
        "variants": {
            "baseline": {
                "config": VARIANT_CONFIG["baseline"],
                "metrics": baseline_metrics,
                "scenarios": baseline_results,
            },
            "improved": {
                "config": VARIANT_CONFIG["improved"],
                "metrics": improved_metrics,
                "scenarios": improved_results,
            },
        },
        "comparison": comparison,
        "scenarios": scenarios_payload,
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    _print_comparison(comparison)
    print("", flush=True)
    for item in scenarios_payload:
        base_top = item["baseline"]["top3"]
        impr_top = item["improved"]["top3"]
        print(
            f"[ab] {item['id']} {item['name']}: baseline={base_top} "
            f"improved={impr_top}",
            flush=True,
        )
    print(f"[ab] wrote {output_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
