import {
  clearStoredSession,
  getStoredToken,
  markSessionExpired,
} from "./auth-storage";
import type {
  ChatResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  Instruction,
  InstructionCreate,
  InstructionListResponse,
  InstructionUpdate,
  ProformaListResponse,
  ProformaStatus,
  TokenResponse,
  Trace,
  TraceListResponse,
  TraceStatus,
  UserContext,
} from "./types";

export const DEFAULT_API_BASE_URL = "http://localhost:8000";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly code: string | null;

  constructor(status: number, detail: string, code: string | null = null) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.code = code;
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL;
  const base = (configured && configured.trim()) || DEFAULT_API_BASE_URL;
  return base.replace(/\/+$/, "");
}

type UnauthorizedHandler = () => void;

let unauthorizedHandler: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

export function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export function parseErrorDetail(payload: unknown): string | null {
  if (typeof payload === "string") {
    const trimmed = payload.trim();
    return trimmed || null;
  }
  if (payload === null || typeof payload !== "object") return null;

  const record = payload as Record<string, unknown>;
  if ("detail" in record) {
    const detail = record.detail;
    if (typeof detail === "string" && detail.trim()) return detail.trim();
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const nested = detail as Record<string, unknown>;
      if (typeof nested.message === "string" && nested.message.trim()) {
        return nested.message.trim();
      }
      if (typeof nested.detail === "string" && nested.detail.trim()) {
        return nested.detail.trim();
      }
    }
    if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => {
          if (!item || typeof item !== "object") return null;
          const entry = item as Record<string, unknown>;
          const msg = typeof entry.msg === "string" ? entry.msg : null;
          if (!msg) return null;
          const loc = Array.isArray(entry.loc)
            ? entry.loc.filter((part) => part !== "body").join(".")
            : "";
          return loc ? `${loc}: ${msg}` : msg;
        })
        .filter((part): part is string => Boolean(part));
      if (parts.length > 0) return parts.join("؛ ");
    }
  }
  if (typeof record.message === "string" && record.message.trim()) {
    return record.message.trim();
  }
  return null;
}

export interface ApiFetchOptions extends Omit<RequestInit, "body" | "headers"> {
  body?: unknown;
  headers?: HeadersInit;
  token?: string | null;
}

function statusFallbackMessage(status: number): string {
  if (status === 401) return "نشست شما منقضی شده یا اعتبارنامه نامعتبر است. لطفاً دوباره وارد شوید.";
  if (status === 403) return "شما مجوز دسترسی به این بخش یا این شعبه را ندارید.";
  if (status === 404) return "مورد درخواستی پیدا نشد.";
  if (status === 422) return "داده‌های ارسالی معتبر نیستند.";
  if (status === 429) return "تعداد درخواست‌ها بیش از حد مجاز است. لطفاً کمی بعد دوباره تلاش کنید.";
  if (status >= 500) return "خطای داخلی سرور رخ داد. لطفاً دوباره تلاش کنید.";
  return `خطای غیرمنتظره از سرور (کد ${status}).`;
}

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

async function readErrorPayload(response: Response): Promise<unknown> {
  try {
    const text = await response.text();
    if (!text) return null;
    try {
      return JSON.parse(text) as unknown;
    } catch {
      return text;
    }
  } catch {
    return null;
  }
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const { body, headers: rawHeaders, token: explicitToken, ...init } = options;
  const baseUrl = getApiBaseUrl();
  const url = `${baseUrl}${path.startsWith("/") ? path : `/${path}`}`;

  const headers = new Headers(rawHeaders);
  headers.set("Accept", "application/json");
  if (body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const token = explicitToken !== undefined ? explicitToken : getStoredToken();
  const attachedToken = Boolean(token);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      cache: init.cache ?? "no-store",
    });
  } catch (error) {
    if (isAbortError(error)) throw error;
    throw new ApiError(
      0,
      "امکان اتصال به سرویس برقرار نشد. اتصال شبکه یا وضعیت سرور را بررسی کنید.",
      "network_error",
    );
  }

  if (response.status === 401 && attachedToken) {
    clearStoredSession();
    markSessionExpired();
    unauthorizedHandler?.();
  }

  if (!response.ok) {
    const payload = await readErrorPayload(response);
    const detail = parseErrorDetail(payload) ?? statusFallbackMessage(response.status);
    const code =
      payload && typeof payload === "object" && !Array.isArray(payload) &&
      typeof (payload as Record<string, unknown>).code === "string"
        ? ((payload as Record<string, unknown>).code as string)
        : null;
    throw new ApiError(response.status, detail, code);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  try {
    return (await response.json()) as T;
  } catch {
    return undefined as T;
  }
}

export const api = {
  login(username: string, password: string): Promise<TokenResponse> {
    return apiFetch<TokenResponse>("/api/v1/auth/login", {
      method: "POST",
      body: { username, password },
      token: null,
    });
  },

  me(token?: string): Promise<UserContext> {
    return apiFetch<UserContext>("/api/v1/auth/me", {
      method: "GET",
      token: token ?? undefined,
    });
  },

  listConversations(): Promise<ConversationListResponse> {
    return apiFetch<ConversationListResponse>("/api/v1/conversations");
  },

  getConversation(conversationId: string): Promise<ConversationDetailResponse> {
    return apiFetch<ConversationDetailResponse>(
      `/api/v1/conversations/${encodeURIComponent(conversationId)}`,
    );
  },

  chat(message: string, conversationId?: string | null): Promise<ChatResponse> {
    return apiFetch<ChatResponse>("/api/v1/chat", {
      method: "POST",
      body: { message, conversation_id: conversationId ?? null },
    });
  },

  listTraces(params: {
    conversationId?: string | null;
    status?: TraceStatus | null;
    limit?: number;
    offset?: number;
  } = {}): Promise<TraceListResponse> {
    const query = buildQuery({
      conversation_id: params.conversationId,
      status: params.status,
      limit: params.limit,
      offset: params.offset,
    });
    return apiFetch<TraceListResponse>(`/api/v1/traces${query}`);
  },

  getTrace(traceId: number): Promise<Trace> {
    return apiFetch<Trace>(`/api/v1/traces/${traceId}`);
  },

  listProformas(status?: ProformaStatus | null): Promise<ProformaListResponse> {
    const query = buildQuery({ status });
    return apiFetch<ProformaListResponse>(`/api/v1/proformas${query}`);
  },

  listInstructions(includeInactive = true): Promise<InstructionListResponse> {
    const query = buildQuery({ include_inactive: includeInactive });
    return apiFetch<InstructionListResponse>(`/api/v1/instructions${query}`);
  },

  createInstruction(payload: InstructionCreate): Promise<Instruction> {
    return apiFetch<Instruction>("/api/v1/instructions", {
      method: "POST",
      body: payload,
    });
  },

  updateInstruction(instructionId: number, payload: InstructionUpdate): Promise<Instruction> {
    return apiFetch<Instruction>(`/api/v1/instructions/${instructionId}`, {
      method: "PATCH",
      body: payload,
    });
  },
};
