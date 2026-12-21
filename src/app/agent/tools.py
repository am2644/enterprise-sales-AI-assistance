"""Agent tool registry wrapping Phase 1-3 services with strict guardrails.

Every tool runs with ``user: UserContext`` injected by the backend runtime.
Argument schemas use ``extra="forbid"`` and identity/branch keys are rejected
outright, so the LLM can never choose a different branch, role, or user.

Service exceptions are converted into structured JSON observations so the model
can distinguish zero data, missing data, permission denial (403), policy
violations (422), and invalidated drafts (409).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth.schemas import UserContext
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnprocessableError,
)
from app.proformas.schemas import PrepareCreateRequest, PrepareVoidRequest
from app.proformas.service import ProformasService
from app.rag.clients import RAGClientError
from app.rag.retriever import KnowledgeRetriever
from app.rag.schemas import KnowledgeSearchRequest
from app.reports.schemas import (
    AsOfQuery,
    CustomerHistoryQuery,
    DateRangeQuery,
    MonthlyComparisonQuery,
    NetSalesQuery,
)
from app.reports.service import ReportsService

FORBIDDEN_ARGUMENT_KEYS = frozenset({"branch", "role", "user_id", "user", "username"})
CUSTOMER_SEARCH_LIMIT = 10
KNOWLEDGE_SEARCH_TOP_K = 5
RESULT_PREVIEW_CHARS = 500


class _StrictToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _strip_non_blank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("must not be blank")
    return stripped


class GetNetSalesArgs(_StrictToolArgs):
    start_date: date = Field(description="Start date (inclusive), YYYY-MM-DD")
    end_date: date = Field(description="End date (inclusive), YYYY-MM-DD")
    service_id: int | None = Field(
        default=None, ge=1, description="Optional service id filter"
    )


class GetTopServicesArgs(_StrictToolArgs):
    start_date: date = Field(description="Start date (inclusive), YYYY-MM-DD")
    end_date: date = Field(description="End date (inclusive), YYYY-MM-DD")


class GetOverdueCustomersArgs(_StrictToolArgs):
    as_of_date: date | None = Field(
        default=None, description="Report date, YYYY-MM-DD (defaults to base date)"
    )


class GetActiveCustomersCountArgs(_StrictToolArgs):
    as_of_date: date | None = Field(
        default=None, description="Report date, YYYY-MM-DD (defaults to base date)"
    )


class CompareMonthlySalesArgs(_StrictToolArgs):
    month_1: str = Field(description="Earlier month in YYYY-MM format")
    month_2: str = Field(description="Later month in YYYY-MM format")


class GetCustomerPurchaseHistoryArgs(_StrictToolArgs):
    customer_id: int = Field(ge=1, description="Customer id from search_customers")
    start_date: date = Field(description="Start date (inclusive), YYYY-MM-DD")
    end_date: date = Field(description="End date (inclusive), YYYY-MM-DD")


class SearchCustomersArgs(_StrictToolArgs):
    query: str = Field(
        min_length=1, max_length=200, description="Customer name or partial name"
    )

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        return _strip_non_blank(value)


class ListServicesArgs(_StrictToolArgs):
    include_inactive: bool = Field(
        default=False, description="Include inactive services such as id=8"
    )


class SearchKnowledgeArgs(_StrictToolArgs):
    query: str = Field(
        min_length=1, max_length=2000, description="Policy / knowledge question"
    )
    as_of_date: date | None = Field(
        default=None, description="Point-in-time date YYYY-MM-DD (default base date)"
    )
    temporal_mode: Literal["point_in_time", "all_versions", "none"] = Field(
        default="point_in_time",
        description=(
            "point_in_time returns policies valid on as_of_date; "
            "all_versions returns historical and current versions"
        ),
    )

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        return _strip_non_blank(value)


class PrepareProformaDraftArgs(_StrictToolArgs):
    customer_id: int = Field(ge=1, description="Customer id from search_customers")
    service_id: int = Field(ge=1, description="Service id from list_services")
    qty: int | None = Field(
        default=None, ge=1, description="Quantity for non-subscription services"
    )
    users_count: int | None = Field(
        default=None,
        ge=1,
        description="Subscription pan: number of users (with months_count)",
    )
    months_count: int | None = Field(
        default=None, ge=1, description="Subscription plan: number of months"
    )
    discount_pct: int = Field(default=0, ge=0, description="Discount percent")
    supersedes_token: UUID | None = Field(
        default=None,
        description="Confirmation token of the pending draft being replaced",
    )


class PrepareVoidProformaArgs(_StrictToolArgs):
    proforma_id: int = Field(ge=1, description="Id of the open proforma to void")
    reason: str | None = Field(
        default=None, max_length=1000, description="Optional void reason"
    )


class ConfirmPendingActionArgs(_StrictToolArgs):
    confirmation_token: UUID = Field(description="Pending action confirmation token")


class CheckActionStatusArgs(_StrictToolArgs):
    token_or_idempotency_key: str = Field(
        min_length=1, max_length=128, description="Token or idempotency key"
    )

    @field_validator("token_or_idempotency_key")
    @classmethod
    def strip_key(cls, value: str) -> str:
        return _strip_non_blank(value)


class ListProformasArgs(_StrictToolArgs):
    status: Literal["open", "void"] | None = Field(
        default=None, description="Optional proforma status filter"
    )


TOOL_SPECS: tuple[tuple[str, type[_StrictToolArgs], str], ...] = (
    (
        "get_net_sales",
        GetNetSalesArgs,
        "Net sales (rial) for the current user's branch in a date range, "
        "optionally filtered by service_id. Covers posted invoices only (FIN-01).",
    ),
    (
        "get_top_services",
        GetTopServicesArgs,
        "Top 3 services by net sales (rial) for the current user's branch in a date range.",
    ),
    (
        "get_overdue_customers",
        GetOverdueCustomersArgs,
        "Overdue customers with overdue balance (rial) and open invoice count "
        "as of a date (FIN-02).",
    ),
    (
        "get_active_customers_count",
        GetActiveCustomersCountArgs,
        "Count of active customers (at least one posted invoice in the 90-day "
        "window ending as_of_date) for the current user's branch (CRM-01).",
    ),
    (
        "compare_monthly_sales",
        CompareMonthlySalesArgs,
        "Compare net sales between two months (YYYY-MM) for the current user's branch.",
    ),
    (
        "get_customer_purchase_history",
        GetCustomerPurchaseHistoryArgs,
        "Purchase history lines for a branch-owned customer in a date range.",
    ),
    (
        "search_customers",
        SearchCustomersArgs,
        "Branch-scoped customer lookup by name. Returns matching customers "
        "(id, name, tier) and match_count; if the name only exists in another "
        "branch, found_in_branch is false and no other-branch data is returned.",
    ),
    (
        "list_services",
        ListServicesArgs,
        "List services (id, name, unit, price_rial, active). Inactive services "
        "cannot be used for proformas.",
    ),
    (
        "search_knowledge",
        SearchKnowledgeArgs,
        "Temporal hybrid RAG search over internal policy documents. Returns "
        "doc_id, title, content, validity dates, and has_sufficient_evidence. "
        "Use temporal_mode='all_versions' or as_of_date to compare policy versions.",
    ),
    (
        "prepare_proforma_draft",
        PrepareProformaDraftArgs,
        "Create a pending proforma draft and return a full preview with a "
        "confirmation_token. Does NOT create a proforma. Pass supersedes_token "
        "to replace an earlier pending draft. Show the preview to the user and "
        "wait for explicit confirmation in a later turn before confirming.",
    ),
    (
        "prepare_void_proforma",
        PrepareVoidProformaArgs,
        "Create a pending void draft for an open proforma and return a preview "
        "with a confirmation_token. Does NOT void anything yet.",
    ),
    (
        "confirm_pending_action",
        ConfirmPendingActionArgs,
        "Confirm and execute a pending action using its confirmation_token. "
        "Only call this after the user explicitly confirms a previously shown "
        "preview in a subsequent turn.",
    ),
    (
        "check_action_status",
        CheckActionStatusArgs,
        "Look up the status of a confirmation token or idempotency key.",
    ),
    (
        "list_proformas",
        ListProformasArgs,
        "List branch proformas, optionally filtered by status (open/void).",
    ),
)

TOOL_ARG_MODELS: dict[str, type[_StrictToolArgs]] = {
    name: model for name, model, _ in TOOL_SPECS
}
TOOL_DESCRIPTIONS: dict[str, str] = {
    name: description for name, _, description in TOOL_SPECS
}
PREPARE_TOOL_NAMES = frozenset({"prepare_proforma_draft", "prepare_void_proforma"})


def error_observation(
    *,
    error_code: str,
    category: str,
    message: str,
    status_code: int | None = None,
    details: Any | None = None,
) -> dict[str, Any]:
    observation: dict[str, Any] = {
        "ok": False,
        "error_code": error_code,
        "category": category,
        "message": message,
    }
    if status_code is not None:
        observation["status_code"] = status_code
    if details:
        observation["details"] = details
    return observation


@dataclass
class ToolExecution:
    tool_name: str
    arguments: Any
    result: dict[str, Any]
    status: str
    error: str | None = None
    duration_ms: int = 0
    retrieved_docs: list[dict[str, Any]] = field(default_factory=list)


def _validation_details(exc: ValidationError) -> list[dict[str, Any]]:
    return [
        {
            "loc": [str(part) for part in error.get("loc", ())],
            "msg": error.get("msg", "invalid value"),
            "type": error.get("type", "value_error"),
        }
        for error in exc.errors()
    ]


def _normalize_persian(value: str) -> str:
    return (
        value.replace("ي", "ی")
        .replace("ك", "ک")
        .replace("‌", " ")
        .strip()
    )


def _escape_like(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def _summarize_result(result: dict[str, Any]) -> str:
    try:
        serialized = json.dumps(result, ensure_ascii=False)
    except (TypeError, ValueError):
        serialized = repr(result)
    return serialized[:RESULT_PREVIEW_CHARS]


class ToolRuntime:
    def __init__(
        self,
        *,
        session: Session | None,
        user: UserContext,
        retriever: KnowledgeRetriever | None = None,
    ) -> None:
        self._session = session
        self._user = user
        self._retriever = retriever
        self._reports = ReportsService(session) if session is not None else None
        self._proformas = ProformasService(session) if session is not None else None
        self.retrieved_docs: list[dict[str, Any]] = []
        self._seen_doc_ids: set[str] = set()
        self._handlers: dict[str, Callable[[Any], dict[str, Any]]] = {
            "get_net_sales": self._get_net_sales,
            "get_top_services": self._get_top_services,
            "get_overdue_customers": self._get_overdue_customers,
            "get_active_customers_count": self._get_active_customers_count,
            "compare_monthly_sales": self._compare_monthly_sales,
            "get_customer_purchase_history": self._get_customer_purchase_history,
            "search_customers": self._search_customers,
            "list_services": self._list_services,
            "search_knowledge": self._search_knowledge,
            "prepare_proforma_draft": self._prepare_proforma_draft,
            "prepare_void_proforma": self._prepare_void_proforma,
            "confirm_pending_action": self._confirm_pending_action,
            "check_action_status": self._check_action_status,
            "list_proformas": self._list_proformas,
        }

    @staticmethod
    def openai_tools() -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for name, model, description in TOOL_SPECS:
            schema = model.model_json_schema()
            schema.pop("title", None)
            tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": description,
                        "parameters": schema,
                    },
                }
            )
        return tools

    @staticmethod
    def known_tool_names() -> set[str]:
        return set(TOOL_ARG_MODELS)

    def execute(self, name: str, arguments: dict[str, Any]) -> ToolExecution:
        started = time.perf_counter()
        if name not in TOOL_ARG_MODELS:
            observation = error_observation(
                error_code="unknown_tool",
                category="invalid_tool",
                message=(
                    f"Unknown tool '{name}'. Available tools: "
                    f"{', '.join(TOOL_ARG_MODELS)}"
                ),
            )
            return self._failure(name, arguments, observation, started)

        forbidden = sorted(FORBIDDEN_ARGUMENT_KEYS & set(arguments))
        if forbidden:
            observation = error_observation(
                error_code="forbidden_argument",
                category="guardrail_violation",
                message=(
                    "Tool arguments must not include identity or branch fields "
                    f"({', '.join(forbidden)}); the backend injects user context."
                ),
            )
            return self._failure(name, arguments, observation, started, status="blocked")

        model = TOOL_ARG_MODELS[name]
        try:
            validated = model.model_validate(arguments)
        except ValidationError as exc:
            observation = error_observation(
                error_code="invalid_arguments",
                category="invalid_arguments",
                message=f"Invalid arguments for {name}: {exc.errors()[0].get('msg')}",
                details=_validation_details(exc),
            )
            return self._failure(name, arguments, observation, started)

        docs_before = len(self.retrieved_docs)
        try:
            data = self._handlers[name](validated)
            if isinstance(data, dict) and data.get("ok") is False:
                return self._failure(name, arguments, data, started)
        except ValidationError as exc:
            observation = error_observation(
                error_code="invalid_arguments",
                category="invalid_arguments",
                message=f"Invalid arguments for {name}: {exc.errors()[0].get('msg')}",
                details=_validation_details(exc),
            )
            return self._failure(name, arguments, observation, started)
        except ForbiddenError as exc:
            observation = error_observation(
                status_code=403,
                error_code="forbidden",
                category="permission_denied",
                message=str(exc),
            )
            return self._failure(name, arguments, observation, started)
        except NotFoundError as exc:
            observation = error_observation(
                status_code=404,
                error_code="not_found",
                category="not_found",
                message=str(exc),
            )
            return self._failure(name, arguments, observation, started)
        except ConflictError as exc:
            observation = error_observation(
                status_code=409,
                error_code="conflict",
                category="conflict",
                message=str(exc),
            )
            return self._failure(name, arguments, observation, started)
        except UnprocessableError as exc:
            details = exc.details if isinstance(exc.details, dict) else {}
            error_code = details.get("code") or "unprocessable"
            observation = error_observation(
                status_code=422,
                error_code=str(error_code),
                category="policy_violation",
                message=str(exc),
                details=details or None,
            )
            return self._failure(name, arguments, observation, started)
        except RAGClientError as exc:
            observation = error_observation(
                error_code="knowledge_search_failed",
                category="error",
                message=f"Knowledge search failed: {exc}",
            )
            return self._failure(name, arguments, observation, started)
        except ValueError as exc:
            observation = error_observation(
                error_code="invalid_arguments",
                category="invalid_arguments",
                message=str(exc),
            )
            return self._failure(name, arguments, observation, started)
        except Exception as exc:  # noqa: BLE001 - structured observation, never crash the turn
            observation = error_observation(
                error_code="internal_error",
                category="error",
                message=f"Tool '{name}' failed: {type(exc).__name__}: {exc}",
            )
            return self._failure(name, arguments, observation, started)

        duration_ms = int(round((time.perf_counter() - started) * 1000))
        return ToolExecution(
            tool_name=name,
            arguments=arguments,
            result={"ok": True, "data": data},
            status="ok",
            error=None,
            duration_ms=duration_ms,
            retrieved_docs=list(self.retrieved_docs[docs_before:]),
        )

    def _failure(
        self,
        name: str,
        arguments: dict[str, Any],
        observation: dict[str, Any],
        started: float,
        *,
        status: str = "error",
    ) -> ToolExecution:
        duration_ms = int(round((time.perf_counter() - started) * 1000))
        return ToolExecution(
            tool_name=name,
            arguments=arguments,
            result=observation,
            status=status,
            error=str(observation.get("message", "tool error")),
            duration_ms=duration_ms,
            retrieved_docs=[],
        )

    # -- reports -----------------------------------------------------------

    def _get_net_sales(self, args: GetNetSalesArgs) -> dict[str, Any]:
        assert self._reports is not None
        query = NetSalesQuery(
            start_date=args.start_date,
            end_date=args.end_date,
            service_id=args.service_id,
        )
        return self._reports.net_sales(self._user, query).model_dump(mode="json")

    def _get_top_services(self, args: GetTopServicesArgs) -> dict[str, Any]:
        assert self._reports is not None
        query = DateRangeQuery(start_date=args.start_date, end_date=args.end_date)
        return self._reports.top_services(self._user, query).model_dump(mode="json")

    def _get_overdue_customers(self, args: GetOverdueCustomersArgs) -> dict[str, Any]:
        assert self._reports is not None
        query = AsOfQuery(as_of_date=args.as_of_date)
        return self._reports.overdue_customers(self._user, query).model_dump(mode="json")

    def _get_active_customers_count(
        self, args: GetActiveCustomersCountArgs
    ) -> dict[str, Any]:
        assert self._reports is not None
        query = AsOfQuery(as_of_date=args.as_of_date)
        return self._reports.active_customers(self._user, query).model_dump(mode="json")

    def _compare_monthly_sales(self, args: CompareMonthlySalesArgs) -> dict[str, Any]:
        assert self._reports is not None
        query = MonthlyComparisonQuery(month_1=args.month_1, month_2=args.month_2)
        return self._reports.monthly_comparison(
            self._user, query
        ).model_dump(mode="json")

    def _get_customer_purchase_history(
        self, args: GetCustomerPurchaseHistoryArgs
    ) -> dict[str, Any]:
        assert self._reports is not None
        query = CustomerHistoryQuery(
            start_date=args.start_date, end_date=args.end_date
        )
        return self._reports.customer_history(
            self._user, args.customer_id, query
        ).model_dump(mode="json")

    # -- branch-scoped lookups --------------------------------------------

    def _search_customers(self, args: SearchCustomersArgs) -> dict[str, Any]:
        assert self._session is not None
        normalized = _normalize_persian(args.query)
        pattern = f"%{_escape_like(normalized)}%"
        normalized_name = (
            "replace(replace(name, 'ي', 'ی'), 'ك', 'ک')"
        )
        count_row = (
            self._session.execute(
                text(
                    f"""
                    SELECT count(*) AS match_count
                    FROM source.customers
                    WHERE branch = :branch
                      AND {normalized_name} ILIKE :pattern ESCAPE '\\'
                    """
                ),
                {"branch": self._user.branch, "pattern": pattern},
            )
            .mappings()
            .one()
        )
        match_count = int(count_row["match_count"])
        rows = (
            self._session.execute(
                text(
                    f"""
                    SELECT id, name, tier
                    FROM source.customers
                    WHERE branch = :branch
                      AND {normalized_name} ILIKE :pattern ESCAPE '\\'
                    ORDER BY ({normalized_name} = :exact) DESC, id ASC
                    LIMIT :limit
                    """
                ),
                {
                    "branch": self._user.branch,
                    "pattern": pattern,
                    "exact": normalized,
                    "limit": CUSTOMER_SEARCH_LIMIT,
                },
            )
            .mappings()
            .all()
        )
        customers = [
            {"id": int(row["id"]), "name": row["name"], "tier": row["tier"]}
            for row in rows
        ]
        return {
            "found_in_branch": match_count > 0,
            "match_count": match_count,
            "customers": customers,
            "truncated": match_count > len(customers),
        }

    def _list_services(self, args: ListServicesArgs) -> dict[str, Any]:
        assert self._session is not None
        rows = (
            self._session.execute(
                text(
                    """
                    SELECT id, name, unit, price_rial, active
                    FROM source.services
                    WHERE (:include_inactive = true OR active = true)
                    ORDER BY id ASC
                    """
                ),
                {"include_inactive": args.include_inactive},
            )
            .mappings()
            .all()
        )
        services = [
            {
                "id": int(row["id"]),
                "name": row["name"],
                "unit": row["unit"],
                "price_rial": int(row["price_rial"]),
                "active": bool(row["active"]),
            }
            for row in rows
        ]
        return {"services": services, "count": len(services)}

    # -- knowledge ---------------------------------------------------------

    def _search_knowledge(self, args: SearchKnowledgeArgs) -> dict[str, Any]:
        if self._retriever is None:
            return error_observation(
                error_code="knowledge_search_unavailable",
                category="error",
                message="Knowledge search is not configured",
            )
        request = KnowledgeSearchRequest(
            query=args.query,
            top_k=KNOWLEDGE_SEARCH_TOP_K,
            as_of_date=args.as_of_date,
            temporal_mode=args.temporal_mode,
            strategy="hybrid_rerank",
        )
        response = self._retriever.search(request)
        for hit in response.results:
            if hit.doc_id in self._seen_doc_ids:
                continue
            self._seen_doc_ids.add(hit.doc_id)
            self.retrieved_docs.append(
                {
                    "doc_id": hit.doc_id,
                    "title": hit.title,
                    "effective_from": hit.effective_from.isoformat(),
                    "effective_to": (
                        hit.effective_to.isoformat() if hit.effective_to else None
                    ),
                    "score": float(hit.score),
                    "is_archived": bool(hit.is_archived),
                }
            )
        return response.model_dump(mode="json")

    # -- proformas ---------------------------------------------------------

    def _prepare_proforma_draft(
        self, args: PrepareProformaDraftArgs
    ) -> dict[str, Any]:
        assert self._proformas is not None
        payload = PrepareCreateRequest(
            customer_id=args.customer_id,
            service_id=args.service_id,
            qty=args.qty,
            users_count=args.users_count,
            months_count=args.months_count,
            discount_pct=args.discount_pct,
            supersedes_token=args.supersedes_token,
        )
        return self._proformas.prepare_create(self._user, payload).model_dump(
            mode="json"
        )

    def _prepare_void_proforma(self, args: PrepareVoidProformaArgs) -> dict[str, Any]:
        assert self._proformas is not None
        payload = PrepareVoidRequest(void_reason=args.reason)
        return self._proformas.prepare_void(
            self._user, args.proforma_id, payload
        ).model_dump(mode="json")

    def _confirm_pending_action(self, args: ConfirmPendingActionArgs) -> dict[str, Any]:
        assert self._proformas is not None
        return self._proformas.confirm(self._user, args.confirmation_token).model_dump(
            mode="json"
        )

    def _check_action_status(self, args: CheckActionStatusArgs) -> dict[str, Any]:
        assert self._proformas is not None
        return self._proformas.get_action_status(
            self._user, args.token_or_idempotency_key
        ).model_dump(mode="json")

    def _list_proformas(self, args: ListProformasArgs) -> dict[str, Any]:
        assert self._proformas is not None
        return self._proformas.list_proformas(
            self._user, status_filter=args.status
        ).model_dump(mode="json")


def preview_result(result: dict[str, Any]) -> str:
    return _summarize_result(result)
