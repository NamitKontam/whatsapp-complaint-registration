const WORKER_TOKEN_KEY = "worker_access_token";
const WORKER_PENDING_PHONE_KEY = "worker_pending_phone";
const WORKER_LOGIN_REQUEST_ID_KEY = "worker_login_request_id";
const WORKER_OTP_REQUESTED_AT_KEY = "worker_otp_requested_at";

function getSessionStorage() {
  return typeof window === "undefined" ? null : window.sessionStorage;
}

export function getWorkerAccessToken() {
  return getSessionStorage()?.getItem(WORKER_TOKEN_KEY) || null;
}

export function setWorkerAccessToken(token) {
  getSessionStorage()?.setItem(WORKER_TOKEN_KEY, token);
}

export function getWorkerPendingPhone() {
  return getSessionStorage()?.getItem(WORKER_PENDING_PHONE_KEY) || "";
}

export function setWorkerPendingPhone(phoneNumber) {
  getSessionStorage()?.setItem(WORKER_PENDING_PHONE_KEY, phoneNumber);
}

export function getWorkerLoginRequestId() {
  return getSessionStorage()?.getItem(WORKER_LOGIN_REQUEST_ID_KEY) || "";
}

export function setWorkerLoginRequestId(loginRequestId) {
  getSessionStorage()?.setItem(WORKER_LOGIN_REQUEST_ID_KEY, loginRequestId);
}

export function getWorkerOtpRequestedAt() {
  const value = getSessionStorage()?.getItem(WORKER_OTP_REQUESTED_AT_KEY);
  const timestamp = Number(value);
  return Number.isFinite(timestamp) ? timestamp : 0;
}

export function setWorkerOtpRequestedAt(timestamp) {
  getSessionStorage()?.setItem(
    WORKER_OTP_REQUESTED_AT_KEY,
    String(timestamp)
  );
}

export function clearWorkerPendingLogin() {
  const storage = getSessionStorage();
  storage?.removeItem(WORKER_PENDING_PHONE_KEY);
  storage?.removeItem(WORKER_LOGIN_REQUEST_ID_KEY);
  storage?.removeItem(WORKER_OTP_REQUESTED_AT_KEY);
}

export function clearWorkerSession() {
  getSessionStorage()?.removeItem(WORKER_TOKEN_KEY);
  clearWorkerPendingLogin();
}
