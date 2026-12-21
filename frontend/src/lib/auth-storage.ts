import { DEMO_USERS } from "./demo-users";
import type { User, UserContext } from "./types";

export const TOKEN_STORAGE_KEY = "ham.auth.token";
export const USER_STORAGE_KEY = "ham.auth.user";
export const EXPIRED_NOTICE_KEY = "ham.auth.expired_notice";

interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const memoryStore = new Map<string, string>();

const memoryStorage: StorageLike = {
  getItem: (key) => memoryStore.get(key) ?? null,
  setItem: (key, value) => {
    memoryStore.set(key, value);
  },
  removeItem: (key) => {
    memoryStore.delete(key);
  },
};

function resolveStorage(): StorageLike {
  if (typeof window !== "undefined" && window.localStorage) {
    return window.localStorage;
  }
  return memoryStorage;
}

export function getStoredToken(): string | null {
  try {
    return resolveStorage().getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) {
      resolveStorage().setItem(TOKEN_STORAGE_KEY, token);
    } else {
      resolveStorage().removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // storage can be unavailable in private browsing; memory fallback still works
  }
}

export function getStoredUser(): User | null {
  try {
    const raw = resolveStorage().getItem(USER_STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function setStoredUser(user: User | null): void {
  try {
    if (user) {
      resolveStorage().setItem(USER_STORAGE_KEY, JSON.stringify(user));
    } else {
      resolveStorage().removeItem(USER_STORAGE_KEY);
    }
  } catch {
    // ignore storage failures
  }
}

export function clearStoredSession(): void {
  setStoredToken(null);
  setStoredUser(null);
}

export function mergeUserWithContext(stored: User | null, me: UserContext): User {
  if (stored && stored.username === me.username) {
    return {
      ...stored,
      id: me.user_id,
      username: me.username,
      role: me.role,
      branch: me.branch,
      is_active: stored.is_active ?? true,
    };
  }
  const demo = DEMO_USERS.find((item) => item.username === me.username);
  return {
    id: me.user_id,
    username: me.username,
    full_name: demo?.fullName ?? me.username,
    role: me.role,
    branch: me.branch,
    is_active: true,
  };
}

export function markSessionExpired(): void {
  try {
    resolveStorage().setItem(EXPIRED_NOTICE_KEY, "1");
  } catch {
    // ignore
  }
}

export function consumeSessionExpiredNotice(): boolean {
  try {
    const storage = resolveStorage();
    const flagged = storage.getItem(EXPIRED_NOTICE_KEY) === "1";
    storage.removeItem(EXPIRED_NOTICE_KEY);
    return flagged;
  } catch {
    return false;
  }
}
