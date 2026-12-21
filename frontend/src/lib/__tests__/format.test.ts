import { describe, expect, it } from "vitest";

import {
  computeTraceMetrics,
  filterTracesByStatus,
  formatDateRange,
  formatDateTime,
  formatInteger,
  formatJson,
  formatLatency,
  formatPercent,
  formatRial,
  formatScore,
  formatTokens,
  formatToman,
  proformaStatusLabel,
  rialToToman,
  roleLabel,
  snippet,
  toolStatusLabel,
  traceStatusLabel,
} from "@/lib/format";
import type { Trace } from "@/lib/types";

function makeTrace(overrides: Partial<Trace> = {}): Trace {
  return {
    id: 1,
    conversation_id: "00000000-0000-0000-0000-000000000001",
    user_id: 1,
    branch: "تهران",
    user_message: "سلام",
    assistant_reply: "پاسخ",
    tool_calls: [],
    retrieved_docs: [],
    applied_instruction_ids: [],
    model_name: "deepseek-v4-flash",
    prompt_tokens: 10,
    completion_tokens: 10,
    total_tokens: 20,
    latency_ms: 100,
    status: "ok",
    error_detail: null,
    created_at: "2026-12-21T10:00:00Z",
    ...overrides,
  };
}

describe("currency formatting", () => {
  it("formats rial with Persian digits and separators", () => {
    expect(formatRial(28_800_000)).toBe("۲۸٬۸۰۰٬۰۰۰ ریال");
    expect(formatRial(0)).toBe("۰ ریال");
    expect(formatRial(null)).toBe("—");
  });

  it("converts rial to toman by dividing by ten and rounding", () => {
    expect(rialToToman(28_800_000)).toBe(2_880_000);
    expect(rialToToman(15)).toBe(2);
    expect(formatToman(28_800_000)).toBe("۲٬۸۸۰٬۰۰۰ تومان");
    expect(formatToman(undefined)).toBe("—");
  });
});

describe("number formatting", () => {
  it("formats integers and percentages with Persian digits", () => {
    expect(formatInteger(1234)).toBe("۱٬۲۳۴");
    expect(formatInteger(null)).toBe("—");
    expect(formatPercent(10)).toBe("۱۰٪");
    expect(formatPercent(undefined)).toBe("—");
  });

  it("formats latency in ms or seconds", () => {
    expect(formatLatency(850)).toBe("850ms");
    expect(formatLatency(1234)).toBe("1.23s");
    expect(formatLatency(1000)).toBe("1.00s");
    expect(formatLatency(null)).toBe("—");
  });

  it("formats token counts with Latin separators", () => {
    expect(formatTokens(12345)).toBe("12,345");
    expect(formatTokens(null)).toBe("—");
  });

  it("formats scores to three decimals", () => {
    expect(formatScore(0.81234)).toBe("0.812");
    expect(formatScore(null)).toBe("—");
  });
});

describe("date formatting", () => {
  it("formats ISO timestamps in the Gregorian calendar with Persian month names", () => {
    const formatted = formatDateTime("2026-12-21T10:30:00Z");
    expect(formatted).toContain("۲۰۲۶");
    expect(formatted).toContain("دسامبر");
  });

  it("renders open-ended effective ranges as unbounded", () => {
    const range = formatDateRange("2026-01-01", null);
    expect(range).toContain("نامحدود");
    expect(range).toContain("۲۰۲۶");
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime("not-a-date")).toBe("—");
  });
});

describe("labels", () => {
  it("maps roles, trace statuses, tool statuses and proforma statuses", () => {
    expect(roleLabel("sales")).toBe("کارشناس فروش");
    expect(roleLabel("analyst")).toBe("تحلیلگر");
    expect(traceStatusLabel("ok")).toBe("موفق");
    expect(traceStatusLabel("rate_limited")).toBe("محدودیت نرخ");
    expect(traceStatusLabel("invalid_output")).toBe("خروجی نامعتبر");
    expect(traceStatusLabel("weird")).toBe("weird");
    expect(toolStatusLabel("blocked")).toBe("مسدود شده");
    expect(toolStatusLabel("error")).toBe("خطا");
    expect(proformaStatusLabel("open")).toBe("باز");
    expect(proformaStatusLabel("void")).toBe("ابطال شده");
  });
});

describe("text helpers", () => {
  it("normalizes whitespace and truncates snippets", () => {
    expect(snippet("  سلام\n\n  دنیا  ")).toBe("سلام دنیا");
    expect(snippet("abcdefghij", 6)).toBe("abcde…");
    expect(snippet(null)).toBe("");
  });

  it("pretty-prints JSON arguments and handles empty values", () => {
    expect(formatJson({ customer_id: 1 })).toBe('{\n  "customer_id": 1\n}');
    expect(formatJson(null)).toBe("—");
    expect(formatJson("raw")).toBe("raw");
  });
});

describe("computeTraceMetrics", () => {
  it("returns zeroed metrics for an empty trace list", () => {
    expect(computeTraceMetrics([])).toEqual({
      totalTurns: 0,
      successCount: 0,
      successRate: 0,
      avgLatencyMs: 0,
      p95LatencyMs: 0,
      totalTokens: 0,
    });
  });

  it("computes turns, success rate, average, P95 and token sum", () => {
    const traces = [
      makeTrace({ id: 1, status: "ok", latency_ms: 100, total_tokens: 10 }),
      makeTrace({ id: 2, status: "ok", latency_ms: 200, total_tokens: 20 }),
      makeTrace({ id: 3, status: "ok", latency_ms: 300, total_tokens: 30 }),
      makeTrace({ id: 4, status: "timeout", latency_ms: 400, total_tokens: 40 }),
      makeTrace({ id: 5, status: "error", latency_ms: 500, total_tokens: null }),
    ];
    const metrics = computeTraceMetrics(traces);
    expect(metrics.totalTurns).toBe(5);
    expect(metrics.successCount).toBe(3);
    expect(metrics.successRate).toBeCloseTo(0.6);
    expect(metrics.avgLatencyMs).toBe(300);
    // nearest-rank P95 for 5 samples = max sample
    expect(metrics.p95LatencyMs).toBe(500);
    expect(metrics.totalTokens).toBe(100);
  });

  it("uses the nearest-rank method for P95 on larger samples", () => {
    const traces = Array.from({ length: 20 }, (_, index) =>
      makeTrace({ id: index + 1, latency_ms: (index + 1) * 10 }),
    );
    // ceil(0.95 * 20) - 1 = 18 => 19th smallest latency = 190
    expect(computeTraceMetrics(traces).p95LatencyMs).toBe(190);
  });
});

describe("filterTracesByStatus", () => {
  it("returns all traces for the 'all' filter and filters by status otherwise", () => {
    const traces = [
      makeTrace({ id: 1, status: "ok" }),
      makeTrace({ id: 2, status: "rate_limited" }),
      makeTrace({ id: 3, status: "ok" }),
    ];
    expect(filterTracesByStatus(traces, "all")).toHaveLength(3);
    expect(filterTracesByStatus(traces, "ok").map((trace) => trace.id)).toEqual([1, 3]);
    expect(filterTracesByStatus(traces, "rate_limited").map((trace) => trace.id)).toEqual([2]);
    expect(filterTracesByStatus(traces, "timeout")).toHaveLength(0);
  });
});
