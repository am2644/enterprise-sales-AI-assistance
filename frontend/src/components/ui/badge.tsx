import type { ReactNode } from "react";

import {
  proformaStatusLabel,
  roleLabel,
  toolStatusLabel,
  traceStatusLabel,
} from "@/lib/format";
import type { ProformaStatus, Role, TraceStatus } from "@/lib/types";

export type BadgeTone =
  | "slate"
  | "indigo"
  | "emerald"
  | "amber"
  | "red"
  | "sky"
  | "violet";

const TONE_CLASSES: Record<BadgeTone, string> = {
  slate: "bg-slate-100 text-slate-700 ring-slate-300",
  indigo: "bg-indigo-50 text-indigo-700 ring-indigo-200",
  emerald: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  red: "bg-red-50 text-red-700 ring-red-200",
  sky: "bg-sky-50 text-sky-700 ring-sky-200",
  violet: "bg-violet-50 text-violet-700 ring-violet-200",
};

const DOT_CLASSES: Record<BadgeTone, string> = {
  slate: "bg-slate-500",
  indigo: "bg-indigo-500",
  emerald: "bg-emerald-500",
  amber: "bg-amber-500",
  red: "bg-red-500",
  sky: "bg-sky-500",
  violet: "bg-violet-500",
};

export function Badge({
  children,
  tone = "slate",
  dot = false,
  className = "",
  title,
}: {
  children: ReactNode;
  tone?: BadgeTone;
  dot?: boolean;
  className?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset ${TONE_CLASSES[tone]} ${className}`}
    >
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${DOT_CLASSES[tone]}`} />}
      {children}
    </span>
  );
}

const TRACE_STATUS_TONES: Record<TraceStatus, BadgeTone> = {
  ok: "emerald",
  timeout: "amber",
  rate_limited: "amber",
  invalid_output: "violet",
  error: "red",
};

export function TraceStatusBadge({ status }: { status: TraceStatus | string }) {
  const tone = TRACE_STATUS_TONES[status as TraceStatus] ?? "slate";
  return (
    <Badge tone={tone} dot>
      {traceStatusLabel(status)}
    </Badge>
  );
}

export function ToolStatusBadge({ status }: { status: string }) {
  const tone: BadgeTone =
    status === "ok" ? "emerald" : status === "error" ? "red" : status === "blocked" ? "amber" : "slate";
  return <Badge tone={tone}>{toolStatusLabel(status)}</Badge>;
}

export function ProformaStatusBadge({ status }: { status: ProformaStatus | string }) {
  const tone: BadgeTone = status === "open" ? "emerald" : status === "void" ? "red" : "slate";
  return (
    <Badge tone={tone} dot>
      {proformaStatusLabel(status)}
    </Badge>
  );
}

export function RoleBadge({ role }: { role: Role | string }) {
  const tone: BadgeTone = role === "sales" ? "indigo" : role === "analyst" ? "sky" : "slate";
  return <Badge tone={tone}>{roleLabel(role)}</Badge>;
}
