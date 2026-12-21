from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from app.agent.orchestrator import AgentOrchestrator
from app.agent.repository import (
    ConversationRow,
    MessageRow,
    TraceRow,
)
from app.agent.tools import ToolExecution, ToolRuntime
from app.core.config import Settings


class FakeAgentRepository:
    """In-memory repository matching the methods used by AgentOrchestrator."""

    def __init__(self) -> None:
        self.conversations: dict[UUID, ConversationRow] = {}
        self.messages: list[MessageRow] = []
        self.traces: list[TraceRow] = []
        self._message_id = 0
        self._trace_id = 0

    def create_conversation(self, *, user_id: int, branch: str, title: str | None):
        now = datetime.now(UTC)
        row = ConversationRow(
            id=uuid4(),
            user_id=user_id,
            branch=branch,
            title=title,
            created_at=now,
            updated_at=now,
        )
        self.conversations[row.id] = row
        return row

    def get_conversation(self, conversation_id):
        return self.conversations.get(UUID(str(conversation_id)))

    def list_conversations(self, user_id: int):
        rows = [
            row for row in self.conversations.values() if row.user_id == user_id
        ]
        return sorted(rows, key=lambda row: row.updated_at, reverse=True)

    def touch_conversation(self, conversation_id) -> None:
        conversation_id = UUID(str(conversation_id))
        row = self.conversations.get(conversation_id)
        if row is not None:
            self.conversations[conversation_id] = ConversationRow(
                id=row.id,
                user_id=row.user_id,
                branch=row.branch,
                title=row.title,
                created_at=row.created_at,
                updated_at=datetime.now(UTC),
            )

    def insert_message(
        self,
        *,
        conversation_id,
        role: str,
        content: str,
        metadata: dict | None = None,
    ):
        self._message_id += 1
        row = MessageRow(
            id=self._message_id,
            conversation_id=UUID(str(conversation_id)),
            role=role,
            content=content,
            metadata=dict(metadata or {}),
            created_at=datetime.now(UTC),
        )
        self.messages.append(row)
        return row

    def list_messages(self, conversation_id, *, limit: int | None = None):
        conversation_id = UUID(str(conversation_id))
        rows = [
            row for row in self.messages if row.conversation_id == conversation_id
        ]
        if limit is not None:
            rows = rows[-limit:]
        return rows

    def insert_trace(self, **kwargs):
        self._trace_id += 1
        row = TraceRow(id=self._trace_id, **kwargs, created_at=datetime.now(UTC))
        self.traces.append(row)
        return row

    def list_active_pending_actions(
        self, *, conversation_id, user_id: int, branch: str
    ):
        return []


class StubToolRuntime:
    """Deterministic tool runtime placeholder for orchestrator unit tests."""

    def __init__(self, handlers: dict | None = None) -> None:
        self.handlers = dict(handlers or {})
        self.calls: list[dict] = []
        self.retrieved_docs: list[dict] = []

    def openai_tools(self):
        return ToolRuntime.openai_tools()

    def known_tool_names(self):
        return ToolRuntime.known_tool_names() | set(self.handlers)

    def execute(self, name: str, arguments: dict):
        self.calls.append({"name": name, "arguments": dict(arguments)})
        handler = self.handlers.get(name)
        if handler is None:
            return ToolExecution(
                tool_name=name,
                arguments=arguments,
                result={"ok": True, "data": {"stub": True}},
                status="ok",
                error=None,
                duration_ms=1,
            )
        result = handler(arguments)
        ok = not (isinstance(result, dict) and result.get("ok") is False)
        return ToolExecution(
            tool_name=name,
            arguments=arguments,
            result=result,
            status="ok" if ok else "error",
            error=None if ok else str(result.get("message", "tool error")),
            duration_ms=1,
        )


@pytest.fixture
def fake_repo() -> FakeAgentRepository:
    return FakeAgentRepository()


@pytest.fixture
def stub_runtime_cls():
    return StubToolRuntime


@pytest.fixture
def default_settings() -> Settings:
    return Settings(
        _env_file=None,
        llm_model="test-model",
        agent_max_tool_iterations=4,
    )


@pytest.fixture
def make_orchestrator(default_settings, fake_repo):
    def _make(
        llm,
        *,
        repository=None,
        tool_runtime=None,
        instructions=(),
        settings: Settings | None = None,
        max_iterations: int | None = None,
    ):
        repo = repository if repository is not None else fake_repo
        cfg = settings or default_settings
        if max_iterations is not None:
            cfg = Settings(
                _env_file=None,
                llm_model=cfg.llm_model,
                agent_max_tool_iterations=max_iterations,
            )
        runtime = tool_runtime if tool_runtime is not None else StubToolRuntime()
        orchestrator = AgentOrchestrator(
            llm_client=llm,
            settings=cfg,
            repository=repo,
            instructions_provider=lambda: list(instructions),
            tool_runtime_factory=lambda _user: runtime,
        )
        return orchestrator, repo, runtime

    return _make
