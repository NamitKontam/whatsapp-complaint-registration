import {
  clearWorkerSession,
  getWorkerAccessToken,
  setWorkerAccessToken,
} from "./workerSession.js";
import { fetchApi } from "../apiBase.js";

const WORKER_API_PREFIX = "/api/worker/";

export const WORKER_ACCESS_TOKEN_REFRESHED_EVENT =
  "worker-access-token-refreshed";
export const WORKER_SESSION_EXPIRED_EVENT = "worker-session-expired";

let refreshRequest = null;
let workerSessionGeneration = 0;
let sessionChangeTail = null;
let pendingSessionChanges = 0;

function createRequestError(status) {
  const error = new Error("Worker request failed");
  error.status = status;
  return error;
}

function invalidateWorkerRefreshSession() {
  workerSessionGeneration += 1;
  refreshRequest = null;
}

export function runWorkerSessionChange(operation) {
  const refreshToSettle = refreshRequest;
  invalidateWorkerRefreshSession();
  const operationGeneration = workerSessionGeneration;
  const previous = sessionChangeTail;
  let releaseSessionChange;
  const sessionChange = new Promise((resolve) => {
    releaseSessionChange = resolve;
  });
  const queuedSessionChange = previous
    ? previous.then(() => sessionChange)
    : sessionChange;
  sessionChangeTail = queuedSessionChange;
  pendingSessionChanges += 1;

  const result = (async () => {
    if (previous) await previous;
    if (refreshToSettle) {
      try {
        await refreshToSettle;
      } catch {
        // A failed refresh must not prevent the requested login or logout.
      }
    }
    if (operationGeneration !== workerSessionGeneration) return undefined;
    return operation(
      () => operationGeneration === workerSessionGeneration
    );
  })();

  return result.finally(() => {
    pendingSessionChanges -= 1;
    releaseSessionChange();
    if (sessionChangeTail === queuedSessionChange) {
      sessionChangeTail = null;
    }
  });
}

function dispatchWorkerEvent(eventName, detail = {}) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new window.CustomEvent(eventName, { detail }));
  }
}

function clearWorkerAccessToken() {
  invalidateWorkerRefreshSession();
  clearWorkerSession();
  dispatchWorkerEvent(WORKER_SESSION_EXPIRED_EVENT);
}

function storeWorkerAccessToken(token) {
  setWorkerAccessToken(token);
  dispatchWorkerEvent(WORKER_ACCESS_TOKEN_REFRESHED_EVENT, {
    accessToken: token,
  });
}

async function workerRefreshAccessToken(requestGeneration, previousToken) {
  if (pendingSessionChanges > 0 && sessionChangeTail) {
    await sessionChangeTail;
  }
  if (requestGeneration !== workerSessionGeneration) {
    throw new Error("Worker refresh was superseded by a newer session");
  }
  const latestToken = getWorkerAccessToken();
  if (latestToken && latestToken !== previousToken) {
    return latestToken;
  }
  if (!refreshRequest) {
    let requestPromise;
    requestPromise = (async () => {
      const response = await fetchApi("/api/worker/auth/refresh", {
        method: "POST",
        credentials: "include",
      });
      if (requestGeneration !== workerSessionGeneration) {
        throw new Error("Worker refresh was superseded by a newer session");
      }
      if (response.status === 401) {
        clearWorkerAccessToken();
        throw createRequestError(401);
      }
      if (!response.ok) {
        throw createRequestError(response.status);
      }

      const data = await response.json();
      if (requestGeneration !== workerSessionGeneration) {
        throw new Error("Worker refresh was superseded by a newer session");
      }
      if (typeof data?.access_token !== "string" || !data.access_token) {
        throw new Error("Worker refresh response did not include an access token");
      }
      storeWorkerAccessToken(data.access_token);
      return data.access_token;
    })().finally(() => {
      if (refreshRequest === requestPromise) {
        refreshRequest = null;
      }
    });
    refreshRequest = requestPromise;
  }
  return refreshRequest;
}

function getWorkerRequestHeaders(options, token) {
  const headers = {
    Accept: "application/json",
    ...(options.headers || {}),
  };
  const isFormData =
    typeof FormData !== "undefined" && options.body instanceof FormData;
  if (
    options.body !== undefined &&
    !isFormData &&
    !headers["Content-Type"]
  ) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  return headers;
}

async function sendWorkerRequest(path, options, token) {
  const { authenticated = true } = options;
  const fetchOptions = { ...options };
  delete fetchOptions.authenticated;
  delete fetchOptions.headers;
  return fetchApi(path, {
    ...fetchOptions,
    credentials: "include",
    headers: getWorkerRequestHeaders(options, authenticated ? token : null),
  });
}

async function workerRequest(path, options = {}) {
  if (!path.startsWith(WORKER_API_PREFIX)) {
    throw new Error("Worker API requests must use the Worker API namespace");
  }

  const { authenticated = true } = options;
  const token = authenticated ? getWorkerAccessToken() : null;
  const requestGeneration = workerSessionGeneration;
  let response = await sendWorkerRequest(path, options, token);
  let retried = false;
  if (response.status === 401 && authenticated && token) {
    if (requestGeneration !== workerSessionGeneration) {
      throw new Error("Worker request belongs to a superseded session");
    }
    const latestToken = getWorkerAccessToken();
    const refreshedToken =
      latestToken && latestToken !== token
        ? latestToken
      : await workerRefreshAccessToken(requestGeneration, token);
    if (requestGeneration !== workerSessionGeneration) {
      throw new Error("Worker request belongs to a superseded session");
    }
    response = await sendWorkerRequest(path, options, refreshedToken);
    retried = true;
    if (requestGeneration !== workerSessionGeneration) {
      throw new Error("Worker request belongs to a superseded session");
    }
  }
  if (response.status === 401 && retried) {
    clearWorkerAccessToken();
  }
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

export function requestWorkerLogout() {
  return workerRequest(`${WORKER_API_PREFIX}auth/logout`, {
    method: "POST",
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

export function completeWorkerAssignment(
  assignmentId,
  comments = "",
  files = []
) {
  if (!files.length) {
    return workerRequest(
      assignmentPath(assignmentId, "complete"),
      {
        method: "PATCH",
        body: JSON.stringify({ comments }),
      }
    );
  }
  const body = new FormData();
  body.append("comments", comments);
  for (const file of files) body.append("files", file);
  return workerRequest(assignmentPath(assignmentId, "complete"), {
    method: "PATCH",
    body,
  });
}

export function reportWorkerAssignmentIssue(
  assignmentId,
  comments = "",
  files = []
) {
  if (!files.length) {
    return workerRequest(
      assignmentPath(assignmentId, "report-issue"),
      {
        method: "PATCH",
        body: JSON.stringify({ description: comments }),
      }
    );
  }
  const body = new FormData();
  body.append("comments", comments);
  for (const file of files) body.append("files", file);
  return workerRequest(assignmentPath(assignmentId, "report-issue"), {
    method: "PATCH",
    body,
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
