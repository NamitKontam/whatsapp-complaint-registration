import { getWorkerAccessToken } from "./workerSession.js";
import { fetchApi } from "../apiBase.js";

const WORKER_API_PREFIX = "/api/worker/";

function createRequestError(status) {
  const error = new Error("Worker request failed");
  error.status = status;
  return error;
}

async function workerRequest(
  path,
  { method = "GET", body, signal, authenticated = true } = {}
) {
  if (!path.startsWith(WORKER_API_PREFIX)) {
    throw new Error("Worker API requests must use the Worker API namespace");
  }

  const headers = { Accept: "application/json" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  const token = authenticated ? getWorkerAccessToken() : null;
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetchApi(path, {
    method,
    headers,
    body,
    signal,
  });
  if (!response.ok) {
    throw createRequestError(response.status);
  }
  if (response.status === 204) return null;
  return response.json();
}

function assignmentPath(assignmentId, action = "") {
  const id = encodeURIComponent(String(assignmentId));
  return `${WORKER_API_PREFIX}assignments/${id}${action ? `/${action}` : ""}`;
}

export function requestWorkerOtp(phoneNumber) {
  return workerRequest(`${WORKER_API_PREFIX}auth/request-otp`, {
    method: "POST",
    body: JSON.stringify({ phone_number: phoneNumber }),
    authenticated: false,
  });
}

export function verifyWorkerOtp(phoneNumber, otp, loginRequestId) {
  return workerRequest(`${WORKER_API_PREFIX}auth/verify-otp`, {
    method: "POST",
    body: JSON.stringify({
      phone_number: phoneNumber,
      otp,
      login_request_id: loginRequestId,
    }),
    authenticated: false,
  });
}

export function fetchWorkerProfile() {
  return workerRequest(`${WORKER_API_PREFIX}me`);
}

export function fetchWorkerAssignments({
  page = 1,
  pageSize = 20,
  status,
  isCurrent,
} = {}) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (status) params.set("status", status);
  if (isCurrent !== undefined) {
    params.set("is_current", String(isCurrent));
  }
  return workerRequest(
    `${WORKER_API_PREFIX}assignments?${params.toString()}`
  );
}

export function fetchWorkerAssignment(assignmentId) {
  return workerRequest(assignmentPath(assignmentId));
}

export function acceptWorkerAssignment(assignmentId) {
  return workerRequest(assignmentPath(assignmentId, "accept"), {
    method: "PATCH",
  });
}

export function startWorkerAssignment(assignmentId) {
  return workerRequest(assignmentPath(assignmentId, "start"), {
    method: "PATCH",
  });
}

export function completeWorkerAssignment(assignmentId) {
  return workerRequest(assignmentPath(assignmentId, "complete"), {
    method: "PATCH",
  });
}

export function reportWorkerAssignmentIssue(assignmentId, description) {
  return workerRequest(assignmentPath(assignmentId, "report-issue"), {
    method: "PATCH",
    body: JSON.stringify({ description }),
  });
}

export function getWorkerApiErrorMessage(error, fallback) {
  if (error?.status === 401) {
    return "Your Worker session has expired. Sign in again.";
  }
  if (error?.status === 404) {
    return "This assignment could not be found or is no longer available.";
  }
  if (error?.status === 409) {
    return "This assignment has changed. Refresh it and try again.";
  }
  if (error?.status === 422) {
    return "Check the information and try again.";
  }
  if (error?.status == null) {
    return "Unable to connect. Check your connection and try again.";
  }
  return fallback || "The request could not be completed. Try again.";
}
