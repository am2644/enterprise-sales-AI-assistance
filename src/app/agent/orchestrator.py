"""Multi-turn agent orchestrator with tracing and code-level guardrails.

The orchestrator owns the tool-calling loop: it injects the authenticated
``UserContext`` into every tool, blocks same-turn confirmation, feeds structured
tool-error observations back to the model for self-correction, and always
persists a trace row with an honest status.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.orm import Session

from app.agent.llm_client import (
    LLMClient,
    LLMError,
    LLMInvalidOutputError,
    LLMRateLimitError,
    LLMTimeoutError,
    TokenUsage,
)
from app.agent.prompts import BASE_DATE_ISO, build_system_prompt
from app.agent.repository import (
    AgentRepository,
    ConversationRow,
    MessageRow,
    PendingActionContext,
    TraceRow,
)
from app.agent.schemas import (
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationOut,
    MessageOut,
    RetrievedDocOut,
    TokenUsageOut,
    ToolCallTraceOut,
    TraceListResponse,
    TraceOut,
)
from app.agent.tools import (
    FORBIDDEN_ARGUMENT_KEYS,
    PREPARE_TOOL_NAMES,
    ToolRuntime,
    error_observation,
    preview_result,
)
from app.auth.schemas import UserContext
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, NotFoundError
from app.instructions.service import get_active_instructions
from app.rag.clients import EmbeddingClient, RerankClient
from app.rag.retriever import KnowledgeRetriever

HISTORY_LIMIT = 40

TIMEOUT_REPLY = (
    "متأسفم، پاسخ سرویس هوش مصنوعی بیش از حد مجاز طول کشید و درخواست ناتمام ماند. "
    "هیچ عملیاتی انجام نشد؛ لطفاً دوباره تلاش کنید."
)
RATE_LIMIT_REPLY = (
    "سرویس هوش مصنوعی در حال حاضر محدودیت نرخ درخواست دارد. "
    "لطفاً چند لحظه بعد دوباره تلاش کنید. هیچ عملیاتی انجام نشد."
)
INVALID_OUTPUT_REPLY = (
    "پاسخ مدل معتبر نبود و امکان تکمیل درخواست وجود نداشت. "
    "هیچ عملیاتی انجام نشد؛ لطفاً درخواست را دوباره یا شفاف‌تر مطرح کنید."
)
ERROR_REPLY = (
    "خطایی در پردازش درخواست رخ داد و پاسخ کاملی تولید نشد. "
    "هیچ عملیاتی به‌عنوان موفق ثبت نشد؛ لطفاً دوباره تلاش کنید."
)


class _UsageAccumulator:
    def __init__(self) -> None:
        self.prompt_tokens: int | None = None
        self.completion_tokens: int | None = None
        self.total_tokens: int | None = None

    def add(self, usage: TokenUsage | None) -> None:
        if usage is None:
            return
        if usage.prompt_tokens is not None:
            self.prompt_tokens = (self.prompt_tokens or 0) + usage.prompt_tokens
        if usage.completion_tokens is not None:
            self.completion_tokens = (
                (self.completion_tokens or 0) + usage.completion_tokens
            )
        if usage.total_tokens is not None:
            self.total_tokens = (self.total_tokens or 0) + usage.total_tokens

    def to_schema(self) -> TokenUsageOut:
        return TokenUsageOut(
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            total_tokens=self.total_tokens,
        )


def _error_text(exc: BaseException) -> str:
    text_value = str(exc).strip()
    return text_value or type(exc).__name__


def _parse_arguments(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    if raw is None or raw.strip() == "":
        return {}, None
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        return None, f"Invalid JSON in tool arguments: {exc}"
    if not isinstance(parsed, dict):
        return None, "Tool arguments must be a JSON object"
    return parsed, None


def _dedupe_retrieved_docs(
    docs: Sequence[dict[str, Any]],
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for doc in docs:
        doc_id = str(doc.get("doc_id", ""))
        if doc_id in seen:
            continue
        seen.add(doc_id)
        unique.append(doc)
    return unique


def _runtime_context(
    user: UserContext,
    pending_actions: Sequence[PendingActionContext],
) -> str:
    lines = [
        "[USER_CONTEXT]",
        f"username={user.username}",
        f"role={user.role}",
        f"branch={user.branch}",
        f"base_date={BASE_DATE_ISO}",
        "[ACTIVE_PENDING_ACTIONS]",
    ]
    if not pending_actions:
        lines.append("- (هیچ اقدام در انتظار تأییدی در این گفتگو وجود ندارد.)")
    else:
        for action in pending_actions:
            payload = json.dumps(action.payload, ensure_ascii=False, sort_keys=True)
            lines.append(f"- action_type: {action.action_type}")
            lines.append(f"  confirmation_token: {action.confirmation_token}")
            lines.append(f"  idempotency_key: {action.idempotency_key}")
            lines.append(f"  expires_at: {action.expires_at.isoformat()}")
            lines.append(f"  payload: {payload}")
    return "\n".join(lines)


def _history_to_llm_messages(rows: Sequence[MessageRow]) -> list[dict[str, Any]]:
    start = 0
    has_user = False
    for index, row in enumerate(rows):
        if row.role == "user":
            start = index
            has_user = True
            break
    if not has_user:
        return []

    llm_messages: list[dict[str, Any]] = []
    for row in rows[start:]:
        metadata = row.metadata or {}
        if row.role == "user":
            llm_messages.append({"role": "user", "content": row.content})
        elif row.role == "assistant":
            raw_calls = metadata.get("tool_calls")
            if metadata.get("kind") == "tool_call" and isinstance(raw_calls, list):
                tool_calls = []
                for item in raw_calls:
                    if not isinstance(item, dict) or not item.get("name"):
                        continue
                    tool_calls.append(
                        {
                            "id": str(item.get("id") or ""),
                            "type": "function",
                            "function": {
                                "name": str(item["name"]),
                                "arguments": str(item.get("arguments") or ""),
                            },
                        }
                    )
                message: dict[str, Any] = {
                    "role": "assistant",
                    "content": row.content if row.content else None,
                }
                if tool_calls:
                    message["tool_calls"] = tool_calls
                llm_messages.append(message)
            else:
                llm_messages.append({"role": "assistant", "content": row.content})
        elif row.role == "tool":
            llm_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(metadata.get("tool_call_id") or ""),
                    "content": row.content,
                }
            )
    return llm_messages


def _conversation_out(row: ConversationRow) -> ConversationOut:
    return ConversationOut(
        id=row.id,
        user_id=row.user_id,
        branch=row.branch,
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _message_out(row: MessageRow) -> MessageOut:
    return MessageOut(
        id=row.id,
        conversation_id=row.conversation_id,
        role=row.role,
        content=row.content,
        metadata=row.metadata,
        created_at=row.created_at,
    )


def _trace_out(row: TraceRow) -> TraceOut:
    return TraceOut(
        id=row.id,
        conversation_id=row.conversation_id,
        user_id=row.user_id,
        branch=row.branch,
        user_message=row.user_message,
        assistant_reply=row.assistant_reply,
        tool_calls=[
            ToolCallTraceOut.model_validate(item) for item in row.tool_calls
        ],
        retrieved_docs=[
            RetrievedDocOut.model_validate(item) for item in row.retrieved_docs
        ],
        applied_instruction_ids=row.applied_instruction_ids,
        model_name=row.model_name,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        total_tokens=row.total_tokens,
        latency_ms=row.latency_ms,
        status=row.status,
        error_detail=row.error_detail,
        created_at=row.created_at,
    )


class AgentOrchestrator:
    def __init__(
        self,
        *,
        session: Session | None = None,
        llm_client: LLMClient,
        embedding_client: EmbeddingClient | None = None,
        rerank_client: RerankClient | None = None,
        settings: Settings | None = None,
        repository: AgentRepository | None = None,
        instructions_provider: Callable[[], Sequence[Any]] | None = None,
        tool_runtime_factory: Callable[[UserContext], Any] | None = None,
    ) -> None:
        self._session = session
        self._llm = llm_client
        self._settings = settings or get_settings()
        if repository is None:
            if session is None:
                raise ValueError("Either session or repository is required")
            repository = AgentRepository(session)
        self._repo = repository
        if instructions_provider is None:
            if session is None:
                raise ValueError("Either session or instructions_provider is required")
            instructions_provider = lambda: get_active_instructions(session)  # noqa: E731
        self._instructions_provider = instructions_provider
        self._retriever: KnowledgeRetriever | None = None
        if embedding_client is not None and session is not None:
            self._retriever = KnowledgeRetriever(
                session, embedding_client, rerank_client
            )
        if tool_runtime_factory is None:
            tool_runtime_factory = lambda user_context: ToolRuntime(  # noqa: E731
                session=session,
                user=user_context,
                retriever=self._retriever,
            )
        self._tool_runtime_factory = tool_runtime_factory

    def _commit(self) -> None:
        if self._session is not None:
            self._session.commit()

    def _resolve_conversation(
        self, user: UserContext, conversation_id: UUID | None, message: str
    ) -> ConversationRow:
        if conversation_id is None:
            conversation = self._repo.create_conversation(
                user_id=user.user_id,
                branch=user.branch,
                title=message[:80],
            )
            self._commit()
            return conversation
        conversation = self._repo.get_conversation(conversation_id)
        if conversation is None:
            raise NotFoundError(f"Conversation {conversation_id} not found")
        if conversation.user_id != user.user_id:
            raise ForbiddenError(
                "Access denied: conversation belongs to another user"
            )
        if conversation.branch != user.branch:
            raise ForbiddenError(
                "Access denied: conversation belongs to another branch"
            )
        return conversation

    def chat(
        self,
        user: UserContext,
        message: str,
        conversation_id: UUID | None = None,
    ) -> ChatResponse:
        started = time.perf_counter()
        conversation = self._resolve_conversation(user, conversation_id, message)

        history_rows = self._repo.list_messages(conversation.id, limit=HISTORY_LIMIT)
        active_instructions = list(self._instructions_provider())
        applied_instruction_ids = [int(item.id) for item in active_instructions]
        pending_actions = self._repo.list_active_pending_actions(
            conversation_id=conversation.id,
            user_id=user.user_id,
            branch=user.branch,
        )
        runtime_context = _runtime_context(user, pending_actions)
        system_prompt = build_system_prompt(
            active_instructions, runtime_context=runtime_context
        )

        self._repo.insert_message(
            conversation_id=conversation.id,
            role="user",
            content=message,
            metadata={},
        )
        self._commit()

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        messages.extend(_history_to_llm_messages(history_rows))
        messages.append({"role": "user", "content": message})

        tool_runtime = self._tool_runtime_factory(user)
        openai_tools = tool_runtime.openai_tools()
        known_tools = set(tool_runtime.known_tool_names())

        tool_calls_trace: list[dict[str, Any]] = []
        retrieved_docs: list[dict[str, Any]] = []
        usage = _UsageAccumulator()
        prepared_in_turn = False
        step = 0
        last_model: str | None = None
        final_reply: str | None = None
        status = "ok"
        error_detail: str | None = None

        try:
            for _iteration in range(self._settings.agent_max_tool_iterations):
                response = self._llm.chat_completion(messages, openai_tools)
                last_model = response.model or last_model
                usage.add(response.usage)

                if not response.tool_calls:
                    content = (response.content or "").strip()
                    if not content:
                        raise LLMInvalidOutputError("LLM returned an empty response")
                    final_reply = content
                    break

                if any(
                    call.name in PREPARE_TOOL_NAMES for call in response.tool_calls
                ):
                    prepared_in_turn = True

                llm_tool_calls: list[dict[str, Any]] = []
                stored_tool_calls: list[dict[str, Any]] = []
                for call in response.tool_calls:
                    llm_tool_calls.append(
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {
                                "name": call.name,
                                "arguments": call.arguments,
                            },
                        }
                    )
                    stored_tool_calls.append(
                        {
                            "id": call.id,
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                    )
                messages.append(
                    {
                        "role": "assistant",
                        "content": response.content or "",
                        "tool_calls": llm_tool_calls,
                    }
                )
                self._repo.insert_message(
                    conversation_id=conversation.id,
                    role="assistant",
                    content=response.content or "",
                    metadata={"kind": "tool_call", "tool_calls": stored_tool_calls},
                )
                self._commit()

                for call in response.tool_calls:
                    step += 1
                    tool_started = time.perf_counter()
                    arguments_for_trace: Any = call.arguments
                    parsed_arguments: dict[str, Any] | None = None
                    call_docs: list[dict[str, Any]] = []

                    if (
                        call.name == "confirm_pending_action"
                        and prepared_in_turn
                    ):
                        observation = error_observation(
                            error_code="same_turn_confirmation_blocked",
                            category="guardrail_violation",
                            message=(
                                "Guardrail violation: prepare_proforma_draft or "
                                "prepare_void_proforma was called in this turn, so "
                                "confirm_pending_action is blocked in the same turn. "
                                "Show the full preview and wait for the user's explicit "
                                "confirmation in a subsequent turn."
                            ),
                        )
                        tool_status = "blocked"
                        tool_error: str | None = observation["message"]
                        duration_ms = int(
                            round((time.perf_counter() - tool_started) * 1000)
                        )
                    else:
                        parsed_arguments, parse_error = _parse_arguments(
                            call.arguments
                        )
                        if parse_error is not None:
                            observation = error_observation(
                                error_code="invalid_json_arguments",
                                category="invalid_arguments",
                                message=parse_error,
                            )
                            tool_status = "error"
                            tool_error = parse_error
                            duration_ms = int(
                                round((time.perf_counter() - tool_started) * 1000)
                            )
                        elif parsed_arguments is not None and (
                            forbidden := sorted(
                                FORBIDDEN_ARGUMENT_KEYS & set(parsed_arguments)
                            )
                        ):
                            arguments_for_trace = parsed_arguments
                            observation = error_observation(
                                error_code="forbidden_argument",
                                category="guardrail_violation",
                                message=(
                                    "Tool arguments must not include identity or "
                                    "branch fields "
                                    f"({', '.join(forbidden)}); the backend injects "
                                    "user context."
                                ),
                            )
                            tool_status = "blocked"
                            tool_error = observation["message"]
                            duration_ms = int(
                                round((time.perf_counter() - tool_started) * 1000)
                            )
                        elif call.name not in known_tools:
                            arguments_for_trace = parsed_arguments
                            observation = error_observation(
                                error_code="unknown_tool",
                                category="invalid_tool",
                                message=(
                                    f"Unknown tool '{call.name}'. Available tools: "
                                    f"{', '.join(sorted(known_tools))}"
                                ),
                            )
                            tool_status = "error"
                            tool_error = observation["message"]
                            duration_ms = int(
                                round((time.perf_counter() - tool_started) * 1000)
                            )
                        else:
                            arguments_for_trace = parsed_arguments
                            outcome = tool_runtime.execute(
                                call.name, parsed_arguments or {}
                            )
                            observation = outcome.result
                            tool_status = outcome.status
                            tool_error = outcome.error
                            duration_ms = outcome.duration_ms
                            call_docs = list(outcome.retrieved_docs)

                    if call_docs:
                        retrieved_docs.extend(call_docs)

                    tool_content = json.dumps(observation, ensure_ascii=False)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": tool_content,
                        }
                    )

                    data_obj = (
                        observation.get("data")
                        if isinstance(observation, dict)
                        else None
                    )
                    token_value = None
                    key_value = None
                    if isinstance(data_obj, dict):
                        raw_token = data_obj.get("confirmation_token")
                        raw_key = data_obj.get("idempotency_key")
                        token_value = str(raw_token) if raw_token else None
                        key_value = str(raw_key) if raw_key else None

                    tool_metadata: dict[str, Any] = {
                        "tool_call_id": call.id,
                        "tool_name": call.name,
                        "step": step,
                        "status": tool_status,
                    }
                    if token_value is not None:
                        tool_metadata["confirmation_token"] = token_value
                    if key_value is not None:
                        tool_metadata["idempotency_key"] = key_value
                    self._repo.insert_message(
                        conversation_id=conversation.id,
                        role="tool",
                        content=tool_content,
                        metadata=tool_metadata,
                    )
                    self._commit()

                    tool_calls_trace.append(
                        {
                            "step": step,
                            "tool_name": call.name,
                            "arguments": arguments_for_trace,
                            "status": tool_status,
                            "duration_ms": duration_ms,
                            "result_preview": preview_result(observation),
                            "error": tool_error,
                        }
                    )

            if final_reply is None:
                raise LLMInvalidOutputError(
                    "Agent did not produce a final answer within the tool "
                    "iteration budget"
                )
        except (LLMTimeoutError, httpx.TimeoutException) as exc:
            status = "timeout"
            error_detail = _error_text(exc)
            final_reply = TIMEOUT_REPLY
        except LLMRateLimitError as exc:
            status = "rate_limited"
            error_detail = _error_text(exc)
            final_reply = RATE_LIMIT_REPLY
        except httpx.HTTPStatusError as exc:
            error_detail = _error_text(exc)
            if exc.response is not None and exc.response.status_code == 429:
                status = "rate_limited"
                final_reply = RATE_LIMIT_REPLY
            else:
                status = "error"
                final_reply = ERROR_REPLY
        except LLMInvalidOutputError as exc:
            status = "invalid_output"
            error_detail = _error_text(exc)
            final_reply = INVALID_OUTPUT_REPLY
        except LLMError as exc:
            status = "error"
            error_detail = _error_text(exc)
            final_reply = ERROR_REPLY
        except Exception as exc:  # noqa: BLE001 - always persist an honest trace
            status = "error"
            error_detail = f"{type(exc).__name__}: {exc}"
            final_reply = ERROR_REPLY

        latency_ms = max(int(round((time.perf_counter() - started) * 1000)), 0)
        retrieved_docs = _dedupe_retrieved_docs(retrieved_docs)
        model_name = last_model or self._settings.llm_model
        trace = self._repo.insert_trace(
            conversation_id=conversation.id,
            user_id=user.user_id,
            branch=user.branch,
            user_message=message,
            assistant_reply=final_reply,
            tool_calls=tool_calls_trace,
            retrieved_docs=retrieved_docs,
            applied_instruction_ids=applied_instruction_ids,
            model_name=model_name,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            latency_ms=latency_ms,
            status=status,
            error_detail=error_detail,
        )
        self._repo.insert_message(
            conversation_id=conversation.id,
            role="assistant",
            content=final_reply,
            metadata={
                "kind": "final",
                "trace_id": int(trace.id),
                "status": status,
            },
        )
        self._repo.touch_conversation(conversation.id)
        self._commit()

        return ChatResponse(
            conversation_id=conversation.id,
            reply=final_reply,
            trace_id=int(trace.id),
            status=status,
            latency_ms=latency_ms,
            token_usage=usage.to_schema(),
            tool_calls=[
                ToolCallTraceOut.model_validate(item) for item in tool_calls_trace
            ],
            retrieved_docs=[
                RetrievedDocOut.model_validate(item) for item in retrieved_docs
            ],
            applied_instruction_ids=applied_instruction_ids,
        )


class AgentHistoryService:
    def __init__(self, session: Session) -> None:
        self._repo = AgentRepository(session)

    def list_conversations(self, user: UserContext) -> ConversationListResponse:
        rows = self._repo.list_conversations(user.user_id)
        items = [_conversation_out(row) for row in rows]
        return ConversationListResponse(items=items, count=len(items))

    def get_conversation(
        self, user: UserContext, conversation_id: UUID
    ) -> ConversationDetailResponse:
        conversation = self._repo.get_conversation(conversation_id)
        if conversation is None:
            raise NotFoundError(f"Conversation {conversation_id} not found")
        if conversation.user_id != user.user_id:
            raise ForbiddenError("Access denied: conversation belongs to another user")
        messages = self._repo.list_messages(conversation_id)
        traces = self._repo.list_traces_for_conversation(
            conversation_id, user.user_id
        )
        return ConversationDetailResponse(
            conversation=_conversation_out(conversation),
            messages=[_message_out(row) for row in messages],
            traces=[_trace_out(row) for row in traces],
        )

    def list_traces(
        self,
        user: UserContext,
        *,
        conversation_id: UUID | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> TraceListResponse:
        if conversation_id is not None:
            conversation = self._repo.get_conversation(conversation_id)
            if conversation is None:
                raise NotFoundError(f"Conversation {conversation_id} not found")
            if conversation.user_id != user.user_id:
                raise ForbiddenError(
                    "Access denied: conversation belongs to another user"
                )
        rows, total = self._repo.list_traces(
            user_id=user.user_id,
            conversation_id=conversation_id,
            status=status,
            limit=limit,
            offset=offset,
        )
        items = [_trace_out(row) for row in rows]
        return TraceListResponse(
            items=items,
            count=len(items),
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_trace(self, user: UserContext, trace_id: int) -> TraceOut:
        trace = self._repo.get_trace(trace_id)
        if trace is None:
            raise NotFoundError(f"Trace {trace_id} not found")
        if trace.user_id != user.user_id:
            raise ForbiddenError("Access denied: trace belongs to another user")
        return _trace_out(trace)
