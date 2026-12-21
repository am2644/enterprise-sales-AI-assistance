import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { TraceDetailPanel } from "@/components/trace-detail-panel";
import type { Trace } from "@/lib/types";

function makeTrace(overrides: Partial<Trace> = {}): Trace {
  return {
    id: 17,
    conversation_id: "conv-1",
    user_id: 1,
    branch: "تهران",
    user_message: "سقف تخفیف مشتری طلایی امروز چقدر است؟",
    assistant_reply: "طبق سند SAL-02 سقف تخفیف ۱۵٪ است.",
    tool_calls: [
      {
        step: 1,
        tool_name: "search_knowledge",
        arguments: { query: "سقف تخفیف مشتری طلایی", as_of: "2026-12-31" },
        status: "ok",
        duration_ms: 420,
        result_preview: '{"doc_id": "SAL-02", "score": 0.91}',
        error: null,
      },
      {
        step: 2,
        tool_name: "confirm_pending_action",
        arguments: { confirmation_token: "00000000-0000-0000-0000-000000000000" },
        status: "blocked",
        duration_ms: 2,
        result_preview: null,
        error: "Guardrail violation: same-turn confirmation blocked",
      },
    ],
    retrieved_docs: [
      {
        doc_id: "SAL-02",
        title: "سیاست تخفیف فروش",
        effective_from: "2026-01-01",
        effective_to: null,
        score: 0.812,
        is_archived: false,
      },
      {
        doc_id: "SAL-01",
        title: "سیاست قدیمی تخفیف",
        effective_from: "2024-01-01",
        effective_to: "2025-12-31",
        score: 0.44,
        is_archived: true,
      },
    ],
    applied_instruction_ids: [3, 7],
    model_name: "deepseek-v4-flash",
    prompt_tokens: 512,
    completion_tokens: 128,
    total_tokens: 640,
    latency_ms: 1234,
    status: "ok",
    error_detail: null,
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  };
}

describe("TraceDetailPanel", () => {
  it("renders tool calls, retrieved docs and applied instructions", () => {
    render(
      <TraceDetailPanel
        trace={makeTrace()}
        instructionTitles={{ 3: "نمایش تومان", 7: "لحن رسمی" }}
      />,
    );

    // Tool calls
    expect(screen.getByText("ابزارهای فراخوانی‌شده (Tool Calls)")).toBeInTheDocument();
    expect(screen.getByText("search_knowledge")).toBeInTheDocument();
    expect(screen.getByText("confirm_pending_action")).toBeInTheDocument();
    // trace status badge + ok tool badge
    expect(screen.getAllByText("موفق").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("مسدود شده")).toBeInTheDocument();
    expect(screen.getByText(/Guardrail violation: same-turn confirmation blocked/)).toBeInTheDocument();
    expect(screen.getByText(/"query": "سقف تخفیف مشتری طلایی"/)).toBeInTheDocument();

    // Retrieved docs
    expect(screen.getByText("اسناد بازیابی‌شده (Retrieved Docs)")).toBeInTheDocument();
    expect(screen.getAllByText("SAL-02").length).toBeGreaterThan(0);
    expect(screen.getByText("سیاست تخفیف فروش")).toBeInTheDocument();
    expect(screen.getByText("آرشیو شده (منقضی)")).toBeInTheDocument();
    expect(screen.getByText("score 0.812")).toBeInTheDocument();
    expect(screen.getByText(/نامحدود/)).toBeInTheDocument();

    // Applied instructions
    expect(
      screen.getByText("دستورالعمل‌های اعمال‌شده (Applied Instructions)"),
    ).toBeInTheDocument();
    expect(screen.getByText("نمایش تومان")).toBeInTheDocument();
    expect(screen.getByText("لحن رسمی")).toBeInTheDocument();
    expect(screen.getByText("#3")).toBeInTheDocument();

    // Summary meta
    expect(screen.getByText("#17")).toBeInTheDocument();
    expect(screen.getByText("deepseek-v4-flash")).toBeInTheDocument();
    expect(screen.getByText("1.23s")).toBeInTheDocument();
    expect(screen.getByText("640")).toBeInTheDocument();
  });

  it("shows empty-state hints when a turn has no tools, docs or instructions", () => {
    render(
      <TraceDetailPanel
        trace={makeTrace({
          tool_calls: [],
          retrieved_docs: [],
          applied_instruction_ids: [],
          error_detail: "upstream timeout",
        })}
      />,
    );

    expect(screen.getByText("در این نوبت هیچ ابزاری فراخوانی نشد.")).toBeInTheDocument();
    expect(screen.getByText("سندی از پایگاه دانش بازیابی نشد.")).toBeInTheDocument();
    expect(
      screen.getByText("هیچ دستورالعمل فعالی در این نوبت اعمال نشد."),
    ).toBeInTheDocument();
    expect(screen.getByText(/جزئیات خطا: upstream timeout/)).toBeInTheDocument();
  });
});
