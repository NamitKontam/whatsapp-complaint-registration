import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  updateCurrentAdminProfile as updateCurrentAdminProfileApi,
} from "../services/adminApi";
import { requestAdminProfile } from "../services/adminProfile";
import { buildApiUrl } from "../apiBase.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => localStorage.getItem("admin_token"));
  const [admin, setAdmin] = useState(null);
  const [loading, setLoading] = useState(Boolean(token));
  const [profileError, setProfileError] = useState(null);
  const [loginNotice, setLoginNotice] = useState("");
  const tokenRef = useRef(token);
  const sessionVersionRef = useRef(0);
  const profileRequestIdRef = useRef(0);
  const profileUpdateRequestIdRef = useRef(0);
  const isMountedRef = useRef(false);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      sessionVersionRef.current += 1;
      profileRequestIdRef.current += 1;
      profileUpdateRequestIdRef.current += 1;
    };
  }, []);

  const logout = useCallback((notice = "") => {
    const loginNotification = typeof notice === "string" ? notice : "";
    sessionVersionRef.current += 1;
    profileRequestIdRef.current += 1;
    profileUpdateRequestIdRef.current += 1;
    tokenRef.current = null;
    localStorage.removeItem("admin_token");
    if (isMountedRef.current) {
      setToken(null);
      setAdmin(null);
      setLoading(false);
      setProfileError(null);
      setLoginNotice(loginNotification);
    }
  }, []);

  const refreshAdmin = useCallback(async () => {
    const requestToken = tokenRef.current;
    if (!requestToken) {
      throw new Error("No active admin session");
    }

    const sessionVersion = sessionVersionRef.current;
    const requestId = ++profileRequestIdRef.current;
    const isCurrent = () =>
      isMountedRef.current &&
      sessionVersionRef.current === sessionVersion &&
      profileRequestIdRef.current === requestId &&
      tokenRef.current === requestToken;

    if (isMountedRef.current) {
      setLoading(true);
      setProfileError(null);
    }

    try {
      return await requestAdminProfile(requestToken, {
        isCurrent,
        onProfile: (profile) => {
          if (!isCurrent()) return;
          setAdmin(profile);
          setProfileError(null);
        },
        onUnauthorized: () => {
          if (isCurrent()) logout();
        },
      });
    } catch (error) {
      if (isCurrent() && error.status !== 401) {
        setProfileError(error);
      }
      throw error;
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    if (!token) {
      if (isMountedRef.current) {
        setAdmin(null);
        setLoading(false);
        setProfileError(null);
      }
      return;
    }

    refreshAdmin().catch(() => {});
  }, [token, refreshAdmin]);

  const login = useCallback(async (email, password) => {
    if (isMountedRef.current) setLoginNotice("");
    const res = await fetch(buildApiUrl("/api/admin/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "Invalid email or password");
    }
    const data = await res.json();
    if (!isMountedRef.current) return;
    localStorage.setItem("admin_token", data.access_token);
    tokenRef.current = data.access_token;
    sessionVersionRef.current += 1;
    profileRequestIdRef.current += 1;
    profileUpdateRequestIdRef.current += 1;
    setAdmin(null);
    setProfileError(null);
    setLoading(true);
    setToken(data.access_token);
  }, []);

  const updateAdminProfile = useCallback(
    async (profile) => {
      const requestToken = tokenRef.current;
      if (!requestToken) {
        throw new Error("No active admin session");
      }

      const sessionVersion = sessionVersionRef.current;
      const requestId = ++profileUpdateRequestIdRef.current;
      const isCurrent = () =>
        isMountedRef.current &&
        sessionVersionRef.current === sessionVersion &&
        profileUpdateRequestIdRef.current === requestId &&
        tokenRef.current === requestToken;

      return saveCurrentAdminProfile({
        token: requestToken,
        profile,
        isCurrent,
        onProfile: (updatedAdmin) => {
          if (!isCurrent()) return;
          profileRequestIdRef.current += 1;
          setAdmin(updatedAdmin);
          setProfileError(null);
        },
        onUnauthorized: () => {
          if (isCurrent()) logout();
        },
      });
    },
    [logout]
  );

  const contextValue = useMemo(
    () => ({
      token,
      admin,
      loading,
      profileError,
      loginNotice,
      login,
      logout,
      refreshAdmin,
      updateAdminProfile,
    }),
    [
      token,
      admin,
      loading,
      profileError,
      loginNotice,
      login,
      logout,
      refreshAdmin,
      updateAdminProfile,
    ]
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

export async function saveCurrentAdminProfile({
  token,
  profile,
  updateProfile = updateCurrentAdminProfileApi,
  isCurrent = () => true,
  onProfile = () => {},
  onUnauthorized = () => {},
}) {
  try {
    const updatedAdmin = await updateProfile(token, profile);
    if (!isCurrent()) {
      throw new Error("Admin session changed while updating profile");
    }
    onProfile(updatedAdmin);
    return updatedAdmin;
  } catch (error) {
    if (error.status === 401 && isCurrent()) onUnauthorized();
    throw error;
  }
}

export function getAuthProfileErrorMessage(error) {
  return error?.message && error.message !== "UNAUTHORIZED"
    ? error.message
    : "Unable to load your admin profile. Please try again.";
}
