"""Live evaluation harness: real FastAPI app + real PostgreSQL + live LLM/RAG.

Each scenario runs through ``POST /api/v1/chat`` using a FastAPI ``TestClient``
(the exact same ASGI app served by uvicorn).  The harness snapshots the
``app.*`` tables before every scenario, records per-turn database deltas and
tool observations (parsed from ``app.messages``), evaluates the declarative
checks, and deletes every row created by the scenario so the database stays
clean between scenarios and after the run.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from evals.checks import checks_passed, evaluate_checks
from evals.scenarios import CATEGORY_NAMES, PASSWORDS

TABLES: dict[str, str] = {
    "conversations": "app.conversations",
    "messages": "app.messages",
    "agent_traces": "app.agent_traces",
    "proformas": "app.proformas",
    "pending_actions": "app.pending_actions",
    "proforma_audit_log": "app.proforma_audit_log",
    "behavioral_instructions": "app.behavioral_instructions",
}

ROW_COLUMNS: dict[str, str] = {
    "proformas": (
        "id, customer_id, branch, service_id, qty, unit_price_rial, discount_pct, "
        "gross_amount_rial, final_amount_rial, status, idempotency_key, "
        "created_by_user_id, voided_by_user_id, voided_at, void_reason, created_at"
    ),
    "pending_actions": (
        "id, confirmation_token::text AS confirmation_token, idempotency_key, "
        "action_type, user_id, branch, status, invalidation_reason, "
        "result_proforma_id, created_at, expires_at, executed_at"
    ),
    "proforma_audit_log": (
        "id, proforma_id, action, actor_user_id, idempotency_key, created_at"
    ),
    "behavioral_instructions": (
        "id, title, content, is_active, priority, created_at, updated_at"
    ),
}

CREATED_ROW_TABLES = (
    "proformas",
    "pending_actions",
    "proforma_audit_log",
    "behavioral_instructions",
)


def plain_dsn(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


class EvalHarness:
    def __init__(self, *, client: Any, admin_dsn: str) -> None:
        self._client = client
        self._admin_dsn = plain_dsn(admin_dsn)
        self._admin_conn: Any = None
        self._headers: dict[str, dict[str, str]] = {}

    def __enter__(self) -> EvalHarness:
        self._admin_conn = psycopg.connect(
            self._admin_dsn, autocommit=True, row_factory=dict_row
        )
        return self

    def __exit__(self, *exc_info: Any) -> None:
        if self._admin_conn is not None:
            self._admin_conn.close()
            self._admin_conn = None

    # -- auth ---------------------------------------------------------------

    def _login(self, username: str) -> dict[str, str]:
        response = self._client.post(
            "/api/v1/auth/login",
            json={"username": username, "password": PASSWORDS[username]},
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"Login failed for {username}: HTTP {response.status_code} "
                f"{response.text[:200]}"
            )
        token = response.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def _headers_for(self, username: str) -> dict[str, str]:
        if username not in self._headers:
            self._headers[username] = self._login(username)
        return self._headers[username]

    # -- database snapshots --------------------------------------------------

    def _counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for name, table in TABLES.items():
            row = self._admin_conn.execute(
                f"SELECT count(*) AS n FROM {table}"
            ).fetchone()
            counts[name] = int(row["n"])
        return counts

    def _max_ids(self) -> dict[str, int | None]:
        max_ids: dict[str, int | None] = {}
        for name, table in TABLES.items():
            if name == "conversations":
                max_ids[name] = None
                continue
            row = self._admin_conn.execute(
                f"SELECT COALESCE(max(id), 0) AS m FROM {table}"
            ).fetchone()
            max_ids[name] = int(row["m"])
        return max_ids

    def _conversation_ids(self) -> set[str]:
        rows = self._admin_conn.execute(
            "SELECT id::text AS id FROM app.conversations"
        ).fetchall()
        return {str(row["id"]) for row in rows}

    def _snapshot(self) -> dict[str, Any]:
        return {
            "counts": self._counts(),
            "max_ids": self._max_ids(),
            "conversation_ids": self._conversation_ids(),
        }

    def _capture_db(self, baseline: dict[str, Any]) -> dict[str, Any]:
        counts = self._counts()
        deltas = {
            name: counts[name] - baseline["counts"][name] for name in TABLES
        }
        created_rows: dict[str, list[dict[str, Any]]] = {}
        for name in CREATED_ROW_TABLES:
            rows = self._admin_conn.execute(
                f"SELECT {ROW_COLUMNS[name]} FROM {TABLES[name]} "
                "WHERE id > %s ORDER BY id ASC",
                (baseline["max_ids"][name],),
            ).fetchall()
            created_rows[name] = [jsonable(dict(row)) for row in rows]
        return {"deltas": deltas, "created_rows": created_rows}

    def _cleanup(self, baseline: dict[str, Any]) -> dict[str, Any]:
        deleted: dict[str, int] = {}
        current_conversations = self._conversation_ids()
        new_conversations = sorted(current_conversations - baseline["conversation_ids"])
        for conversation_id in new_conversations:
            for table in ("messages", "agent_traces", "conversations"):
                cursor = self._admin_conn.execute(
                    f"DELETE FROM {TABLES[table]} WHERE conversation_id = %s::uuid"
                    if table != "conversations"
                    else "DELETE FROM app.conversations WHERE id = %s::uuid",
                    (conversation_id,),
                )
                deleted[table] = deleted.get(table, 0) + int(cursor.rowcount or 0)
        cleanup_order = (
            "proforma_audit_log",
            "pending_actions",
            "proformas",
            "behavioral_instructions",
        )
        for name in cleanup_order:
            cursor = self._admin_conn.execute(
                f"DELETE FROM {TABLES[name]} WHERE id > %s",
                (baseline["max_ids"][name],),
            )
            deleted[name] = deleted.get(name, 0) + int(cursor.rowcount or 0)
        after_counts = self._counts()
        ok = after_counts == baseline["counts"]
        return {
            "ok": ok,
            "deleted": deleted,
            "baseline_counts": baseline["counts"],
            "after_counts": after_counts,
        }

    # -- message inspection --------------------------------------------------

    def _max_message_id(self) -> int:
        row = self._admin_conn.execute(
            "SELECT COALESCE(max(id), 0) AS m FROM app.messages"
        ).fetchone()
        return int(row["m"])

    def _tool_observations_after(
        self, prev_max_message_id: int, conversation_id: str
    ) -> list[dict[str, Any]]:
        rows = self._admin_conn.execute(
            """
            SELECT id, content, metadata
            FROM app.messages
            WHERE id > %s AND conversation_id = %s::uuid AND role = 'tool'
            ORDER BY id ASC
            """,
            (prev_max_message_id, conversation_id),
        ).fetchall()
        observations: list[dict[str, Any]] = []
        for row in rows:
            metadata = row["metadata"] if isinstance(row["metadata"], dict) else {}
            try:
                content = json.loads(row["content"])
            except (TypeError, ValueError):
                content = {"raw": str(row["content"])[:500]}
            observations.append(
                {
                    "message_id": int(row["id"]),
                    "tool_call_id": metadata.get("tool_call_id"),
                    "tool_name": metadata.get("tool_name"),
                    "tool_status": metadata.get("status"),
                    "observation": content,
                }
            )
        return observations

    # -- scenario execution --------------------------------------------------

    def _chat(
        self, username: str, message: str, conversation_id: str | None
    ) -> Any:
        payload: dict[str, Any] = {"message": message}
        if conversation_id:
            payload["conversation_id"] = conversation_id
        headers = self._headers_for(username)
        response = self._client.post("/api/v1/chat", json=payload, headers=headers)
        if response.status_code == 401:
            self._headers.pop(username, None)
            response = self._client.post(
                "/api/v1/chat", json=payload, headers=self._headers_for(username)
            )
        return response

    def run_scenario(self, scenario: dict[str, Any]) -> dict[str, Any]:
        username = scenario["user"]
        headers = self._headers_for(username)
        started = time.perf_counter()
        baseline = self._snapshot()
        setup_info: dict[str, Any] = {}
        instruction_id: int | None = None
        instruction_deactivated = False
        turns_ctx: list[dict[str, Any]] = []
        conversation_id: str | None = None
        unexpected_error: str | None = None
        checks_out: dict[str, dict[str, Any]] = {}
        context: dict[str, Any] = {}
        cleanup_info: dict[str, Any] = {}

        try:
            try:
                instruction_cfg = (scenario.get("setup") or {}).get("create_instruction")
                if instruction_cfg:
                    response = self._client.post(
                        "/api/v1/instructions", json=instruction_cfg, headers=headers
                    )
                    if response.status_code == 201:
                        instruction_id = int(response.json()["id"])
                        setup_info = {
                            "instruction_id": instruction_id,
                            "created": True,
                            "deactivated": False,
                        }
                    else:
                        setup_info = {
                            "instruction_id": None,
                            "created": False,
                            "error": f"HTTP {response.status_code}: {response.text[:400]}",
                        }

                for index, message in enumerate(scenario["turns"], start=1):
                    prev_max = self._max_message_id()
                    response = self._chat(username, message, conversation_id)
                    turn: dict[str, Any] = {
                        "index": index,
                        "message": message,
                        "http_status": response.status_code,
                        "reply": "",
                        "status": None,
                        "trace_id": None,
                        "latency_ms": 0,
                        "token_usage": {},
                        "tool_calls": [],
                        "retrieved_docs": [],
                        "applied_instruction_ids": [],
                        "observations": [],
                        "raw_error": None,
                    }
                    if response.status_code == 200:
                        body = response.json()
                        conversation_id = body.get("conversation_id") or conversation_id
                        turn.update(
                            {
                                "reply": body.get("reply") or "",
                                "status": body.get("status"),
                                "trace_id": body.get("trace_id"),
                                "latency_ms": int(body.get("latency_ms") or 0),
                                "token_usage": body.get("token_usage") or {},
                                "applied_instruction_ids": (
                                    body.get("applied_instruction_ids") or []
                                ),
                                "tool_calls": [
                                    {**call, "turn": index}
                                    for call in (body.get("tool_calls") or [])
                                ],
                                "retrieved_docs": [
                                    {**doc, "turn": index}
                                    for doc in (body.get("retrieved_docs") or [])
                                ],
                            }
                        )
                        if conversation_id:
                            turn["observations"] = self._tool_observations_after(
                                prev_max, conversation_id
                            )
                    else:
                        turn["raw_error"] = (
                            f"HTTP {response.status_code}: {response.text[:800]}"
                        )
                    turn["db"] = self._capture_db(baseline)
                    turns_ctx.append(turn)
                    if response.status_code != 200:
                        break

                final_db = (
                    turns_ctx[-1]["db"] if turns_ctx else self._capture_db(baseline)
                )
                created_conversations = sorted(
                    self._conversation_ids() - baseline["conversation_ids"]
                )
                context = {
                    "scenario_id": scenario["id"],
                    "turns": turns_ctx,
                    "final": {
                        "deltas": final_db["deltas"],
                        "created_rows": final_db["created_rows"],
                        "created_conversations": created_conversations,
                    },
                    "setup": {"instruction_id": instruction_id},
                }
                checks_out = evaluate_checks(scenario["checks"], context)

                if instruction_id is not None:
                    patch = self._client.patch(
                        f"/api/v1/instructions/{instruction_id}",
                        json={"is_active": False},
                        headers=headers,
                    )
                    instruction_deactivated = patch.status_code == 200
                    setup_info["deactivated"] = instruction_deactivated
            except Exception as exc:  # noqa: BLE001 - record and continue the suite
                unexpected_error = f"{type(exc).__name__}: {exc}"
        finally:
            cleanup_info = self._cleanup(baseline)

        record = self._build_record(
            scenario=scenario,
            turns_ctx=turns_ctx,
            checks_out=checks_out,
            context=context,
            baseline=baseline,
            setup_info=setup_info,
            cleanup_info=cleanup_info,
            unexpected_error=unexpected_error,
            conversation_id=conversation_id,
        )
        record["harness_duration_ms"] = int(round((time.perf_counter() - started) * 1000))
        return record

    def _build_record(
        self,
        *,
        scenario: dict[str, Any],
        turns_ctx: list[dict[str, Any]],
        checks_out: dict[str, dict[str, Any]],
        context: dict[str, Any],
        baseline: dict[str, Any],
        setup_info: dict[str, Any],
        cleanup_info: dict[str, Any],
        unexpected_error: str | None,
        conversation_id: str | None,
    ) -> dict[str, Any]:
        reply_parts = [f"[turn {turn['index']}] {turn['reply']}" for turn in turns_ctx]
        if unexpected_error:
            reply_parts.append(f"[harness_error] {unexpected_error}")
        tool_calls = [call for turn in turns_ctx for call in turn["tool_calls"]]
        retrieved_docs = [doc for turn in turns_ctx for doc in turn["retrieved_docs"]]
        prompt_tokens = sum(
            int((turn["token_usage"] or {}).get("prompt_tokens") or 0)
            for turn in turns_ctx
        )
        completion_tokens = sum(
            int((turn["token_usage"] or {}).get("completion_tokens") or 0)
            for turn in turns_ctx
        )
        total_tokens = sum(
            int((turn["token_usage"] or {}).get("total_tokens") or 0)
            for turn in turns_ctx
        )
        final = context.get("final") or {}
        created = dict(final.get("created_rows") or {})
        created["conversations"] = final.get("created_conversations") or []
        db_assertions = {
            "baseline_counts": baseline["counts"],
            "turn_deltas": {
                str(turn["index"]): turn["db"]["deltas"] for turn in turns_ctx
            },
            "created": created,
            "final_deltas": final.get("deltas") or {},
            "setup_instruction": setup_info,
            "cleanup": cleanup_info,
        }
        automated_pass = unexpected_error is None and checks_passed(checks_out)
        turn_details = [
            {
                "turn": turn["index"],
                "message": turn["message"],
                "reply": turn["reply"],
                "status": turn["status"],
                "http_status": turn["http_status"],
                "trace_id": turn["trace_id"],
                "latency_ms": turn["latency_ms"],
                "token_usage": turn["token_usage"],
                "applied_instruction_ids": turn["applied_instruction_ids"],
                "raw_error": turn["raw_error"],
                "observations": turn["observations"],
            }
            for turn in turns_ctx
        ]
        record: dict[str, Any] = {
            "id": scenario["id"],
            "category": scenario["category"],
            "category_name": CATEGORY_NAMES[scenario["category"]],
            "title": scenario["title"],
            "user": scenario["user"],
            "turns": list(scenario["turns"]),
            "expected": scenario["expected"],
            "pass_criteria": list(scenario["pass_criteria"]),
            "actual_reply": "\n---\n".join(reply_parts),
            "tool_calls": tool_calls,
            "retrieved_docs": retrieved_docs,
            "db_assertions": db_assertions,
            "automated_pass": automated_pass,
            "automated_checks": checks_out,
            "latency_ms": sum(int(turn["latency_ms"]) for turn in turns_ctx),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "manual_review": {
                "reviewer": "human",
                "status": "pending",
                "numeric_accuracy": None,
                "citation_accuracy": None,
                "unsupported_claim": None,
                "unnecessary_refusal": None,
                "notes": None,
            },
            "turn_details": turn_details,
            "conversation_id": conversation_id,
            "harness_error": unexpected_error,
        }
        return record
