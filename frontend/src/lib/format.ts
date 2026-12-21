import type { ProformaStatus, Role, Trace, TraceStatus } from "./types";

const faNumber = new Intl.NumberFormat("fa-IR");
const faDateTime = new Intl.DateTimeFormat("fa-IR-u-ca-gregory", {
  dateStyle: "medium",
  timeStyle: "short",
});
const faDate = new Intl.DateTimeFormat("fa-IR-u-ca-gregory", {
  dateStyle: "medium",
});

export function formatInteger(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return faNumber.format(value);
}

export function formatRial(amountRial: number | null | undefined): string {
  if (amountRial === null || amountRial === undefined || Number.isNaN(amountRial)) return "—";
  return `${faNumber.format(amountRial)} ریال`;
}

export function rialToToman(amountRial: number): number {
  return Math.round(amountRial / 10);
}

export function formatToman(amountRial: number | null | undefined): string {
  if (amountRial === null || amountRial === undefined || Number.isNaN(amountRial)) return "—";
  return `${faNumber.format(rialToToman(amountRial))} تومان`;
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${faNumber.format(value)}٪`;
}

export function formatLatency(latencyMs: number | null | undefined): string {
  if (latencyMs === null || latencyMs === undefined || Number.isNaN(latencyMs)) return "—";
  if (latencyMs >= 1000) {
    return `${(latencyMs / 1000).toFixed(2)}s`;
  }
  return `${Math.round(latencyMs)}ms`;
}

export function formatTokens(tokens: number | null | undefined): string {
  if (tokens === null || tokens === undefined || Number.isNaN(tokens)) return "—";
  return tokens.toLocaleString("en-US");
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return faDateTime.format(date);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return faDate.format(date);
}

export function formatDateRange(from: string | null | undefined, to: string | null | undefined): string {
  const start = formatDate(from);
  const end = to ? formatDate(to) : "نامحدود";
  return `${start} تا ${end}`;
}

export function roleLabel(role: Role | string | null | undefined): string {
  if (role === "sales") return "کارشناس فروش";
  if (role === "analyst") return "تحلیلگر";
  return role ? String(role) : "—";
}

export const TRACE_STATUS_LABELS: Record<TraceStatus, string> = {
  ok: "موفق",
  timeout: "مهلت تمام‌شده",
  rate_limited: "محدودیت نرخ",
  invalid_output: "خروجی نامعتبر",
  error: "خطا",
};

export function traceStatusLabel(status: string | null | undefined): string {
  if (!status) return "—";
  return TRACE_STATUS_LABELS[status as TraceStatus] ?? status;
}

export function toolStatusLabel(status: string | null | undefined): string {
  if (status === "ok") return "موفق";
  if (status === "error") return "خطا";
  if (status === "blocked") return "مسدود شده";
  return status || "—";
}

export function proformaStatusLabel(status: ProformaStatus | string): string {
  if (status === "open") return "باز";
  if (status === "void") return "ابطال شده";
  return status;
}

export function snippet(text: string | null | undefined, maxLength = 80): string {
  if (!text) return "";
  const normalized = text.replace(/\s+/g, " ").trim();
  if (normalized.length <= maxLength) return normalized;
  return `${normalized.slice(0, maxLength - 1).trimEnd()}…`;
}

export function formatJson(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return "—";
  return score.toFixed(3);
}

export interface TraceMetrics {
  totalTurns: number;
  successCount: number;
  successRate: number;
  avgLatencyMs: number;
  p95LatencyMs: number;
  totalTokens: number;
}

export function computeTraceMetrics(traces: Trace[]): TraceMetrics {
  const totalTurns = traces.length;
  if (totalTurns === 0) {
    return {
      totalTurns: 0,
      successCount: 0,
      successRate: 0,
      avgLatencyMs: 0,
      p95LatencyMs: 0,
      totalTokens: 0,
    };
  }
  const successCount = traces.filter((trace) => trace.status === "ok").length;
  const latencies = traces.map((trace) => trace.latency_ms).sort((a, b) => a - b);
  const avgLatencyMs = latencies.reduce((sum, value) => sum + value, 0) / totalTurns;
  const p95Index = Math.max(Math.ceil(0.95 * totalTurns) - 1, 0);
  const p95LatencyMs = latencies[p95Index];
  const totalTokens = traces.reduce((sum, trace) => sum + (trace.total_tokens ?? 0), 0);

  return {
    totalTurns,
    successCount,
    successRate: successCount / totalTurns,
    avgLatencyMs,
    p95LatencyMs,
    totalTokens,
  };
}

export function filterTracesByStatus(
  traces: Trace[],
  status: TraceStatus | "all",
): Trace[] {
  if (status === "all") return traces;
  return traces.filter((trace) => trace.status === status);
}
