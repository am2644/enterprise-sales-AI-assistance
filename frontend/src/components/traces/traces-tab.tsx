"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";

import {
  ActivityIcon,
  ClockIcon,
  ConsoleIcon,
  DocumentIcon,
  EyeIcon,
  RefreshIcon,
} from "@/components/icons";
import { TraceDetailPanel } from "@/components/trace-detail-panel";
import { Badge, TraceStatusBadge } from "@/components/ui/badge";
import { ErrorBanner } from "@/components/ui/banner";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { api, ApiError } from "@/lib/api";
import {
  computeTraceMetrics,
  filterTracesByStatus,
  formatDateTime,
  formatInteger,
  formatLatency,
  formatPercent,
  formatTokens,
  snippet,
  TRACE_STATUS_LABELS,
} from "@/lib/format";
import type { Trace, TraceStatus } from "@/lib/types";

type StatusFilter = TraceStatus | "all";

const TRACE_LIMIT = 200;

const FILTER_ORDER: StatusFilter[] = [
  "all",
  "ok",
  "timeout",
  "rate_limited",
  "invalid_output",
  "error",
];

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "خطای نامشخص رخ داد.";
}

function KpiCard({
  icon,
  label,
  value,
  hint,
  tone = "slate",
}: {
  icon: ReactNode;
  label: string;
  value: string;
  hint: string;
  tone?: "slate" | "emerald" | "indigo" | "amber";
}) {
  const toneClass =
    tone === "emerald"
      ? "bg-emerald-50 text-emerald-700"
      : tone === "indigo"
        ? "bg-indigo-50 text-indigo-700"
        : tone === "amber"
          ? "bg-amber-50 text-amber-700"
          : "bg-slate-100 text-slate-600";
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold text-slate-500">{label}</p>
        <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${toneClass}`}>
          {icon}
        </span>
      </div>
      <p className="mt-2 text-2xl font-black tracking-tight text-slate-900" dir="ltr">
        {value}
      </p>
      <p className="mt-1 text-[11px] text-slate-500">{hint}</p>
    </div>
  );
}

export function TracesTab({
  instructionTitles,
  isActive = true,
}: {
  instructionTitles: Record<number, string>;
  isActive?: boolean;
}) {
  const [traces, setTraces] = useState<Trace[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [selectedTrace, setSelectedTrace] = useState<Trace | null>(null);

  useEffect(() => {
    if (!isActive) return;
    let cancelled = false;
    api
      .listTraces({ limit: TRACE_LIMIT })
      .then((response) => {
        if (cancelled) return;
        setTraces(response.items);
        setTotal(response.total);
        setError(null);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(errorMessage(err));
        setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [version, isActive]);

  function refresh() {
    setLoading(true);
    setVersion((value) => value + 1);
  }

  const metrics = useMemo(() => computeTraceMetrics(traces), [traces]);
  const visibleTraces = useMemo(
    () => filterTracesByStatus(traces, statusFilter),
    [traces, statusFilter],
  );

  const countsByStatus = useMemo(() => {
    const counts: Record<StatusFilter, number> = {
      all: traces.length,
      ok: 0,
      timeout: 0,
      rate_limited: 0,
      invalid_output: 0,
      error: 0,
    };
    for (const trace of traces) {
      counts[trace.status] += 1;
    }
    return counts;
  }, [traces]);

  const truncated = total > traces.length;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between sm:p-5">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white">
              <ActivityIcon className="h-4 w-4" />
            </span>
            ارزیابی و لاگ عملکرد دستیار
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            همه نوبت‌های گفتگوی شما با وضعیت، تأخیر، مصرف توکن، ابزارها و اسناد بازیابی‌شده.
            {truncated && (
              <span className="ms-1 text-amber-700">
                (نمایش {formatInteger(traces.length)} مورد آخر از {formatInteger(total)})
              </span>
            )}
          </p>
        </div>
        <button
          type="button"
          onClick={refresh}
          disabled={loading}
          className="inline-flex items-center gap-1.5 self-start rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-60 sm:self-auto"
        >
          {loading ? <Spinner className="h-3.5 w-3.5" /> : <RefreshIcon className="h-3.5 w-3.5" />}
          بازخوانی
        </button>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
        <KpiCard
          icon={<ConsoleIcon className="h-4 w-4" />}
          label="تعداد نوبت‌ها"
          value={formatInteger(metrics.totalTurns)}
          hint={truncated ? `از مجموع ${formatInteger(total)} نوبت` : "کل نوبت‌های ثبت‌شده"}
        />
        <KpiCard
          icon={<ActivityIcon className="h-4 w-4" />}
          label="نرخ موفقیت"
          value={formatPercent(Math.round(metrics.successRate * 100))}
          hint={`${formatInteger(metrics.successCount)} از ${formatInteger(metrics.totalTurns)} نوبت موفق`}
          tone="emerald"
        />
        <KpiCard
          icon={<ClockIcon className="h-4 w-4" />}
          label="میانگین تأخیر"
          value={formatLatency(metrics.avgLatencyMs)}
          hint="میانگین زمان پاسخ کامل"
          tone="indigo"
        />
        <KpiCard
          icon={<ClockIcon className="h-4 w-4" />}
          label="تأخیر P95"
          value={formatLatency(metrics.p95LatencyMs)}
          hint="۹۵٪ پاسخ‌ها سریع‌تر از این مقدار"
          tone="amber"
        />
        <KpiCard
          icon={<DocumentIcon className="h-4 w-4" />}
          label="مجموع توکن‌ها"
          value={formatTokens(metrics.totalTokens)}
          hint="مصرف کل توکن ورودی و خروجی"
        />
      </div>

      {error && <ErrorBanner message={error} onRetry={refresh} />}

      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {FILTER_ORDER.map((status) => (
              <button
                key={status}
                type="button"
                onClick={() => setStatusFilter(status)}
                className={`rounded-full px-3 py-1 text-[11px] font-bold transition-colors ${
                  statusFilter === status
                    ? "bg-slate-900 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                }`}
              >
                {status === "all" ? "همه" : TRACE_STATUS_LABELS[status]}
                <span className="ms-1 opacity-70">({formatInteger(countsByStatus[status])})</span>
              </button>
            ))}
          </div>
          <p className="text-[11px] text-slate-400">برای مشاهده جزئیات کامل، روی هر ردیف کلیک کنید.</p>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[1050px] border-collapse text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-[11px] font-bold text-slate-500">
                <th className="px-3 py-2.5 text-start">زمان</th>
                <th className="px-3 py-2.5 text-start">پیام کاربر</th>
                <th className="px-3 py-2.5 text-start">مدل</th>
                <th className="px-3 py-2.5 text-start">ابزارها</th>
                <th className="px-3 py-2.5 text-start">اسناد</th>
                <th className="px-3 py-2.5 text-start">تأخیر</th>
                <th className="px-3 py-2.5 text-start">توکن</th>
                <th className="px-3 py-2.5 text-start">وضعیت</th>
                <th className="px-3 py-2.5 text-start">
                  <span className="sr-only">عملیات</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {visibleTraces.map((trace) => (
                <tr
                  key={trace.id}
                  onClick={() => setSelectedTrace(trace)}
                  className="cursor-pointer border-b border-slate-100 transition-colors last:border-b-0 hover:bg-indigo-50/40"
                >
                  <td className="whitespace-nowrap px-3 py-3 text-[11px] text-slate-600">
                    <p className="font-mono font-bold text-slate-700">#{trace.id}</p>
                    <p className="mt-0.5">{formatDateTime(trace.created_at)}</p>
                  </td>
                  <td className="max-w-72 px-3 py-3">
                    <p className="text-xs leading-5 text-slate-800" title={trace.user_message}>
                      {snippet(trace.user_message, 64)}
                    </p>
                  </td>
                  <td className="px-3 py-3">
                    <span className="font-mono text-[10px] text-slate-600" dir="ltr">
                      {trace.model_name}
                    </span>
                  </td>
                  <td className="px-3 py-3">
                    {trace.tool_calls.length === 0 ? (
                      <span className="text-slate-300">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {trace.tool_calls.slice(0, 2).map((call, index) => (
                          <Badge
                            key={`${call.step}-${call.tool_name}-${index}`}
                            tone={call.status === "ok" ? "slate" : call.status === "blocked" ? "amber" : "red"}
                            className="font-mono"
                            title={`${call.tool_name}: ${call.status}`}
                          >
                            <span dir="ltr">{call.tool_name}</span>
                          </Badge>
                        ))}
                        {trace.tool_calls.length > 2 && (
                          <Badge tone="slate">+{formatInteger(trace.tool_calls.length - 2)}</Badge>
                        )}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-3">
                    {trace.retrieved_docs.length === 0 ? (
                      <span className="text-slate-300">—</span>
                    ) : (
                      <div className="flex flex-wrap gap-1">
                        {trace.retrieved_docs.slice(0, 2).map((doc, index) => (
                          <Badge key={`${doc.doc_id}-${index}`} tone="indigo" className="font-mono">
                            <span dir="ltr">{doc.doc_id}</span>
                          </Badge>
                        ))}
                        {trace.retrieved_docs.length > 2 && (
                          <Badge tone="indigo">+{formatInteger(trace.retrieved_docs.length - 2)}</Badge>
                        )}
                      </div>
                    )}
                  </td>
                  <td className="whitespace-nowrap px-3 py-3 text-xs font-semibold text-slate-700">
                    {formatLatency(trace.latency_ms)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-700" dir="ltr">
                    {formatTokens(trace.total_tokens)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-3">
                    <TraceStatusBadge status={trace.status} />
                  </td>
                  <td className="whitespace-nowrap px-3 py-3">
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        setSelectedTrace(trace);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-[11px] font-bold text-indigo-700 transition-colors hover:bg-indigo-100"
                    >
                      <EyeIcon className="h-3.5 w-3.5" />
                      مشاهده
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {loading && traces.length === 0 && (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Spinner className="h-5 w-5 text-indigo-600" />
            در حال بارگذاری Traceها…
          </div>
        )}

        {!loading && !error && visibleTraces.length === 0 && (
          <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-400">
              <ActivityIcon className="h-5 w-5" />
            </span>
            <p className="text-sm font-semibold text-slate-700">
              {traces.length === 0
                ? "هنوز هیچ نوبت گفتگویی ثبت نشده است."
                : "موردی با این وضعیت یافت نشد."}
            </p>
            <p className="text-xs text-slate-500">
              پس از گفتگو با دستیار، Trace هر نوبت به‌صورت خودکار اینجا ثبت می‌شود.
            </p>
          </div>
        )}
      </div>

      <Modal
        open={selectedTrace !== null}
        onClose={() => setSelectedTrace(null)}
        title={
          <span>
            جزئیات کامل Trace{" "}
            <span className="font-mono" dir="ltr">
              #{selectedTrace?.id}
            </span>
          </span>
        }
        subtitle={
          selectedTrace
            ? `${formatDateTime(selectedTrace.created_at)} — مدل ${selectedTrace.model_name}`
            : undefined
        }
        size="xl"
      >
        {selectedTrace && (
          <TraceDetailPanel trace={selectedTrace} instructionTitles={instructionTitles} />
        )}
      </Modal>
    </div>
  );
}
