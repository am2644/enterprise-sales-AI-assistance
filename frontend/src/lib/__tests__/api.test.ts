import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  api,
  apiFetch,
  ApiError,
  buildQuery,
  DEFAULT_API_BASE_URL,
  getApiBaseUrl,
  parseErrorDetail,
  setUnauthorizedHandler,
} from "@/lib/api";
import {
  clearStoredSession,
  consumeSessionExpiredNotice,
  getStoredToken,
  getStoredUser,
  setStoredToken,
  setStoredUser,
} from "@/lib/auth-storage";
import type { User } from "@/lib/types";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockFetch(response: Response): ReturnType<typeof vi.fn> {
  const fn = vi.fn(async () => response);
  vi.stubGlobal("fetch", fn);
  return fn;
}

const SAMPLE_USER: User = {
  id: 1,
  username: "sales_tehran",
  full_name: "کارشناس فروش تهران",
  role: "sales",
  branch: "تهران",
  is_active: true,
};

describe("getApiBaseUrl", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("falls back to the default localhost URL when the env var is empty", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "");
    expect(getApiBaseUrl()).toBe(DEFAULT_API_BASE_URL);
    expect(DEFAULT_API_BASE_URL).toBe("http://localhost:8000");
  });

  it("uses NEXT_PUBLIC_API_BASE_URL and strips trailing slashes", () => {
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://api.example.com/");
    expect(getApiBaseUrl()).toBe("https://api.example.com");
  });
});

describe("buildQuery", () => {
  it("skips null, undefined and empty values and encodes the rest", () => {
    expect(
      buildQuery({
        status: "timeout",
        limit: 10,
        offset: 0,
        conversation_id: null,
        missing: undefined,
        empty: "",
        flag: false,
        query: "a b",
      }),
    ).toBe("?status=timeout&limit=10&offset=0&flag=false&query=a+b");
  });

  it("returns an empty string when no params are set", () => {
    expect(buildQuery({ a: null, b: undefined, c: "" })).toBe("");
  });
});

describe("parseErrorDetail", () => {
  it("parses FastAPI string details", () => {
    expect(parseErrorDetail({ detail: "Access denied" })).toBe("Access denied");
  });

  it("parses structured detail objects with a message", () => {
    expect(
      parseErrorDetail({
        detail: { code: "invalid_instruction_update", message: "Provided fields cannot be null" },
      }),
    ).toBe("Provided fields cannot be null");
  });

  it("parses validation error arrays", () => {
    expect(
      parseErrorDetail({
        detail: [
          { loc: ["body", "title"], msg: "Field required" },
          { loc: ["body", "priority"], msg: "Input should be a valid integer" },
        ],
      }),
    ).toBe("title: Field required؛ priority: Input should be a valid integer");
  });

  it("returns null for unknown payloads", () => {
    expect(parseErrorDetail(null)).toBeNull();
    expect(parseErrorDetail({})).toBeNull();
    expect(parseErrorDetail("   ")).toBeNull();
  });
});

describe("apiFetch", () => {
  beforeEach(() => {
    localStorage.clear();
    setUnauthorizedHandler(null);
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://api.local:8000/");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    clearStoredSession();
    setUnauthorizedHandler(null);
  });

  it("builds the full URL and attaches the stored bearer token", async () => {
    setStoredToken("tok-abc");
    const fetchMock = mockFetch(jsonResponse({ user_id: 1, username: "sales_tehran" }));

    await apiFetch("/api/v1/auth/me");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://api.local:8000/api/v1/auth/me");
    const headers = new Headers(init.headers);
    expect(headers.get("Authorization")).toBe("Bearer tok-abc");
    expect(headers.get("Accept")).toBe("application/json");
    expect(init.cache).toBe("no-store");
  });

  it("serializes JSON bodies and method for chat requests", async () => {
    setStoredToken("tok-abc");
    const fetchMock = mockFetch(
      jsonResponse({
        conversation_id: "c1",
        reply: "تست",
        trace_id: 1,
        status: "ok",
        latency_ms: 10,
        token_usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
        tool_calls: [],
        retrieved_docs: [],
        applied_instruction_ids: [],
      }),
    );

    await api.chat("سلام", null);

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://api.local:8000/api/v1/chat");
    expect(init.method).toBe("POST");
    const headers = new Headers(init.headers);
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(headers.get("Authorization")).toBe("Bearer tok-abc");
    expect(JSON.parse(String(init.body))).toEqual({
      message: "سلام",
      conversation_id: null,
    });
  });

  it("never sends Authorization on login even if a token is stored", async () => {
    setStoredToken("stale-token");
    const fetchMock = mockFetch(
      jsonResponse({
        access_token: "new-token",
        token_type: "bearer",
        expires_in: 3600,
        user: SAMPLE_USER,
      }),
    );

    const result = await api.login("sales_tehran", "TehranSales@123");

    expect(result.access_token).toBe("new-token");
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://api.local:8000/api/v1/auth/login");
    const headers = new Headers(init.headers);
    expect(headers.get("Authorization")).toBeNull();
    expect(JSON.parse(String(init.body))).toEqual({
      username: "sales_tehran",
      password: "TehranSales@123",
    });
  });

  it("serializes trace query parameters", async () => {
    setStoredToken("tok");
    const fetchMock = mockFetch(
      jsonResponse({ items: [], count: 0, total: 0, limit: 10, offset: 5 }),
    );

    await api.listTraces({ status: "timeout", limit: 10, offset: 5 });

    const [url] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe(
      "http://api.local:8000/api/v1/traces?status=timeout&limit=10&offset=5",
    );
  });

  it("clears the session and notifies the handler on 401 with an attached token", async () => {
    setStoredToken("expired-token");
    setStoredUser(SAMPLE_USER);
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    mockFetch(jsonResponse({ detail: "Invalid or expired token" }, 401));

    await expect(api.me()).rejects.toMatchObject({
      status: 401,
      detail: "Invalid or expired token",
    });

    expect(getStoredToken()).toBeNull();
    expect(getStoredUser()).toBeNull();
    expect(handler).toHaveBeenCalledTimes(1);
    expect(consumeSessionExpiredNotice()).toBe(true);
    expect(consumeSessionExpiredNotice()).toBe(false);
  });

  it("does not clear the session or notify on a failed login (no token attached)", async () => {
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    mockFetch(jsonResponse({ detail: "Invalid username or password" }, 401));

    await expect(api.login("wrong", "creds")).rejects.toMatchObject({
      status: 401,
      detail: "Invalid username or password",
    });

    expect(handler).not.toHaveBeenCalled();
    expect(consumeSessionExpiredNotice()).toBe(false);
  });

  it("maps structured 422 error payloads to ApiError detail", async () => {
    setStoredToken("tok");
    mockFetch(
      jsonResponse(
        {
          code: "invalid_instruction_update",
          detail: {
            code: "invalid_instruction_update",
            message: "Provided fields cannot be null",
          },
        },
        422,
      ),
    );

    await expect(api.updateInstruction(3, { title: "x" })).rejects.toMatchObject({
      status: 422,
      detail: "Provided fields cannot be null",
    });
  });

  it("wraps network failures in a status-0 ApiError", async () => {
    setStoredToken("tok");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );

    const error = await apiFetch("/api/v1/proformas").catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(0);
    expect((error as ApiError).isNetworkError).toBe(true);
    expect((error as ApiError).detail).toContain("امکان اتصال");
  });

  it("uses a Persian fallback message when the error body is empty", async () => {
    setStoredToken("tok");
    mockFetch(new Response(null, { status: 500 }));

    const error = await apiFetch("/api/v1/proformas").catch((err: unknown) => err);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    expect((error as ApiError).detail).toContain("خطای داخلی سرور");
  });

  it("returns undefined for 204 responses", async () => {
    setStoredToken("tok");
    mockFetch(new Response(null, { status: 204 }));

    await expect(
      apiFetch<void>("/api/v1/proformas/1", { method: "DELETE" }),
    ).resolves.toBeUndefined();
  });
});
