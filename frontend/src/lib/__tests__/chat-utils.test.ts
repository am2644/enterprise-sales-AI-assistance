import { describe, expect, it } from "vitest";

import {
  conversationTitle,
  extractTraceId,
  isVisibleMessage,
  mapConversationDetail,
  QUICK_PROMPTS,
  traceFromChatResponse,
} from "@/lib/chat-utils";
import type {
  ChatResponse,
  ConversationDetailResponse,
  Message,
  Trace,
} from "@/lib/types";

function makeMessage(overrides: Partial<Message> = {}): Message {
  return {
    id: 1,
    conversation_id: "conv-1",
    role: "user",
    content: "سلام",
    metadata: {},
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  };
}

function makeTrace(overrides: Partial<Trace> = {}): Trace {
  return {
    id: 5,
    conversation_id: "conv-1",
    user_id: 1,
    branch: "تهران",
    user_message: "سلام",
    assistant_reply: "پاسخ",
    tool_calls: [],
    retrieved_docs: [],
    applied_instruction_ids: [],
    model_name: "deepseek-v4-flash",
    prompt_tokens: 1,
    completion_tokens: 2,
    total_tokens: 3,
    latency_ms: 120,
    status: "ok",
    error_detail: null,
    created_at: "2026-12-21T10:00:01Z",
    ...overrides,
  };
}

describe("conversationTitle", () => {
  it("falls back to a Persian placeholder for missing or blank titles", () => {
    expect(
      conversationTitle({
        id: "c1",
        user_id: 1,
        branch: "تهران",
        title: "فروش دسامبر",
        created_at: "",
        updated_at: "",
      }),
    ).toBe("فروش دسامبر");
    expect(
      conversationTitle({
        id: "c1",
        user_id: 1,
        branch: "تهران",
        title: "   ",
        created_at: "",
        updated_at: "",
      }),
    ).toBe("گفتگوی بدون عنوان");
    expect(conversationTitle(null)).toBe("گفتگوی بدون عنوان");
  });
});

describe("extractTraceId", () => {
  it("accepts numeric and numeric-string trace ids", () => {
    expect(extractTraceId({ trace_id: 5 })).toBe(5);
    expect(extractTraceId({ trace_id: "7" })).toBe(7);
    expect(extractTraceId({ trace_id: "abc" })).toBeNull();
    expect(extractTraceId({})).toBeNull();
    expect(extractTraceId(null)).toBeNull();
  });
});

describe("isVisibleMessage", () => {
  it("hides tool messages, tool-call assistant rows and blank content", () => {
    expect(isVisibleMessage(makeMessage({ role: "user", content: "سوال" }))).toBe(true);
    expect(
      isVisibleMessage(
        makeMessage({ role: "assistant", content: "", metadata: { kind: "tool_call" } }),
      ),
    ).toBe(false);
    expect(
      isVisibleMessage(
        makeMessage({
          role: "assistant",
          content: "پاسخ نهایی",
          metadata: { kind: "final" },
        }),
      ),
    ).toBe(true);
    expect(
      isVisibleMessage(makeMessage({ role: "tool", content: '{"ok": true}' })),
    ).toBe(false);
    expect(isVisibleMessage(makeMessage({ role: "user", content: "   " }))).toBe(false);
  });
});

describe("mapConversationDetail", () => {
  it("keeps only user and final assistant messages and links traces by trace_id", () => {
    const detail: ConversationDetailResponse = {
      conversation: {
        id: "conv-1",
        user_id: 1,
        branch: "تهران",
        title: "گفتگو",
        created_at: "2026-12-21T10:00:00Z",
        updated_at: "2026-12-21T10:00:02Z",
      },
      messages: [
        makeMessage({ id: 1, role: "user", content: "سوال اول" }),
        makeMessage({
          id: 2,
          role: "assistant",
          content: "",
          metadata: { kind: "tool_call", tool_calls: [{ id: "t1", name: "search_knowledge" }] },
        }),
        makeMessage({
          id: 3,
          role: "tool",
          content: '{"result": "ok"}',
          metadata: { tool_call_id: "t1" },
        }),
        makeMessage({
          id: 4,
          role: "assistant",
          content: "پاسخ اول",
          metadata: { kind: "final", trace_id: 10 },
        }),
        makeMessage({ id: 5, role: "user", content: "سوال دوم" }),
      ],
      traces: [makeTrace({ id: 10 })],
    };

    const { messages, tracesById } = mapConversationDetail(detail);

    expect(messages.map((message) => message.role)).toEqual([
      "user",
      "assistant",
      "user",
    ]);
    expect(messages[1].content).toBe("پاسخ اول");
    expect(messages[1].traceId).toBe(10);
    expect(messages[2].traceId).toBeNull();
    expect(Object.keys(tracesById)).toEqual(["10"]);
  });

  it("falls back to sequential trace assignment when metadata has no trace_id", () => {
    const detail: ConversationDetailResponse = {
      conversation: {
        id: "conv-1",
        user_id: 1,
        branch: "تهران",
        title: null,
        created_at: "",
        updated_at: "",
      },
      messages: [
        makeMessage({ id: 1, role: "user", content: "اول" }),
        makeMessage({
          id: 2,
          role: "assistant",
          content: "جواب اول",
          metadata: { kind: "final" },
        }),
        makeMessage({ id: 3, role: "user", content: "دوم" }),
        makeMessage({
          id: 4,
          role: "assistant",
          content: "جواب دوم",
          metadata: {},
        }),
      ],
      traces: [makeTrace({ id: 9 }), makeTrace({ id: 8 })],
    };

    const { messages } = mapConversationDetail(detail);
    const assistantMessages = messages.filter((message) => message.role === "assistant");
    // traces are sorted by id ascending so 8 comes before 9
    expect(assistantMessages[0].traceId).toBe(8);
    expect(assistantMessages[1].traceId).toBe(9);
  });
});

describe("traceFromChatResponse", () => {
  it("builds a fallback trace from a chat response", () => {
    const response: ChatResponse = {
      conversation_id: "conv-9",
      reply: "پاسخ آزمایشی",
      trace_id: 42,
      status: "rate_limited",
      latency_ms: 1500,
      token_usage: { prompt_tokens: 11, completion_tokens: 22, total_tokens: 33 },
      tool_calls: [],
      retrieved_docs: [],
      applied_instruction_ids: [2],
    };

    const trace = traceFromChatResponse(response, "پیام کاربر");

    expect(trace.id).toBe(42);
    expect(trace.conversation_id).toBe("conv-9");
    expect(trace.user_message).toBe("پیام کاربر");
    expect(trace.assistant_reply).toBe("پاسخ آزمایشی");
    expect(trace.model_name).toBe("—");
    expect(trace.prompt_tokens).toBe(11);
    expect(trace.completion_tokens).toBe(22);
    expect(trace.total_tokens).toBe(33);
    expect(trace.latency_ms).toBe(1500);
    expect(trace.status).toBe("rate_limited");
    expect(trace.applied_instruction_ids).toEqual([2]);
  });
});

describe("QUICK_PROMPTS", () => {
  it("covers sales, discount policy, proforma example and overdue customers", () => {
    expect(QUICK_PROMPTS.map((item) => item.label)).toEqual([
      "فروش خالص دسامبر",
      "مقایسه سقف تخفیف ۲۰۲۵ و امروز",
      "مثال آریا گستر",
      "مشتریان معوق",
    ]);
    expect(QUICK_PROMPTS.every((item) => item.prompt.trim().length > 0)).toBe(true);
  });
});
