"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import {
  getMe,
  logoutUser,
  setOnUnauthorizedHandler,
} from "@/lib/api/client";
import type { UserProfile } from "@/types/api";

interface AuthContextValue {
  user: UserProfile | null;
  loading: boolean;
  sessionExpired: boolean;
  setUser: (user: UserProfile | null) => void;
  refreshUser: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [user, setUserState] = useState<UserProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);

  const setUser = useCallback((nextUser: UserProfile | null) => {
    setUserState(nextUser);
    if (nextUser) setSessionExpired(false);
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      const me = await getMe();
      setUser(me);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, [setUser]);

  useEffect(() => {
    let active = true;
    getMe()
      .then((me) => {
        if (active) {
          setUserState(me);
          setSessionExpired(false);
        }
      })
      .catch(() => {
        if (active) setUserState(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    setOnUnauthorizedHandler(() => {
      setSessionExpired(true);
      setUserState(null);
      router.replace("/login?expired=1");
    });
    return () => setOnUnauthorizedHandler(null);
  }, [router]);

  const logout = useCallback(async () => {
    try {
      await logoutUser();
    } finally {
      setSessionExpired(false);
      setUserState(null);
      router.replace("/login");
    }
  }, [router]);

  return (
    <AuthContext.Provider
      value={{ user, loading, sessionExpired, setUser, refreshUser, logout }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
