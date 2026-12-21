import { beforeEach, describe, expect, it } from "vitest";

import {
  clearStoredSession,
  consumeSessionExpiredNotice,
  getStoredToken,
  getStoredUser,
  markSessionExpired,
  mergeUserWithContext,
  setStoredToken,
  setStoredUser,
  TOKEN_STORAGE_KEY,
  USER_STORAGE_KEY,
} from "@/lib/auth-storage";
import type { User } from "@/lib/types";

const STORED_USER: User = {
  id: 1,
  username: "sales_tehran",
  full_name: "کارشناس فروش تهران",
  role: "sales",
  branch: "تهران",
  is_active: true,
};

describe("auth storage", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("persists and clears the token under the dedicated key", () => {
    expect(getStoredToken()).toBeNull();
    setStoredToken("jwt-token");
    expect(localStorage.getItem(TOKEN_STORAGE_KEY)).toBe("jwt-token");
    expect(getStoredToken()).toBe("jwt-token");
    setStoredToken(null);
    expect(getStoredToken()).toBeNull();
  });

  it("persists and parses the stored user", () => {
    setStoredUser(STORED_USER);
    expect(JSON.parse(localStorage.getItem(USER_STORAGE_KEY) ?? "null")).toEqual(STORED_USER);
    expect(getStoredUser()).toEqual(STORED_USER);
    setStoredUser(null);
    expect(getStoredUser()).toBeNull();
  });

  it("returns null for corrupted user payloads", () => {
    localStorage.setItem(USER_STORAGE_KEY, "{not-json");
    expect(getStoredUser()).toBeNull();
  });

  it("clears token and user together", () => {
    setStoredToken("t");
    setStoredUser(STORED_USER);
    clearStoredSession();
    expect(getStoredToken()).toBeNull();
    expect(getStoredUser()).toBeNull();
  });

  it("records a one-shot expired session notice", () => {
    expect(consumeSessionExpiredNotice()).toBe(false);
    markSessionExpired();
    expect(consumeSessionExpiredNotice()).toBe(true);
    expect(consumeSessionExpiredNotice()).toBe(false);
  });
});

describe("mergeUserWithContext", () => {
  it("keeps the stored full name while refreshing role and branch from /auth/me", () => {
    const merged = mergeUserWithContext(STORED_USER, {
      user_id: 1,
      username: "sales_tehran",
      role: "analyst",
      branch: "اصفهان",
    });
    expect(merged).toEqual({
      id: 1,
      username: "sales_tehran",
      full_name: "کارشناس فروش تهران",
      role: "analyst",
      branch: "اصفهان",
      is_active: true,
    });
  });

  it("rebuilds the user from the demo catalogue when nothing is stored", () => {
    const merged = mergeUserWithContext(null, {
      user_id: 3,
      username: "sales_isfahan",
      role: "sales",
      branch: "اصفهان",
    });
    expect(merged.full_name).toBe("کارشناس فروش اصفهان");
    expect(merged.id).toBe(3);
  });

  it("falls back to the username for unknown users", () => {
    const merged = mergeUserWithContext(null, {
      user_id: 9,
      username: "mystery_user",
      role: "analyst",
      branch: "تهران",
    });
    expect(merged.full_name).toBe("mystery_user");
  });
});
