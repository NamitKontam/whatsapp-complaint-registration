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
  requestWorkerOtp,
  verifyWorkerOtp,
} from "./workerApi";
import {
  clearWorkerSession,
  getWorkerAccessToken,
  getWorkerOtpRequestedAt,
  getWorkerPendingPhone,
  setWorkerAccessToken,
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
  const [otpRequestedAt, setOtpRequestedAt] = useState(
    getWorkerOtpRequestedAt()
  );
  const profileRequestId = useRef(0);

  const logout = useCallback((notice = "") => {
    profileRequestId.current += 1;
    tokenRef.current = null;
    clearWorkerSession();
    setHasSession(false);
    setWorker(null);
    setLoading(false);
    setProfileError(null);
    setPendingPhoneState("");
    setOtpRequestedAt(0);
    setLoginNotice(typeof notice === "string" ? notice : "");
  }, []);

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
      if (
        profileRequestId.current !== requestId ||
        tokenRef.current !== requestToken
      ) {
        return null;
      }
      setWorker(profile);
      return profile;
    } catch (error) {
      const isCurrent =
        profileRequestId.current === requestId &&
        tokenRef.current === requestToken;
      if (isCurrent && error.status === 401) {
        logout("Your Worker session expired. Sign in again.");
      } else if (isCurrent) {
        setProfileError(error);
      }
      throw error;
    } finally {
      if (
        profileRequestId.current === requestId &&
        tokenRef.current === requestToken
      ) {
        setLoading(false);
      }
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
    await requestWorkerOtp(normalizedPhone);
    const requestedAt = Date.now();
    setWorkerPendingPhone(normalizedPhone);
    setWorkerOtpRequestedAt(requestedAt);
    setPendingPhoneState(normalizedPhone);
    setOtpRequestedAt(requestedAt);
    setLoginNotice(
      "Your request was submitted. If this number is linked to an active Worker account, an OTP will be sent."
    );
    return normalizedPhone;
  }, []);

  const verifyOtp = useCallback(
    async (otp) => {
      if (!pendingPhone) {
        throw new Error("Request an OTP before verifying it.");
      }
      if (!/^\d{6}$/.test(otp)) {
        throw new Error("Enter the six-digit OTP.");
      }
      const response = await verifyWorkerOtp(pendingPhone, otp);
      if (typeof response?.access_token !== "string") {
        throw new Error("Unable to sign in. Request a new OTP.");
      }

      profileRequestId.current += 1;
      tokenRef.current = response.access_token;
      setWorkerAccessToken(response.access_token);
      setHasSession(true);
      setWorker(null);
      setLoginNotice("");
      return refreshWorker();
    },
    [pendingPhone, refreshWorker]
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
