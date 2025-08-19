import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { ApiClient } from "./api";

type AuthState = {
  accessToken: string | null;
  user: { id: string; email: string; username: string; is_staff?: boolean } | null;
};

type AuthContextValue = AuthState & {
  api: ApiClient;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
  register: (email: string, username: string, password: string) => Promise<void>;
  refreshMe: () => Promise<void>;
};

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export const AuthProvider = ({ children }: { children: React.ReactNode }) => {
  const [accessToken, setAccessToken] = useState<string | null>(() => localStorage.getItem("accessToken"));
  const [user, setUser] = useState<AuthState["user"]>(null);

  const api = useMemo(() => new ApiClient(() => accessToken), [accessToken]);

  const refreshMe = useCallback(async () => {
    if (!accessToken) {
      setUser(null);
      return;
    }
    try {
      const me = await api.me();
      setUser(me);
    } catch (e) {
      // token invalid
      setAccessToken(null);
      localStorage.removeItem("accessToken");
      setUser(null);
    }
  }, [accessToken, api]);

  useEffect(() => {
    refreshMe();
  }, [refreshMe]);

  const login = useCallback(async (email: string, password: string) => {
    const tokens = await api.login(email, password);
    setAccessToken(tokens.access);
    localStorage.setItem("accessToken", tokens.access);
    await refreshMe();
  }, [api, refreshMe]);

  const register = useCallback(async (email: string, username: string, password: string) => {
    await api.register(email, username, password);
    await login(email, password);
  }, [api, login]);

  const logout = useCallback(() => {
    setAccessToken(null);
    localStorage.removeItem("accessToken");
    setUser(null);
  }, []);

  const value: AuthContextValue = {
    accessToken,
    user,
    api,
    login,
    register,
    logout,
    refreshMe,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
};


