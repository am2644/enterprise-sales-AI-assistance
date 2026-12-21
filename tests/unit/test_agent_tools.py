from datetime import date

import pytest

from app.agent.tools import (
    FORBIDDEN_ARGUMENT_KEYS,
    TOOL_ARG_MODELS,
    ToolRuntime,
)
from app.auth.schemas import UserContext
from app.rag.schemas import KnowledgeHit, KnowledgeSearchResponse

USER = UserContext(
    user_id=1, username="sales_tehran", role="sales", branch="تهران"
)

EXPECTED_TOOLS = {
    "get_net_sales",
    "get_top_services",
    "get_overdue_customers",
    "get_active_customers_count",
    "compare_monthly_sales",
    "get_customer_purchase_history",
    "search_customers",
    "list_services",
    "search_knowledge",
    "prepare_proforma_draft",
    "prepare_void_proforma",
    "confirm_pending_action",
    "check_action_status",
    "list_proformas",
}


def test_openai_tool_schemas_cover_all_tools_and_forbid_identity_fields():
    tools = ToolRuntime.openai_tools()
    names = {tool["function"]["name"] for tool in tools}
    assert len(tools) == 14
    assert names == EXPECTED_TOOLS
    assert ToolRuntime.known_tool_names() == EXPECTED_TOOLS
    assert set(TOOL_ARG_MODELS) == EXPECTED_TOOLS

    for tool in tools:
        assert tool["type"] == "function"
        function = tool["function"]
        assert function["description"]
        parameters = function["parameters"]
        assert parameters["type"] == "object"
        assert parameters.get("additionalProperties") is False
        prop_names = set(parameters.get("properties", {}))
        assert prop_names.isdisjoint(FORBIDDEN_ARGUMENT_KEYS)
        assert all(
            name not in FORBIDDEN_ARGUMENT_KEYS
            for name in parameters.get("required", [])
        )

    by_name = {tool["function"]["name"]: tool["function"] for tool in tools}
    assert set(by_name["get_net_sales"]["parameters"]["required"]) == {
        "start_date",
        "end_date",
    }
    assert "query" in by_name["search_customers"]["parameters"]["required"]
    assert "query" in by_name["search_knowledge"]["parameters"]["required"]
    assert by_name["search_knowledge"]["parameters"]["properties"]["temporal_mode"][
        "enum"
    ] == ["point_in_time", "all_versions", "none"]
    assert set(by_name["prepare_proforma_draft"]["parameters"]["required"]) == {
        "customer_id",
        "service_id",
    }


def test_runtime_rejects_unknown_tool_and_forbidden_arguments_without_db():
    runtime = ToolRuntime(session=None, user=USER)

    unknown = runtime.execute("delete_everything", {})
    assert unknown.status == "error"
    assert unknown.result["ok"] is False
    assert unknown.result["error_code"] == "unknown_tool"
    assert unknown.result["category"] == "invalid_tool"

    for forbidden in ("branch", "role", "user_id"):
        outcome = runtime.execute(
            "prepare_proforma_draft",
            {"customer_id": 1, "service_id": 1, "qty": 1, forbidden: "x"},
        )
        assert outcome.status == "blocked"
        assert outcome.result["ok"] is False
        assert outcome.result["error_code"] == "forbidden_argument"
        assert outcome.result["category"] == "guardrail_violation"


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("list_services", {"bogus": True}),
        ("get_net_sales", {"start_date": "not-a-date", "end_date": "2026-12-31"}),
        ("search_customers", {"query": "   "}),
        ("confirm_pending_action", {"confirmation_token": "not-a-uuid"}),
        ("compare_monthly_sales", {"month_1": "2026-11"}),
    ],
)
def test_runtime_validates_argument_schema(name, arguments):
    runtime = ToolRuntime(session=None, user=USER)
    outcome = runtime.execute(name, arguments)
    assert outcome.status == "error"
    assert outcome.result["ok"] is False
    assert outcome.result["error_code"] == "invalid_arguments"
    assert outcome.result["category"] == "invalid_arguments"


def test_runtime_search_knowledge_without_retriever_is_structured_error():
    runtime = ToolRuntime(session=None, user=USER)
    outcome = runtime.execute("search_knowledge", {"query": "سقف تخفیف"})
    assert outcome.status == "error"
    assert outcome.result["ok"] is False
    assert outcome.result["error_code"] == "knowledge_search_unavailable"


class FakeRetriever:
    def __init__(self) -> None:
        self.requests = []

    def search(self, request):
        self.requests.append(request)
        return KnowledgeSearchResponse(
            query=request.query,
            as_of_date=date(2026, 12, 31),
            temporal_mode=request.temporal_mode,
            requested_strategy=request.strategy,
            strategy_used="hybrid_rerank",
            fallback_used=False,
            warning=None,
            has_sufficient_evidence=True,
            insufficiency_reason=None,
            results=[
                KnowledgeHit(
                    doc_id="SAL-02",
                    title="تخفیف خدمات",
                    content="سقف تخفیف طلایی ۱۰ درصد است.",
                    effective_from=date(2026, 1, 1),
                    effective_to=None,
                    is_archived=False,
                    is_valid_at_base_date=True,
                    score=0.91,
                    strategy_used="hybrid_rerank",
                    fallback_used=False,
                    has_sufficient_evidence=True,
                    insufficiency_reason=None,
                )
            ],
        )


def test_runtime_search_knowledge_records_docs_once_and_uses_hybrid_rerank():
    retriever = FakeRetriever()
    runtime = ToolRuntime(session=None, user=USER, retriever=retriever)

    first = runtime.execute(
        "search_knowledge", {"query": "سقف تخفیف طلایی", "temporal_mode": "all_versions"}
    )
    second = runtime.execute("search_knowledge", {"query": "سقف تخفیف طلایی"})

    assert first.status == "ok"
    assert first.result["ok"] is True
    assert first.result["data"]["results"][0]["doc_id"] == "SAL-02"
    assert first.result["data"]["strategy_used"] == "hybrid_rerank"
    assert len(retriever.requests) == 2
    assert retriever.requests[0].strategy == "hybrid_rerank"
    assert retriever.requests[0].temporal_mode == "all_versions"
    assert retriever.requests[1].temporal_mode == "point_in_time"
    assert second.status == "ok"

    assert runtime.retrieved_docs == [
        {
            "doc_id": "SAL-02",
            "title": "تخفیف خدمات",
            "effective_from": "2026-01-01",
            "effective_to": None,
            "score": 0.91,
            "is_archived": False,
        }
    ]
