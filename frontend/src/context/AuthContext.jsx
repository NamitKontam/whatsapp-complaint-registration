import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { requestAdminProfile } from "../services/adminProfile";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem("admin_token"));
  const [admin, setAdmin] = useState(null);
  const [loading, setLoading] = useState(Boolean(token));
  const tokenRef = useRef(token);
  const sessionVersionRef = useRef(0);
  const profileRequestIdRef = useRef(0);

  const logout = useCallback(() => {
    sessionVersionRef.current += 1;
    profileRequestIdRef.current += 1;
    tokenRef.current = null;
    localStorage.removeItem("admin_token");
    setToken(null);
    setAdmin(null);
    setLoading(false);
  }, []);

  const refreshAdmin = useCallback(async () => {
    const requestToken = tokenRef.current;
    if (!requestToken) {
      throw new Error("No active admin session");
    }

    const sessionVersion = sessionVersionRef.current;
    const requestId = ++profileRequestIdRef.current;
    const isCurrent = () =>
      sessionVersionRef.current === sessionVersion &&
      profileRequestIdRef.current === requestId &&
      tokenRef.current === requestToken;

    return requestAdminProfile(requestToken, {
      isCurrent,
      onProfile: setAdmin,
      onUnauthorized: () => {
        if (
          sessionVersionRef.current === sessionVersion &&
          tokenRef.current === requestToken
        ) {
          logout();
        }
      },
    });
  }, [logout]);

  useEffect(() => {
    if (!token) {
      setAdmin(null);
      setLoading(false);
      return;
    }

    let active = true;
    setLoading(true);
    refreshAdmin()
      .catch(() => {
        // A failed profile refresh only invalidates the session on confirmed 401.
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [token, refreshAdmin]);

  const login = useCallback(async (email, password) => {
    const res = await fetch("/api/admin/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Invalid email or password");
    }
    const data = await res.json();
    localStorage.setItem("admin_token", data.access_token);
    tokenRef.current = data.access_token;
    sessionVersionRef.current += 1;
    profileRequestIdRef.current += 1;
    setAdmin(null);
    setLoading(true);
    setToken(data.access_token);
  }, []);

  const contextValue = useMemo(
    () => ({ token, admin, loading, login, logout, refreshAdmin }),
    [token, admin, loading, login, logout, refreshAdmin]
  );

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
