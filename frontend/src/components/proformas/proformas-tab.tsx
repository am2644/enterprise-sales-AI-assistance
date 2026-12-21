"use client";

import { useEffect, useMemo, useState } from "react";

import { ReceiptIcon, RefreshIcon } from "@/components/icons";
import { ProformaStatusBadge } from "@/components/ui/badge";
import { ErrorBanner, InfoBanner } from "@/components/ui/banner";
import { Spinner } from "@/components/ui/spinner";
import { api, ApiError } from "@/lib/api";
import {
  formatDateTime,
  formatInteger,
  formatPercent,
  formatRial,
  formatToman,
  snippet,
} from "@/lib/format";
import type { Proforma, ProformaStatus } from "@/lib/types";

type StatusFilter = ProformaStatus | "all";

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "خطای نامشخص رخ داد.";
}

export function ProformasTab({ isActive = true }: { isActive?: boolean }) {
  const [items, setItems] = useState<Proforma[]>([]);
  const [branch, setBranch] = useState<string>("");
  const [policyRefs, setPolicyRefs] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  useEffect(() => {
    if (!isActive) return;
    let cancelled = false;
    api
      .listProformas()
      .then((response) => {
        if (cancelled) return;
        setItems(response.items);
        setBranch(response.metadata.branch);
        setPolicyRefs(response.metadata.policy_refs);
        setError(null);
        setLoading(false);
        setLastUpdated(new Date().toISOString());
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

  const openCount = useMemo(
    () => items.filter((item) => item.status === "open").length,
    [items],
  );
  const voidCount = items.length - openCount;

  const visibleItems = useMemo(
    () =>
      statusFilter === "all"
        ? items
        : items.filter((item) => item.status === statusFilter),
    [items, statusFilter],
  );

  function refresh() {
    setLoading(true);
    setVersion((value) => value + 1);
  }

  const filters: { key: StatusFilter; label: string; count: number }[] = [
    { key: "all", label: "همه", count: items.length },
    { key: "open", label: "باز", count: openCount },
    { key: "void", label: "ابطال‌شده", count: voidCount },
  ];

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between sm:p-5">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-slate-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-slate-900 text-white">
              <ReceiptIcon className="h-4 w-4" />
            </span>
            دفتر پیش‌فاکتورهای شعبه {branch && <span className="text-indigo-700">{branch}</span>}
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            پیش‌فاکتورهای باز و ابطال‌شده شعبه شما — سابقه ابطال برای حسابرسی حفظ می‌شود.
            {lastUpdated && (
              <span className="ms-2 text-slate-400">
                آخرین به‌روزرسانی: {formatDateTime(lastUpdated)}
              </span>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg bg-slate-100 p-0.5">
            {filters.map((filter) => (
              <button
                key={filter.key}
                type="button"
                onClick={() => setStatusFilter(filter.key)}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                  statusFilter === filter.key
                    ? "bg-white text-slate-900 shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {filter.label}
                <span className="ms-1 text-[10px] opacity-70">
                  ({formatInteger(filter.count)})
                </span>
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={refresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-bold text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-60"
          >
            {loading ? (
              <Spinner className="h-3.5 w-3.5" />
            ) : (
              <RefreshIcon className="h-3.5 w-3.5" />
            )}
            بازخوانی از پایگاه داده
          </button>
        </div>
      </div>

      <InfoBanner>
        ثبت و ابطال پیش‌فاکتور فقط پس از نمایش جزئیات و <strong>تأیید صریح همان کاربر</strong> در
        گفت‌وگو انجام می‌شود. پیش‌فاکتورهای ابطال‌شده حذف نمی‌شوند تا سابقه کامل بماند.
        {policyRefs.length > 0 && (
          <span className="ms-1 text-xs opacity-75" dir="ltr">
            ({policyRefs.join(", ")})
          </span>
        )}
      </InfoBanner>

      {error && <ErrorBanner message={error} onRetry={refresh} />}

      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1000px] border-collapse text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-start text-[11px] font-bold text-slate-500">
                <th className="px-3 py-2.5 text-start">شناسه</th>
                <th className="px-3 py-2.5 text-start">مشتری</th>
                <th className="px-3 py-2.5 text-start">خدمت</th>
                <th className="px-3 py-2.5 text-start">تعداد</th>
                <th className="px-3 py-2.5 text-start">قیمت واحد</th>
                <th className="px-3 py-2.5 text-start">تخفیف</th>
                <th className="px-3 py-2.5 text-start">مبلغ نهایی</th>
                <th className="px-3 py-2.5 text-start">وضعیت</th>
                <th className="px-3 py-2.5 text-start">تاریخ ثبت</th>
                <th className="px-3 py-2.5 text-start">ابطال</th>
              </tr>
            </thead>
            <tbody>
              {visibleItems.map((proforma) => {
                const isVoid = proforma.status === "void";
                return (
                  <tr
                    key={proforma.id}
                    className={`border-b border-slate-100 last:border-b-0 ${
                      isVoid ? "bg-red-50/30" : "hover:bg-slate-50/60"
                    }`}
                  >
                    <td className="px-3 py-3 font-mono text-xs font-bold text-slate-700">
                      #{proforma.id}
                    </td>
                    <td className="px-3 py-3">
                      <p className="text-xs font-bold text-slate-900">
                        {proforma.customer_name}
                      </p>
                      <p className="mt-0.5 font-mono text-[10px] text-slate-400" dir="ltr">
                        customer #{proforma.customer_id}
                      </p>
                    </td>
                    <td className="px-3 py-3">
                      <p className="text-xs font-semibold text-slate-800">
                        {proforma.service_name}
                      </p>
                      <p className="mt-0.5 font-mono text-[10px] text-slate-400" dir="ltr">
                        service #{proforma.service_id}
                      </p>
                    </td>
                    <td className="px-3 py-3 text-xs font-semibold text-slate-800">
                      {formatInteger(proforma.qty)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-xs text-slate-700">
                      {formatRial(proforma.unit_price_rial)}
                    </td>
                    <td className="px-3 py-3 text-xs font-semibold text-slate-700">
                      {formatPercent(proforma.discount_pct)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <p
                        className={`text-xs font-bold ${
                          isVoid
                            ? "text-slate-400 line-through"
                            : "text-slate-900"
                        }`}
                      >
                        {formatRial(proforma.final_amount_rial)}
                      </p>
                      <p className="mt-0.5 text-[10px] text-slate-500">
                        {formatToman(proforma.final_amount_rial)}
                      </p>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3">
                      <ProformaStatusBadge status={proforma.status} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 text-[11px] text-slate-600">
                      {formatDateTime(proforma.created_at)}
                    </td>
                    <td className="px-3 py-3 text-[11px] leading-5 text-slate-600">
                      {isVoid ? (
                        <div>
                          <p className="font-semibold text-red-700">
                            {formatDateTime(proforma.voided_at)}
                          </p>
                          {proforma.void_reason && (
                            <p
                              className="mt-0.5 max-w-48 text-[10px] text-slate-500"
                              title={proforma.void_reason}
                            >
                              دلیل: {snippet(proforma.void_reason, 40)}
                            </p>
                          )}
                        </div>
                      ) : (
                        <span className="text-slate-300">—</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {loading && items.length === 0 && (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Spinner className="h-5 w-5 text-indigo-600" />
            در حال بارگذاری پیش‌فاکتورها…
          </div>
        )}

        {!loading && !error && visibleItems.length === 0 && (
          <div className="flex flex-col items-center gap-2 px-4 py-12 text-center">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-100 text-slate-400">
              <ReceiptIcon className="h-5 w-5" />
            </span>
            <p className="text-sm font-semibold text-slate-700">
              {items.length === 0
                ? "هنوز پیش‌فاکتوری در این شعبه ثبت نشده است."
                : "موردی با این فیلتر وجود ندارد."}
            </p>
            <p className="text-xs text-slate-500">
              برای ثبت پیش‌فاکتور، در تب «گفت‌وگو با دستیار» درخواست خود را مطرح کنید و پس از
              مشاهده پیش‌نمایش، آن را تأیید کنید.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
