"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api, ApiError, setUnauthorizedHandler } from "@/lib/api";
import {
  clearStoredSession,
  getStoredToken,
  getStoredUser,
  mergeUserWithContext,
  setStoredToken,
  setStoredUser,
} from "@/lib/auth-storage";
import type { User } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

interface AuthContextValue {
  user: User | null;
  token: string | null;
  status: AuthStatus;
  login: (username: string, password: string) => Promise<User>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

interface AuthState {
  user: User | null;
  token: string | null;
  status: AuthStatus;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<AuthState>({
    user: null,
    token: null,
    status: "loading",
  });

  useEffect(() => {
    let cancelled = false;

    const bootstrap = async () => {
      await Promise.resolve();
      if (cancelled) return;

      const storedToken = getStoredToken();
      const storedUser = getStoredUser();
      if (!storedToken) {
        setState({ user: null, token: null, status: "unauthenticated" });
        return;
      }

      try {
        const me = await api.me(storedToken);
        if (cancelled) return;
        const user = mergeUserWithContext(storedUser, me);
        setStoredUser(user);
        setState({ user, token: storedToken, status: "authenticated" });
      } catch (error) {
        if (cancelled) return;
        if (error instanceof ApiError && error.isUnauthorized) {
          clearStoredSession();
          setState({ user: null, token: null, status: "unauthenticated" });
        } else if (storedUser) {
          // Backend temporarily unreachable: keep the stored session so the
          // user can see error banners instead of being logged out.
          setState({ user: storedUser, token: storedToken, status: "authenticated" });
        } else {
          setState({ user: null, token: null, status: "unauthenticated" });
        }
      }
    };

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setState({ user: null, token: null, status: "unauthenticated" });
      if (pathname !== "/login") {
        router.replace("/login");
      }
    });
    return () => setUnauthorizedHandler(null);
  }, [pathname, router]);

  const login = useCallback(async (username: string, password: string): Promise<User> => {
    const response = await api.login(username, password);
    setStoredToken(response.access_token);
    setStoredUser(response.user);
    setState({
      user: response.user,
      token: response.access_token,
      status: "authenticated",
    });
    return response.user;
  }, []);

  const logout = useCallback(() => {
    clearStoredSession();
    setState({ user: null, token: null, status: "unauthenticated" });
    if (pathname !== "/login") {
      router.replace("/login");
    }
  }, [pathname, router]);

  const value = useMemo<AuthContextValue>(
    () => ({
      user: state.user,
      token: state.token,
      status: state.status,
      login,
      logout,
    }),
    [state.user, state.token, state.status, login, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
