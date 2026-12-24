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
  fetchWorkerProfile,
  requestWorkerLogout,
  requestWorkerOtp,
  runWorkerSessionChange,
  WORKER_ACCESS_TOKEN_REFRESHED_EVENT,
  WORKER_SESSION_EXPIRED_EVENT,
  verifyWorkerOtp,
} from "./workerApi";
import {
  clearWorkerPendingLogin,
  clearWorkerSession,
  getWorkerAccessToken,
  getWorkerLoginRequestId,
  getWorkerOtpRequestedAt,
  getWorkerPendingPhone,
  setWorkerAccessToken,
  setWorkerLoginRequestId,
  setWorkerOtpRequestedAt,
  setWorkerPendingPhone,
} from "./workerSession";
import { normalizeWorkerPhone } from "./workerStatus";

const WorkerAuthContext = createContext(null);
export const WORKER_OTP_RESEND_COOLDOWN_SECONDS = 60;

export function WorkerAuthProvider({ children }) {
  const initialToken = getWorkerAccessToken();
  const tokenRef = useRef(initialToken);
  const [hasSession, setHasSession] = useState(Boolean(initialToken));
  const [worker, setWorker] = useState(null);
  const [loading, setLoading] = useState(Boolean(initialToken));
  const [profileError, setProfileError] = useState(null);
  const [loginNotice, setLoginNotice] = useState("");
  const [pendingPhone, setPendingPhoneState] = useState(
    getWorkerPendingPhone()
  );
  const [pendingLoginRequestId, setPendingLoginRequestId] = useState(
    getWorkerLoginRequestId()
  );
  const [whatsappLink, setWhatsappLink] = useState("");
  const [otpRequestedAt, setOtpRequestedAt] = useState(
    getWorkerOtpRequestedAt()
  );
  const profileRequestId = useRef(0);

  const clearWorkerAuthState = useCallback((notice = "") => {
    profileRequestId.current += 1;
    tokenRef.current = null;
    clearWorkerSession();
    setHasSession(false);
    setWorker(null);
    setLoading(false);
    setProfileError(null);
    setPendingPhoneState("");
    setPendingLoginRequestId("");
    setWhatsappLink("");
    setOtpRequestedAt(0);
    setLoginNotice(typeof notice === "string" ? notice : "");
  }, []);

  const logout = useCallback(
    (notice = "") => {
      const loginNotice = typeof notice === "string" ? notice : "";
      clearWorkerAuthState(loginNotice);
      return runWorkerSessionChange(async (isCurrent) => {
        try {
          const response = await requestWorkerLogout();
          if (!isCurrent()) return;
          return response;
        } catch (error) {
          if (isCurrent()) {
            setLoginNotice(
              `${loginNotice ? `${loginNotice} ` : ""}Signed out locally, but server logout could not be completed.`
            );
          }
          return error;
        }
      });
    },
    [clearWorkerAuthState]
  );

  useEffect(() => {
    const handleRefreshedToken = (event) => {
      const refreshedToken = event.detail?.accessToken;
      if (!refreshedToken) return;
      tokenRef.current = refreshedToken;
      setWorkerAccessToken(refreshedToken);
      setHasSession(true);
    };
    const handleExpiredSession = () =>
      clearWorkerAuthState("Your Worker session expired. Sign in again.");

    window.addEventListener(
      WORKER_ACCESS_TOKEN_REFRESHED_EVENT,
      handleRefreshedToken
    );
    window.addEventListener(
      WORKER_SESSION_EXPIRED_EVENT,
      handleExpiredSession
    );
    return () => {
      window.removeEventListener(
        WORKER_ACCESS_TOKEN_REFRESHED_EVENT,
        handleRefreshedToken
      );
      window.removeEventListener(
        WORKER_SESSION_EXPIRED_EVENT,
        handleExpiredSession
      );
    };
  }, [clearWorkerAuthState]);

  const refreshWorker = useCallback(async () => {
    const requestId = ++profileRequestId.current;
    const requestToken = tokenRef.current;
    if (!requestToken) {
      throw new Error("No active Worker session");
    }

    setLoading(true);
    setProfileError(null);
    try {
      const profile = await fetchWorkerProfile();
      if (profileRequestId.current !== requestId) return null;
      setWorker(profile);
      return profile;
    } catch (error) {
      const isCurrent = profileRequestId.current === requestId;
      if (isCurrent && error.status === 401) {
        logout("Your Worker session expired. Sign in again.");
      } else if (isCurrent) {
        setProfileError(error);
      }
      throw error;
    } finally {
      if (profileRequestId.current === requestId) setLoading(false);
    }
  }, [logout]);

  useEffect(() => {
    if (tokenRef.current) {
      refreshWorker().catch(() => {});
    }
  }, [refreshWorker]);

  const requestOtp = useCallback(async (phoneNumber) => {
    const normalizedPhone = normalizeWorkerPhone(phoneNumber);
    if (!normalizedPhone) {
      throw new Error("Enter a valid international phone number.");
    }
    const response = await requestWorkerOtp(normalizedPhone);
    if (
      typeof response?.login_request_id !== "string" ||
      !response.login_request_id ||
      typeof response?.whatsapp_link !== "string" ||
      !response.whatsapp_link
    ) {
      throw new Error("Worker login request response was incomplete.");
    }

    const requestedAt = Date.now();
    setWorkerLoginRequestId(response.login_request_id);
    setWorkerPendingPhone(normalizedPhone);
    setWorkerOtpRequestedAt(requestedAt);
    setPendingPhoneState(normalizedPhone);
    setPendingLoginRequestId(response.login_request_id);
    setWhatsappLink(response.whatsapp_link);
    setOtpRequestedAt(requestedAt);
    setLoginNotice(
      "Your login request is ready. Confirm it in WhatsApp, then return here to enter your OTP."
    );
    return response;
  }, []);

  const verifyOtp = useCallback(
    async (otp) => {
      if (!pendingPhone || !pendingLoginRequestId) {
        throw new Error("Request an OTP before verifying it.");
      }
      if (!/^\d{6}$/.test(otp)) {
        throw new Error("Enter the six-digit OTP.");
      }
      await runWorkerSessionChange(async (isCurrent) => {
        const response = await verifyWorkerOtp(
          pendingPhone,
          otp,
          pendingLoginRequestId
        );
        if (!isCurrent()) {
          throw new Error("Worker login was superseded by a newer session");
        }
        if (typeof response?.access_token !== "string") {
          throw new Error("Unable to sign in. Request a new OTP.");
        }

        profileRequestId.current += 1;
        tokenRef.current = response.access_token;
        setWorkerAccessToken(response.access_token);
        clearWorkerPendingLogin();
        setHasSession(true);
        setWorker(null);
        setPendingPhoneState("");
        setPendingLoginRequestId("");
        setWhatsappLink("");
        setOtpRequestedAt(0);
        setLoginNotice("");
      });
      return refreshWorker();
    },
    [pendingLoginRequestId, pendingPhone, refreshWorker]
  );

  const clearLoginNotice = useCallback(() => setLoginNotice(""), []);

  const value = useMemo(
    () => ({
      worker,
      loading,
      hasSession,
      profileError,
      loginNotice,
      pendingPhone,
      pendingLoginRequestId,
      whatsappLink,
      otpRequestedAt,
      requestOtp,
      verifyOtp,
      refreshWorker,
      logout,
      clearLoginNotice,
    }),
    [
      worker,
      loading,
      hasSession,
      profileError,
      loginNotice,
      pendingPhone,
      pendingLoginRequestId,
      whatsappLink,
      otpRequestedAt,
      requestOtp,
      verifyOtp,
      refreshWorker,
      logout,
      clearLoginNotice,
    ]
  );

  return (
    <WorkerAuthContext.Provider value={value}>
      {children}
    </WorkerAuthContext.Provider>
  );
}

export function useWorkerAuth() {
  const context = useContext(WorkerAuthContext);
  if (!context) {
    throw new Error("useWorkerAuth must be used within WorkerAuthProvider");
  }
  return context;
}
