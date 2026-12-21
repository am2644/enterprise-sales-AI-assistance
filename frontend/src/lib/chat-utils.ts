import type {
  ChatResponse,
  Conversation,
  ConversationDetailResponse,
  Message,
  Trace,
} from "./types";

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  traceId: number | null;
  createdAt: string | null;
}

export function conversationTitle(conversation: Conversation | null | undefined): string {
  const title = conversation?.title?.trim();
  return title || "گفتگوی بدون عنوان";
}

export function extractTraceId(
  metadata: Record<string, unknown> | null | undefined,
): number | null {
  if (!metadata) return null;
  const raw = metadata.trace_id;
  if (typeof raw === "number" && Number.isFinite(raw)) return raw;
  if (typeof raw === "string" && raw.trim() !== "") {
    const parsed = Number(raw);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

export function isVisibleMessage(message: Message): boolean {
  if (!message.content || !message.content.trim()) return false;
  if (message.role === "user") return true;
  if (message.role === "assistant") {
    return message.metadata?.kind !== "tool_call";
  }
  return false;
}

export function mapConversationDetail(detail: ConversationDetailResponse): {
  messages: ChatMessageItem[];
  tracesById: Record<number, Trace>;
} {
  const tracesById: Record<number, Trace> = {};
  const sortedTraces = [...detail.traces].sort((a, b) => a.id - b.id);
  for (const trace of sortedTraces) {
    tracesById[trace.id] = trace;
  }

  const usedTraceIds = new Set<number>();
  const messages: ChatMessageItem[] = [];
  let fallbackCursor = 0;

  for (const message of detail.messages) {
    if (!isVisibleMessage(message)) continue;
    if (message.role === "user") {
      messages.push({
        id: `msg-${message.id}`,
        role: "user",
        content: message.content,
        traceId: null,
        createdAt: message.created_at,
      });
      continue;
    }
    let traceId = extractTraceId(message.metadata);
    if (traceId !== null && !tracesById[traceId]) {
      traceId = null;
    }
    if (traceId === null) {
      while (fallbackCursor < sortedTraces.length && usedTraceIds.has(sortedTraces[fallbackCursor].id)) {
        fallbackCursor += 1;
      }
      if (fallbackCursor < sortedTraces.length) {
        traceId = sortedTraces[fallbackCursor].id;
        fallbackCursor += 1;
      }
    }
    if (traceId !== null) usedTraceIds.add(traceId);
    messages.push({
      id: `msg-${message.id}`,
      role: "assistant",
      content: message.content,
      traceId,
      createdAt: message.created_at,
    });
  }

  return { messages, tracesById };
}

export function traceFromChatResponse(
  response: ChatResponse,
  userMessage: string,
): Trace {
  return {
    id: response.trace_id,
    conversation_id: response.conversation_id,
    user_id: 0,
    branch: "",
    user_message: userMessage,
    assistant_reply: response.reply,
    tool_calls: response.tool_calls,
    retrieved_docs: response.retrieved_docs,
    applied_instruction_ids: response.applied_instruction_ids,
    model_name: "—",
    prompt_tokens: response.token_usage.prompt_tokens,
    completion_tokens: response.token_usage.completion_tokens,
    total_tokens: response.token_usage.total_tokens,
    latency_ms: response.latency_ms,
    status: response.status,
    error_detail: null,
    created_at: new Date().toISOString(),
  };
}

export const QUICK_PROMPTS: { label: string; prompt: string }[] = [
  {
    label: "فروش خالص دسامبر",
    prompt: "فروش خالص کل شرکت در بازه ۱ تا ۳۱ دسامبر ۲۰۲۶ چقدر بود؟",
  },
  {
    label: "مقایسه سقف تخفیف ۲۰۲۵ و امروز",
    prompt:
      "سقف تخفیف مشتری طلایی در سال ۲۰۲۵ چقدر بود و امروز چقدر است؟ تفاوت را با استناد به سند توضیح بده.",
  },
  {
    label: "مثال آریا گستر",
    prompt:
      "برای آریا گستر، اشتراک مالی ۵ کاربر برای ۲ ماه با ۱۰ درصد تخفیف می‌خوام",
  },
  {
    label: "مشتریان معوق",
    prompt: "مشتریان دارای بدهی معوق در تاریخ ۳۱ دسامبر ۲۰۲۶ کدام‌اند و مانده معوق هر کدام چقدر است؟",
  },
];
