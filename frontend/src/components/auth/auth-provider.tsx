"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  type AuthUser, type AuthenticatedLogin, type MfaMethod, cancelMfaRequest,
  clearInMemoryCsrfToken, fetchCurrentUser, loginRequest, logoutRequest,
  setInMemoryCsrfToken, verifyMfaRequest,
} from "@/lib/api";

type Phase = "anonymous" | "authenticating" | "mfa_required" | "authenticated";
type State =
  | { phase: "anonymous" | "authenticating"; user: null }
  | { phase: "mfa_required"; user: null; expiresAt: number }
  | { phase: "authenticated"; user: AuthUser };

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  phase: Phase;
  challengeExpiresAt: number | null;
  login: (email: string, password: string) => Promise<void>;
  verifyMfa: (method: MfaMethod, code: string) => Promise<void>;
  cancelMfa: () => Promise<void>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);
const PUBLIC_ROUTES = new Set([
  "/login", "/login/mfa", "/register", "/verify-email", "/verification-sent",
  "/forgot-password", "/reset-password",
]);
const anonymous: State = { phase: "anonymous", user: null };

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<State>(anonymous);
  const [loading, setLoading] = useState(true);
  const sequence = useRef(0);
  const router = useRouter();
  const pathname = usePathname();

  const refreshSession = useCallback(async () => {
    const request = ++sequence.current;
    try {
      const user = await fetchCurrentUser();
      if (request === sequence.current) setState({ phase: "authenticated", user });
    } catch {
      if (request === sequence.current) {
        clearInMemoryCsrfToken();
        setState((current) => current.phase === "mfa_required" ? current : anonymous);
      }
    } finally {
      if (request === sequence.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void Promise.resolve().then(() => {
      if (active) return refreshSession();
    });
    return () => { active = false; };
  }, [refreshSession]);

  useEffect(() => {
    if (!loading && !state.user && !PUBLIC_ROUTES.has(pathname)) {
      router.replace(state.phase === "mfa_required" ? "/login/mfa" : "/login");
    }
  }, [loading, state, pathname, router]);

  const completeLogin = useCallback((result: AuthenticatedLogin) => {
    setInMemoryCsrfToken(result.csrf_token);
    setState({ phase: "authenticated", user: result.user });
    router.replace("/");
  }, [router]);

  const login = useCallback(async (email: string, password: string) => {
    const request = ++sequence.current;
    setState({ phase: "authenticating", user: null });
    try {
      const result = await loginRequest(email, password);
      if (request !== sequence.current) return;
      if ("status" in result) {
        clearInMemoryCsrfToken();
        setState({ phase: "mfa_required", user: null, expiresAt: Date.now() + result.expires_in * 1000 });
        router.replace("/login/mfa");
      } else {
        completeLogin(result);
      }
    } catch (error) {
      if (request === sequence.current) setState(anonymous);
      throw error;
    } finally {
      if (request === sequence.current) setLoading(false);
    }
  }, [completeLogin, router]);

  const verifyMfa = useCallback(async (method: MfaMethod, code: string) => {
    const request = ++sequence.current;
    const result = await verifyMfaRequest(method, code);
    if (request === sequence.current) completeLogin(result);
  }, [completeLogin]);

  const cancelMfa = useCallback(async () => {
    ++sequence.current;
    await cancelMfaRequest();
    setState(anonymous);
    router.replace("/login");
  }, [router]);

  const logout = useCallback(async () => {
    ++sequence.current;
    try {
      if (state.phase === "mfa_required") await cancelMfaRequest();
      else await logoutRequest();
    } finally {
      setState(anonymous);
      setLoading(false);
      router.replace("/login");
    }
  }, [router, state.phase]);

  return <AuthContext.Provider value={{
    user: state.user, loading, phase: state.phase, login, verifyMfa, cancelMfa, logout, refreshSession,
    challengeExpiresAt: state.phase === "mfa_required" ? state.expiresAt : null,
  }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
