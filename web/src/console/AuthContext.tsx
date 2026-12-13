import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { apiRequest, getRefreshToken, setAccessToken, setRefreshHandler, setRefreshToken } from "./api";
import type { UserMe } from "./types";

interface LoginResponse {
  access_token: string;
  refresh_token: string;
  user: UserMe;
}

interface AuthValue {
  user: UserMe | null;
  loading: boolean;
  login: (identifier: string, secret: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<boolean>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserMe | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = async (): Promise<boolean> => {
    const refreshToken = getRefreshToken();
    if (!refreshToken) return false;
    try {
      const body = await apiRequest<LoginResponse>("/auth/refresh", {
        method: "POST",
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
      setAccessToken(body.access_token);
      setRefreshToken(body.refresh_token);
      setUser(body.user);
      return true;
    } catch {
      setAccessToken(null);
      setRefreshToken(null);
      setUser(null);
      return false;
    }
  };

  useEffect(() => {
    setRefreshHandler(refresh);
    void refresh().finally(() => setLoading(false));
  }, []);

  const login = async (identifier: string, secret: string) => {
    const body = await apiRequest<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ identifier, secret }),
    });
    setAccessToken(body.access_token);
    setRefreshToken(body.refresh_token);
    setUser(body.user);
  };

  const logout = async () => {
    const refreshToken = getRefreshToken();
    try {
      await apiRequest<void>("/auth/logout", {
        method: "POST",
        body: JSON.stringify({ refresh_token: refreshToken }),
      });
    } finally {
      setAccessToken(null);
      setRefreshToken(null);
      setUser(null);
    }
  };

  const value = useMemo(() => ({ user, loading, login, logout, refresh }), [user, loading]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
