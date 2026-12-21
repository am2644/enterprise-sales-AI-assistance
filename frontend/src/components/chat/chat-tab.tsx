"use client";

import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { TraceInspectorDrawer } from "@/components/chat/trace-inspector-drawer";
import {
  ChatIcon,
  EyeIcon,
  PlusIcon,
  RefreshIcon,
  SendIcon,
  SparklesIcon,
} from "@/components/icons";
import { MarkdownContent } from "@/components/markdown-content";
import { Badge, TraceStatusBadge } from "@/components/ui/badge";
import { ErrorBanner } from "@/components/ui/banner";
import { Spinner } from "@/components/ui/spinner";
import { api, ApiError } from "@/lib/api";
import {
  conversationTitle,
  mapConversationDetail,
  QUICK_PROMPTS,
  traceFromChatResponse,
  type ChatMessageItem,
} from "@/lib/chat-utils";
import {
  formatDateTime,
  formatInteger,
  formatLatency,
  formatTokens,
  snippet,
} from "@/lib/format";
import type { Conversation, Trace } from "@/lib/types";

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "خطای نامشخص رخ داد.";
}

const NON_OK_ALERTS: Record<string, string> = {
  timeout:
    "مهلت پاسخ سرویس هوش مصنوعی تمام شد و درخواست ناتمام ماند. هیچ عملیاتی انجام نشد؛ لطفاً دوباره تلاش کنید.",
  rate_limited:
    "سرویس هوش مصنوعی در حال حاضر محدودیت نرخ درخواست دارد. لطفاً چند لحظه بعد دوباره تلاش کنید. هیچ عملیاتی انجام نشد.",
  invalid_output:
    "پاسخ مدل معتبر نبود و امکان تکمیل درخواست وجود نداشت. لطفاً درخواست را دوباره یا شفاف‌تر مطرح کنید.",
  error:
    "خطایی در پردازش درخواست رخ داد و پاسخ کاملی تولید نشد. هیچ عملیاتی به‌عنوان موفق ثبت نشد؛ لطفاً دوباره تلاش کنید.",
};

export function ChatTab({
  instructionTitles,
}: {
  instructionTitles: Record<number, string>;
}) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [conversationsError, setConversationsError] = useState<string | null>(null);
  const [conversationsVersion, setConversationsVersion] = useState(0);
  const [refreshingConversations, setRefreshingConversations] = useState(false);

  const [activeId, setActiveId] = useState<string | null>(null);
  const [loadedConversationId, setLoadedConversationId] = useState<string | null>(null);
  const [conversationReloadKey, setConversationReloadKey] = useState(0);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [tracesById, setTracesById] = useState<Record<number, Trace>>({});
  const [conversationError, setConversationError] = useState<string | null>(null);

  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);

  const [selectedTraceId, setSelectedTraceId] = useState<number | null>(null);
  const [dismissedAlertTraceId, setDismissedAlertTraceId] = useState<number | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const localMessageCounter = useRef(0);

  const conversationLoading =
    activeId !== null &&
    loadedConversationId !== activeId &&
    conversationError === null;

  useEffect(() => {
    let cancelled = false;
    api
      .listConversations()
      .then((response) => {
        if (cancelled) return;
        setConversations(response.items);
        setConversationsError(null);
        setConversationsLoading(false);
        setRefreshingConversations(false);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setConversationsError(errorMessage(error));
        setConversationsLoading(false);
        setRefreshingConversations(false);
      });
    return () => {
      cancelled = true;
    };
  }, [conversationsVersion]);

  useEffect(() => {
    if (!activeId || activeId === loadedConversationId) return;
    let cancelled = false;
    api
      .getConversation(activeId)
      .then((detail) => {
        if (cancelled) return;
        const mapped = mapConversationDetail(detail);
        setMessages(mapped.messages);
        setTracesById(mapped.tracesById);
        setLoadedConversationId(activeId);
        setConversationError(null);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setConversationError(errorMessage(error));
      });
    return () => {
      cancelled = true;
    };
  }, [activeId, loadedConversationId, conversationReloadKey]);

  useEffect(() => {
    const node = scrollRef.current;
    if (!node) return;
    node.scrollTo({ top: node.scrollHeight, behavior: "smooth" });
  }, [messages, sending, conversationLoading]);

  const lastAssistantTrace = useMemo(() => {
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      const message = messages[index];
      if (message.role === "assistant" && message.traceId !== null) {
        return tracesById[message.traceId] ?? null;
      }
    }
    return null;
  }, [messages, tracesById]);

  const selectedTrace =
    selectedTraceId !== null ? tracesById[selectedTraceId] ?? null : null;

  const statusAlert =
    lastAssistantTrace &&
    lastAssistantTrace.status !== "ok" &&
    dismissedAlertTraceId !== lastAssistantTrace.id
      ? NON_OK_ALERTS[lastAssistantTrace.status] ??
        "پاسخ دستیار کامل نبود؛ جزئیات را در Trace بررسی کنید."
      : null;

  function refreshConversations() {
    setRefreshingConversations(true);
    setConversationsVersion((version) => version + 1);
  }

  function handleSelectConversation(conversationId: string) {
    if (sending) return;
    setSendError(null);
    setConversationError(null);
    setSelectedTraceId(null);
    setDismissedAlertTraceId(null);
    if (conversationId === activeId) {
      setConversationReloadKey((key) => key + 1);
      return;
    }
    setActiveId(conversationId);
  }

  function startNewConversation() {
    if (sending) return;
    setActiveId(null);
    setLoadedConversationId(null);
    setMessages([]);
    setTracesById({});
    setConversationError(null);
    setSendError(null);
    setSelectedTraceId(null);
    setDismissedAlertTraceId(null);
    inputRef.current?.focus();
  }

  function retryConversationLoad() {
    setConversationError(null);
    setConversationReloadKey((key) => key + 1);
  }

  async function handleSend(rawText?: string) {
    const text = (rawText ?? input).trim();
    if (!text || sending) return;

    setSendError(null);
    setSending(true);
    localMessageCounter.current += 1;
    const optimisticId = `local-user-${localMessageCounter.current}`;
    const optimisticMessage: ChatMessageItem = {
      id: optimisticId,
      role: "user",
      content: text,
      traceId: null,
      createdAt: null,
    };
    setMessages((previous) => [...previous, optimisticMessage]);
    setInput("");

    const targetConversationId = activeId;

    try {
      const response = await api.chat(text, targetConversationId);
      let trace: Trace;
      try {
        trace = await api.getTrace(response.trace_id);
      } catch {
        trace = traceFromChatResponse(response, text);
      }
      setTracesById((previous) => ({ ...previous, [trace.id]: trace }));
      setMessages((previous) => [
        ...previous,
        {
          id: `assistant-trace-${trace.id}`,
          role: "assistant",
          content: response.reply,
          traceId: response.trace_id,
          createdAt: trace.created_at,
        },
      ]);
      if (targetConversationId === null) {
        setActiveId(response.conversation_id);
        setLoadedConversationId(response.conversation_id);
      }
      setConversationsVersion((version) => version + 1);
    } catch (error) {
      setMessages((previous) =>
        previous.filter((message) => message.id !== optimisticId),
      );
      setInput(text);
      setSendError(errorMessage(error));
    } finally {
      setSending(false);
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void handleSend();
  }

  function handleInputKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void handleSend();
    }
  }

  function handleQuickPrompt(prompt: string) {
    if (sending) return;
    if (activeId && loadedConversationId !== activeId) return;
    void handleSend(prompt);
  }

  return (
    <div className="grid gap-4 lg:h-[calc(100vh-10.5rem)] lg:min-h-[560px] lg:grid-cols-[19rem_minmax(0,1fr)]">
      <aside className="flex max-h-72 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:max-h-none lg:h-full">
        <div className="border-b border-slate-200 px-3.5 py-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 whitespace-nowrap text-sm font-bold text-slate-900">
              <ChatIcon className="h-4 w-4 text-slate-500" />
              گفتگوهای من
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                {formatInteger(conversations.length)}
              </span>
            </h2>
            <button
              type="button"
              onClick={refreshConversations}
              disabled={refreshingConversations}
              aria-label="بازخوانی فهرست گفتگوها"
              className="shrink-0 rounded-lg p-1.5 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 disabled:opacity-50"
            >
              {refreshingConversations ? (
                <Spinner className="h-4 w-4" />
              ) : (
                <RefreshIcon className="h-4 w-4" />
              )}
            </button>
          </div>
          <button
            type="button"
            onClick={startNewConversation}
            disabled={sending}
            className="mt-2.5 inline-flex w-full items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-indigo-600 px-2.5 py-2 text-xs font-bold text-white transition-colors hover:bg-indigo-700 disabled:opacity-50"
          >
            <PlusIcon className="h-3.5 w-3.5" />
            گفت‌وگوی جدید
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-2">
          {conversationsLoading ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-slate-500">
              <Spinner className="h-4 w-4 text-indigo-600" />
              در حال بارگذاری گفتگوها…
            </div>
          ) : conversationsError ? (
            <div className="p-1.5">
              <ErrorBanner message={conversationsError} onRetry={refreshConversations} />
            </div>
          ) : conversations.length === 0 ? (
            <p className="px-2 py-8 text-center text-xs leading-6 text-slate-500">
              هنوز گفتگویی ثبت نشده است.
              <br />
              گفت‌وگوی جدید را شروع کنید.
            </p>
          ) : (
            <ul className="flex flex-col gap-1">
              {conversations.map((conversation) => {
                const isActive = conversation.id === activeId;
                return (
                  <li key={conversation.id}>
                    <button
                      type="button"
                      onClick={() => handleSelectConversation(conversation.id)}
                      disabled={sending}
                      className={`w-full rounded-xl px-3 py-2.5 text-start transition-colors disabled:cursor-not-allowed ${
                        isActive
                          ? "bg-indigo-50 ring-1 ring-inset ring-indigo-200"
                          : "hover:bg-slate-50"
                      }`}
                    >
                      <p
                        className={`truncate text-xs font-bold ${
                          isActive ? "text-indigo-800" : "text-slate-800"
                        }`}
                      >
                        {snippet(conversationTitle(conversation), 42)}
                      </p>
                      <p className="mt-1 text-[10px] text-slate-500">
                        {formatDateTime(conversation.updated_at)}
                      </p>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="border-t border-slate-200 px-3.5 py-2 text-[10px] leading-5 text-slate-400">
          هر کاربر فقط گفتگوهای خود را می‌بیند.
        </div>
      </aside>

      <section className="flex min-h-[560px] flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:h-full">
        <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
          <div className="min-w-0">
            <h2 className="text-sm font-bold text-slate-900">
              گفت‌وگو با دستیار هوشمند
            </h2>
            <p className="truncate text-[11px] text-slate-500">
              {activeId
                ? snippet(
                    conversationTitle(
                      conversations.find((item) => item.id === activeId) ?? null,
                    ),
                    70,
                  )
                : "گفت‌وگوی جدید — گزارش، بررسی مقررات، پیش‌فاکتور و ابطال"}
            </p>
          </div>
          <span className="hidden items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[10px] font-semibold text-emerald-700 ring-1 ring-inset ring-emerald-200 sm:inline-flex">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
            دستیار با ابزار و ردیابی کامل
          </span>
        </div>

        <div ref={scrollRef} className="flex-1 overflow-y-auto bg-slate-50/70 px-3 py-4 sm:px-5">
          {conversationLoading ? (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-slate-500">
              <Spinner className="h-6 w-6 text-indigo-600" />
              در حال بارگذاری گفتگو…
            </div>
          ) : conversationError ? (
            <div className="mx-auto max-w-lg py-6">
              <ErrorBanner
                message={conversationError}
                onRetry={retryConversationLoad}
              />
            </div>
          ) : messages.length === 0 ? (
            <div className="mx-auto flex h-full max-w-2xl flex-col items-center justify-center gap-4 py-6 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-lg shadow-indigo-600/25">
                <SparklesIcon className="h-6 w-6" />
              </span>
              <div>
                <h3 className="text-lg font-black text-slate-900">
                  چطور می‌توانم به شما کمک کنم؟
                </h3>
                <p className="mx-auto mt-1.5 max-w-md text-xs leading-6 text-slate-500">
                  گزارش فروش و معوقات را بپرسید، مقررات و سقف تخفیف را با استناد به اسناد بررسی
                  کنید یا پیش‌فاکتور بسازید و با تأیید صریح ثبت/ابطال کنید.
                </p>
              </div>
              <div className="grid w-full gap-2 sm:grid-cols-2">
                {QUICK_PROMPTS.map((item) => (
                  <button
                    key={item.label}
                    type="button"
                    disabled={sending}
                    onClick={() => handleQuickPrompt(item.prompt)}
                    className="group rounded-xl border border-slate-200 bg-white p-3 text-start transition-all hover:border-indigo-300 hover:bg-indigo-50/50 disabled:opacity-50"
                  >
                    <span className="block text-xs font-bold text-indigo-700">
                      {item.label}
                    </span>
                    <span className="mt-1 block text-[11px] leading-5 text-slate-600">
                      {item.prompt}
                    </span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              {messages.map((message) => {
                if (message.role === "user") {
                  return (
                    <div key={message.id} className="flex justify-end">
                      <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-tl-md bg-slate-900 px-4 py-2.5 text-sm leading-7 text-white shadow-sm">
                        {message.content}
                      </div>
                    </div>
                  );
                }
                const trace =
                  message.traceId !== null
                    ? tracesById[message.traceId] ?? null
                    : null;
                return (
                  <div key={message.id} className="flex items-start gap-2.5">
                    <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white">
                      <SparklesIcon className="h-4 w-4" />
                    </span>
                    <div className="min-w-0 max-w-full flex-1 lg:max-w-[92%]">
                      <div className="inline-block max-w-full rounded-2xl rounded-tr-md border border-slate-200 bg-white px-4 py-3 shadow-sm">
                        <MarkdownContent content={message.content} />
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        {trace ? (
                          <>
                            <TraceStatusBadge status={trace.status} />
                            <Badge tone="slate" title="زمان پاسخ">
                              {formatLatency(trace.latency_ms)}
                            </Badge>
                            <Badge tone="slate" title="مجموع توکن‌ها">
                              {formatTokens(trace.total_tokens)} توکن
                            </Badge>
                            <Badge tone="slate" title="ابزارهای فراخوانی‌شده">
                              {formatInteger(trace.tool_calls.length)} ابزار
                            </Badge>
                            <Badge tone="slate" title="اسناد بازیابی‌شده">
                              {formatInteger(trace.retrieved_docs.length)} سند
                            </Badge>
                            <button
                              type="button"
                              onClick={() => setSelectedTraceId(trace.id)}
                              className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-[11px] font-bold text-indigo-700 transition-colors hover:bg-indigo-100"
                            >
                              <EyeIcon className="h-3.5 w-3.5" />
                              مشاهده Trace
                            </button>
                          </>
                        ) : (
                          <Badge tone="slate">بدون Trace</Badge>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
              {sending && (
                <div className="flex items-start gap-2.5">
                  <span className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-white">
                    <SparklesIcon className="h-4 w-4" />
                  </span>
                  <div className="inline-flex items-center gap-2 rounded-2xl rounded-tr-md border border-slate-200 bg-white px-4 py-3 text-xs font-medium text-slate-600 shadow-sm">
                    <Spinner className="h-4 w-4 text-indigo-600" />
                    دستیار در حال بررسی درخواست است…
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="border-t border-slate-200 bg-white p-3 sm:p-4">
          {sendError && (
            <div className="mb-2">
              <ErrorBanner
                message={sendError}
                onRetry={() => void handleSend()}
                onDismiss={() => setSendError(null)}
              />
            </div>
          )}
          {!sendError && statusAlert && lastAssistantTrace && (
            <div className="mb-2">
              <ErrorBanner
                message={statusAlert}
                onDismiss={() => setDismissedAlertTraceId(lastAssistantTrace.id)}
              />
            </div>
          )}
          {messages.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((item) => (
                <button
                  key={item.label}
                  type="button"
                  disabled={sending || conversationLoading}
                  onClick={() => handleQuickPrompt(item.prompt)}
                  className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 transition-colors hover:border-indigo-300 hover:bg-indigo-50 hover:text-indigo-700 disabled:opacity-50"
                >
                  {item.label}
                </button>
              ))}
            </div>
          )}
          <form onSubmit={handleSubmit} className="flex items-end gap-2">
            <textarea
              ref={inputRef}
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={handleInputKeyDown}
              rows={2}
              disabled={sending}
              placeholder="پیام خود را به فارسی بنویسید… (Enter برای ارسال، Shift+Enter برای خط جدید)"
              aria-label="متن پیام"
              className="min-h-[3.25rem] flex-1 resize-none rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm leading-6 text-slate-900 outline-none transition-colors placeholder:text-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 disabled:bg-slate-50"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="inline-flex h-[3.25rem] shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-sm font-bold text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {sending ? <Spinner className="h-4 w-4" /> : <SendIcon className="h-4 w-4" />}
              ارسال
            </button>
          </form>
        </div>
      </section>

      <TraceInspectorDrawer
        trace={selectedTrace}
        instructionTitles={instructionTitles}
        onClose={() => setSelectedTraceId(null)}
      />
    </div>
  );
}
