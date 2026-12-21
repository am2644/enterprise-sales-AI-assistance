"use client";

import type { ReactNode } from "react";

import {
  ClockIcon,
  ConsoleIcon,
  DocumentIcon,
  SlidersIcon,
} from "@/components/icons";
import { MarkdownContent } from "@/components/markdown-content";
import { Badge, ToolStatusBadge, TraceStatusBadge } from "@/components/ui/badge";
import { ErrorBanner } from "@/components/ui/banner";
import {
  formatDateRange,
  formatDateTime,
  formatInteger,
  formatJson,
  formatLatency,
  formatScore,
  formatTokens,
} from "@/lib/format";
import type { Trace } from "@/lib/types";

function SectionTitle({
  icon,
  title,
  count,
}: {
  icon: ReactNode;
  title: string;
  count?: number;
}) {
  return (
    <div className="mb-2 flex items-center gap-2">
      <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-slate-100 text-slate-600">
        {icon}
      </span>
      <h3 className="text-sm font-bold text-slate-900">{title}</h3>
      {count !== undefined && (
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
          {formatInteger(count)}
        </span>
      )}
    </div>
  );
}

function MetaItem({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-lg bg-slate-50 px-3 py-2 ring-1 ring-inset ring-slate-200">
      <dt className="text-[11px] font-medium text-slate-500">{label}</dt>
      <dd className="mt-0.5 text-xs font-bold text-slate-900">{value}</dd>
    </div>
  );
}

export function TraceDetailPanel({
  trace,
  instructionTitles = {},
}: {
  trace: Trace;
  instructionTitles?: Record<number, string>;
}) {
  return (
    <div className="flex flex-col gap-5">
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <MetaItem label="شناسه Trace" value={`#${trace.id}`} />
        <MetaItem label="وضعیت" value={<TraceStatusBadge status={trace.status} />} />
        <MetaItem label="مدل" value={<span className="font-mono text-[11px]" dir="ltr">{trace.model_name}</span>} />
        <MetaItem label="زمان ثبت" value={formatDateTime(trace.created_at)} />
        <MetaItem
          label="تأخیر پاسخ"
          value={
            <span className="inline-flex items-center gap-1">
              <ClockIcon className="h-3.5 w-3.5 text-slate-400" />
              {formatLatency(trace.latency_ms)}
            </span>
          }
        />
        <MetaItem
          label="توکن‌ها (کل)"
          value={
            <span title={`ورودی: ${formatTokens(trace.prompt_tokens)} / خروجی: ${formatTokens(trace.completion_tokens)}`}>
              {formatTokens(trace.total_tokens)}
            </span>
          }
        />
        <MetaItem label="توکن‌ها (ورودی / خروجی)" value={`ورودی ${formatTokens(trace.prompt_tokens)} • خروجی ${formatTokens(trace.completion_tokens)}`} />
        <MetaItem label="شعبه" value={trace.branch || "—"} />
      </dl>

      {trace.error_detail && (
        <ErrorBanner message={`جزئیات خطا: ${trace.error_detail}`} />
      )}

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <p className="mb-1 text-[11px] font-bold text-slate-500">پیام کاربر</p>
          <p className="whitespace-pre-wrap text-sm leading-7 text-slate-800">
            {trace.user_message}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3">
          <p className="mb-1 text-[11px] font-bold text-slate-500">پاسخ دستیار</p>
          <MarkdownContent content={trace.assistant_reply} />
        </div>
      </div>

      <section>
        <SectionTitle
          icon={<ConsoleIcon className="h-4 w-4" />}
          title="ابزارهای فراخوانی‌شده (Tool Calls)"
          count={trace.tool_calls.length}
        />
        {trace.tool_calls.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            در این نوبت هیچ ابزاری فراخوانی نشد.
          </p>
        ) : (
          <ol className="flex flex-col gap-2.5">
            {trace.tool_calls.map((call, index) => (
              <li
                key={`${call.step}-${call.tool_name}-${index}`}
                className="rounded-xl border border-slate-200 bg-white p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-[11px] font-bold text-white">
                    {formatInteger(call.step)}
                  </span>
                  <span dir="ltr" className="font-mono text-xs font-bold text-indigo-700">
                    {call.tool_name}
                  </span>
                  <ToolStatusBadge status={call.status} />
                  <span className="ms-auto inline-flex items-center gap-1 text-[11px] font-semibold text-slate-500">
                    <ClockIcon className="h-3.5 w-3.5" />
                    {formatLatency(call.duration_ms)}
                  </span>
                </div>
                <div className="mt-2.5">
                  <p className="mb-1 text-[11px] font-bold text-slate-500">آرگومان‌ها (Arguments)</p>
                  <pre
                    dir="ltr"
                    className="max-h-48 overflow-auto rounded-lg bg-slate-900 px-3 py-2 text-start font-mono text-[11px] leading-5 text-slate-100"
                  >
                    {formatJson(call.arguments)}
                  </pre>
                </div>
                {call.error && (
                  <p className="mt-2 rounded-lg bg-red-50 px-2.5 py-1.5 text-xs leading-6 text-red-700 ring-1 ring-inset ring-red-200">
                    خطا: {call.error}
                  </p>
                )}
                <details className="group mt-2">
                  <summary className="cursor-pointer select-none text-[11px] font-semibold text-indigo-600 hover:text-indigo-800">
                    پیش‌نمایش نتیجه
                  </summary>
                  <pre
                    dir="ltr"
                    className="mt-1.5 max-h-64 overflow-auto rounded-lg bg-slate-50 px-3 py-2 text-start font-mono text-[11px] leading-5 text-slate-700 ring-1 ring-inset ring-slate-200"
                  >
                    {call.result_preview ?? "—"}
                  </pre>
                </details>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section>
        <SectionTitle
          icon={<DocumentIcon className="h-4 w-4" />}
          title="اسناد بازیابی‌شده (Retrieved Docs)"
          count={trace.retrieved_docs.length}
        />
        {trace.retrieved_docs.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            سندی از پایگاه دانش بازیابی نشد.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {trace.retrieved_docs.map((doc, index) => (
              <li
                key={`${doc.doc_id}-${index}`}
                className="flex flex-wrap items-start gap-2.5 rounded-xl border border-slate-200 bg-white px-3 py-2.5"
              >
                <Badge tone="indigo" className="font-mono" >
                  <span dir="ltr">{doc.doc_id}</span>
                </Badge>
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-bold text-slate-900">{doc.title}</p>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    اعتبار: {formatDateRange(doc.effective_from, doc.effective_to)}
                  </p>
                </div>
                <div className="flex shrink-0 flex-col items-end gap-1">
                  {doc.is_archived ? (
                    <Badge tone="red" dot>
                      آرشیو شده (منقضی)
                    </Badge>
                  ) : (
                    <Badge tone="emerald" dot>
                      معتبر
                    </Badge>
                  )}
                  <span className="font-mono text-[11px] text-slate-500" title="امتیاز ارتباط">
                    score {formatScore(doc.score)}
                  </span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <SectionTitle
          icon={<SlidersIcon className="h-4 w-4" />}
          title="دستورالعمل‌های اعمال‌شده (Applied Instructions)"
          count={trace.applied_instruction_ids.length}
        />
        {trace.applied_instruction_ids.length === 0 ? (
          <p className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-3 py-3 text-xs text-slate-500">
            هیچ دستورالعمل فعالی در این نوبت اعمال نشد.
          </p>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {trace.applied_instruction_ids.map((id) => (
              <li key={id}>
                <Badge tone="violet" className="gap-1.5">
                  <span className="font-mono" dir="ltr">
                    #{id}
                  </span>
                  {instructionTitles[id] ? (
                    <span className="font-medium">{instructionTitles[id]}</span>
                  ) : (
                    <span className="font-medium opacity-75">دستورالعمل فعال</span>
                  )}
                </Badge>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
