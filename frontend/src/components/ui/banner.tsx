import type { ReactNode } from "react";

import { AlertIcon, InfoIcon } from "@/components/icons";

export function ErrorBanner({
  message,
  onRetry,
  retryLabel = "تلاش دوباره",
  onDismiss,
}: {
  message: string;
  onRetry?: () => void;
  retryLabel?: string;
  onDismiss?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
    >
      <AlertIcon className="mt-0.5 h-4 w-4 shrink-0 text-red-500" />
      <p className="flex-1 leading-6">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="shrink-0 rounded-md bg-red-600 px-2.5 py-1 text-xs font-semibold text-white transition-colors hover:bg-red-700"
        >
          {retryLabel}
        </button>
      )}
      {onDismiss && (
        <button
          type="button"
          onClick={onDismiss}
          className="shrink-0 rounded-md px-2 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
        >
          بستن
        </button>
      )}
    </div>
  );
}

export function InfoBanner({
  title,
  children,
  tone = "info",
}: {
  title?: string;
  children: ReactNode;
  tone?: "info" | "warning";
}) {
  const styles =
    tone === "warning"
      ? "border-amber-200 bg-amber-50 text-amber-900"
      : "border-indigo-200 bg-indigo-50 text-indigo-900";
  const iconColor = tone === "warning" ? "text-amber-500" : "text-indigo-500";
  return (
    <div className={`flex items-start gap-2.5 rounded-xl border px-3.5 py-3 text-sm ${styles}`}>
      {tone === "warning" ? (
        <AlertIcon className={`mt-0.5 h-4 w-4 shrink-0 ${iconColor}`} />
      ) : (
        <InfoIcon className={`mt-0.5 h-4 w-4 shrink-0 ${iconColor}`} />
      )}
      <div className="flex-1 leading-7">
        {title && <p className="font-bold">{title}</p>}
        <div>{children}</div>
      </div>
    </div>
  );
}
