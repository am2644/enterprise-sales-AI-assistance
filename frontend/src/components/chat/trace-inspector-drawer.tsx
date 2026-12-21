"use client";

import { useEffect } from "react";

import { CloseIcon, ConsoleIcon } from "@/components/icons";
import { TraceDetailPanel } from "@/components/trace-detail-panel";
import { TraceStatusBadge } from "@/components/ui/badge";
import { formatDateTime } from "@/lib/format";
import type { Trace } from "@/lib/types";

export function TraceInspectorDrawer({
  trace,
  instructionTitles,
  onClose,
}: {
  trace: Trace | null;
  instructionTitles: Record<number, string>;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!trace) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [trace, onClose]);

  if (!trace) return null;

  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label="بازرسی Trace">
      <button
        type="button"
        aria-label="بستن بازرسی Trace"
        className="absolute inset-0 cursor-default bg-slate-900/30"
        onClick={onClose}
      />
      <aside className="absolute inset-y-0 end-0 flex w-full max-w-xl flex-col border-s border-slate-200 bg-white shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-200 px-4 py-3.5 sm:px-5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white">
                <ConsoleIcon className="h-4 w-4" />
              </span>
              <h2 className="text-base font-bold text-slate-900">
                بازرسی Trace <span className="font-mono" dir="ltr">#{trace.id}</span>
              </h2>
              <TraceStatusBadge status={trace.status} />
            </div>
            <p className="mt-1 text-xs text-slate-500">
              مسیر کامل پاسخ دستیار: ابزارها، اسناد بازیابی‌شده و دستورالعمل‌های اعمال‌شده —{" "}
              {formatDateTime(trace.created_at)}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="بستن"
            className="rounded-lg p-1.5 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900"
          >
            <CloseIcon className="h-5 w-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-4 sm:px-5">
          <TraceDetailPanel trace={trace} instructionTitles={instructionTitles} />
        </div>
      </aside>
    </div>
  );
}
