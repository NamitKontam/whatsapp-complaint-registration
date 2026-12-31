import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { Fragment, act, createElement } from "react";
import { JSDOM } from "jsdom";
import {
  MemoryRouter,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { formatWorkerDate } from "./workerStatus.js";
import { createServer } from "vite";

let server;
let createRoot;
let RootRoutes;
let AuthProvider;
let WorkerAuthProvider;
let useWorkerAuth;
let workerApi;
let WorkerLoginPage;
let WorkerVerifyOtpPage;
let WorkerAssignmentsPage;
let WorkerAssignmentDetailPage;
let dom;
let container;
let root;
let originalFetch;
let originalFormData;
let originalNavigator;
let originalActEnvironment;
let workerAuth;

const profile = {
  id: "worker-1",
  name: "Sam Worker",
  phone_number: "+12025550123",
  department_id: "department-1",
  department_name: "Public Works",
  is_active: true,
};

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function workerLoginRequestResponse(loginRequestId, requestCode) {
  return jsonResponse(
    {
      message: "Request submitted",
      whatsapp_link: `https://wa.me/12025550999?text=LOGIN%20${requestCode}`,
      login_request_id: loginRequestId,
    },
    202
  );
}

function assignment(overrides = {}) {
  return {
    id: "assignment-1",
    status: "ASSIGNED",
    is_current: true,
    assigned_at: "2026-01-02T03:04:05Z",
    accepted_at: null,
    started_at: null,
    completed_at: null,
    issue_reported_at: null,
    issue_description: null,
    rework_reason: null,
    rework_requested_at: null,
    created_at: "2026-01-02T03:04:05Z",
    updated_at: "2026-01-02T03:04:05Z",
    complaint_id: "complaint-1",
    complaint_description: "Repair the damaged streetlight",
    complaint_category: "Streetlight",
    complaint_status: "SUBMITTED",
    department_id: "department-1",
    department_name: "Public Works",
    location_name: "Maple Street",
    location_address: "Near 10 Maple Street",
    ...overrides,
  };
}

function createDeferred() {
  let resolve;
  let reject;
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

function render(element) {
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  return act(async () => {
    root.render(element);
  });
}

async function unmount() {
  if (root) {
    await act(async () => root.unmount());
    root = null;
  }
  container?.remove();
  container = null;
}

async function flushReact() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

async function setInputValue(element, value) {
  const prototype =
    element.tagName === "TEXTAREA"
      ? dom.window.HTMLTextAreaElement.prototype
      : dom.window.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(prototype, "value").set.call(element, value);
  await act(async () => {
    element.dispatchEvent(
      new dom.window.InputEvent("input", {
        bubbles: true,
        data: value,
        inputType: "insertText",
      })
    );
    element.dispatchEvent(new dom.window.Event("change", { bubbles: true }));
    await Promise.resolve();
  });
}

async function setFileInputFiles(element, files) {
  Object.defineProperty(element, "files", {
    configurable: true,
    value: files,
  });
  await act(async () => {
    element.dispatchEvent(new dom.window.Event("change", { bubbles: true }));
    await Promise.resolve();
  });
}

function createRoutedHarness(initialPath, routes) {
  return createElement(
    MemoryRouter,
    { initialEntries: [initialPath] },
    createElement(
      WorkerAuthProvider,
      null,
      createElement(
        Routes,
        null,
        ...routes.map(([path, element]) =>
          createElement(Route, { key: path, path, element })
        )
      )
    )
  );
}

function createRootHarness(initialPath) {
  return createElement(
    MemoryRouter,
    { initialEntries: [initialPath] },
    createElement(RootRoutes)
  );
}

function createAdminRootHarness(initialPath) {
  return createElement(
    MemoryRouter,
    { initialEntries: [initialPath] },
    createElement(AuthProvider, null, createElement(RootRoutes))
  );
}

function TestHistoryControls() {
  const navigate = useNavigate();
  const { pathname } = useLocation();

  return createElement(
    Fragment,
    null,
    createElement("output", { "data-testid": "current-path" }, pathname),
    createElement(
      "button",
      {
        type: "button",
        "data-testid": "browser-back",
        onClick: () => navigate(-1),
      },
      "Browser back"
    ),
    createElement(
      "button",
      {
        type: "button",
        "data-testid": "browser-forward",
        onClick: () => navigate(1),
      },
      "Browser forward"
    )
  );
}

function createLogoutHistoryHarness() {
  return createElement(
    MemoryRouter,
    {
      initialEntries: [
        "/worker/assignments",
        "/worker/assignments/assignment-1",
      ],
    },
    createElement(
      Fragment,
      null,
      createElement(RootRoutes),
      createElement(TestHistoryControls)
    )
  );
}

function WorkerAuthStateProbe() {
  const { pendingPhone, pendingLoginRequestId, whatsappLink, otpRequestedAt } =
    useWorkerAuth();
  return createElement(
    "output",
    { "data-testid": "worker-auth-pending-state" },
    JSON.stringify({
      pendingPhone,
      pendingLoginRequestId,
      whatsappLink,
      otpRequestedAt,
    })
  );
}

function WorkerAuthSessionProbe() {
  workerAuth = useWorkerAuth();
  return createElement(
    "output",
    { "data-testid": "worker-auth-session" },
    JSON.stringify({
      hasSession: workerAuth.hasSession,
      worker: workerAuth.worker,
      profileError: workerAuth.profileError?.message || null,
    })
  );
}

function createDetailHarness() {
  return createRoutedHarness("/worker/assignments/assignment-1", [
    [
      "/worker/assignments/:assignmentId",
      createElement(WorkerAssignmentDetailPage),
    ],
  ]);
}

before(async () => {
  originalFetch = globalThis.fetch;
  originalFormData = globalThis.FormData;
  originalNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  originalActEnvironment = globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost",
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.Event = dom.window.Event;
  globalThis.FormData = dom.window.FormData;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: dom.window.navigator,
  });
  ({ createRoot } = await import("react-dom/client"));

  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const modules = await Promise.all([
    server.ssrLoadModule("/src/context/AuthContext.jsx"),
    server.ssrLoadModule("/src/worker/WorkerAuthContext.jsx"),
    server.ssrLoadModule("/src/worker/WorkerLoginPage.jsx"),
    server.ssrLoadModule("/src/worker/WorkerVerifyOtpPage.jsx"),
    server.ssrLoadModule("/src/worker/WorkerAssignmentsPage.jsx"),
    server.ssrLoadModule("/src/worker/WorkerAssignmentDetailPage.jsx"),
    server.ssrLoadModule("/src/worker/workerApi.js"),
  ]);
  ({ AuthProvider } = modules[0]);
  ({ WorkerAuthProvider, useWorkerAuth } = modules[1]);
  WorkerLoginPage = modules[2].default;
  WorkerVerifyOtpPage = modules[3].default;
  WorkerAssignmentsPage = modules[4].default;
  WorkerAssignmentDetailPage = modules[5].default;
  workerApi = modules[6];
  ({ RootRoutes } = await server.ssrLoadModule("/src/AppRouter.jsx"));
});

after(async () => {
  await unmount();
  if (server) await server.close();
  dom?.window.close();
  globalThis.fetch = originalFetch;
  if (originalFormData === undefined) delete globalThis.FormData;
  else globalThis.FormData = originalFormData;
  delete globalThis.window;
  delete globalThis.document;
  delete globalThis.HTMLElement;
  delete globalThis.Event;
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  if (originalNavigator) {
    Object.defineProperty(globalThis, "navigator", originalNavigator);
  } else {
    delete globalThis.navigator;
  }
});

test("Worker login verifies OTP and keeps credentials separate from Admin", async () => {
  const calls = [];
  const loginRequestId = "login-request-1";
  const whatsappLink =
    "https://wa.me/12025550999?text=LOGIN%20abcdef0123456789abcdef0123456789";
  dom.window.sessionStorage.clear();
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push({ path: url.pathname, options });
    if (url.pathname.endsWith("/auth/request-otp")) {
      return workerLoginRequestResponse(
        loginRequestId,
        "abcdef0123456789abcdef0123456789"
      );
    }
    if (url.pathname.endsWith("/auth/verify-otp")) {
      return jsonResponse({ access_token: "worker-session-token" });
    }
    if (url.pathname.endsWith("/me")) return jsonResponse(profile);
    throw new Error(`Unexpected request: ${url.pathname}`);
  };

  await render(
    createRoutedHarness("/worker/login", [
      ["/worker/login", createElement(WorkerLoginPage)],
      ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
      [
        "/worker/assignments",
        createElement(
          "div",
          null,
          createElement("p", null, "Worker dashboard"),
          createElement(WorkerAuthStateProbe)
        ),
      ],
    ])
  );

  await setInputValue(
    container.querySelector('input[aria-label="Phone number"]'),
    "+1 (202) 555-0123"
  );
  await act(async () => {
    container.querySelector('form button[type="submit"]').click();
  });
  await flushReact();
  assert.match(container.textContent, /Enter your OTP/);
  assert.match(container.textContent, /Continue to WhatsApp/);
  assert.match(container.textContent, /send the prefilled LOGIN/);
  assert.equal(
    container.querySelector('a[target="_blank"]').getAttribute("href"),
    whatsappLink
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    loginRequestId
  );

  await setInputValue(
    container.querySelector('input[aria-label="Six-digit OTP"]'),
    "000123"
  );
  await act(async () => {
    container.querySelector('form button[type="submit"]').click();
  });
  await flushReact();

  assert.match(container.textContent, /Worker dashboard/);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), "worker-session-token");
  assert.equal(dom.window.sessionStorage.getItem("worker_pending_phone"), null);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    null
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_otp_requested_at"),
    null
  );
  assert.deepEqual(
    JSON.parse(
      container.querySelector('[data-testid="worker-auth-pending-state"]')
        .textContent
    ),
    {
      pendingPhone: "",
      pendingLoginRequestId: "",
      whatsappLink: "",
      otpRequestedAt: 0,
    }
  );
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
  assert.equal(calls.length, 3);
  assert.equal(
    JSON.parse(calls[0].options.body).phone_number,
    "+12025550123"
  );
  assert.equal(calls[0].options.headers.Authorization, undefined);
  assert.equal(JSON.parse(calls[1].options.body).otp, "000123");
  assert.equal(
    JSON.parse(calls[1].options.body).login_request_id,
    loginRequestId
  );
  assert.equal(calls[1].options.headers.Authorization, undefined);
  assert.equal(calls[1].options.credentials, "include");
  assert.equal(
    calls[2].options.headers.Authorization,
    "Bearer worker-session-token"
  );
  assert.equal(calls[2].options.credentials, "include");
  assert.doesNotMatch(container.textContent, /worker-session-token/);
  await unmount();
});

test("Worker sign out clears only the Worker session", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  dom.window.sessionStorage.setItem(
    "worker_pending_phone",
    profile.phone_number
  );
  dom.window.sessionStorage.setItem(
    "worker_login_request_id",
    "worker-login-request"
  );
  dom.window.sessionStorage.setItem("worker_otp_requested_at", "1234");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  const calls = [];
  let logoutOptions;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push(url.pathname);
    if (url.pathname.endsWith("/me")) return jsonResponse(profile);
    if (url.pathname.endsWith("/assignments")) {
      return jsonResponse({
        items: [assignment()],
        total: 1,
        page: 1,
        page_size: 20,
      });
    }
    if (url.pathname === "/api/worker/assignments/assignment-1") {
      return jsonResponse(assignment());
    }
    if (url.pathname.endsWith("/auth/logout")) {
      logoutOptions = options;
      return jsonResponse({ message: "Logged out" });
    }
    throw new Error(`Unexpected request: ${url.pathname}`);
  };

  await render(createLogoutHistoryHarness());
  await flushReact();
  const logoutButton = container.querySelector('button[aria-label="Logout"]');
  assert.ok(logoutButton);
  assert.match(logoutButton.textContent, /Logout/);
  const originalBodyOverflow = document.body.style.overflow;
  await act(async () => logoutButton.click());
  await flushReact();

  let dialog = document.querySelector('[role="dialog"]');
  assert.ok(dialog);
  const backdrop = dialog.parentElement;
  assert.equal(backdrop.parentElement, document.body);
  assert.match(backdrop.className, /fixed/);
  assert.match(backdrop.className, /inset-0/);
  assert.match(backdrop.className, /h-screen/);
  assert.match(backdrop.className, /w-full/);
  assert.match(backdrop.className, /items-center/);
  assert.match(backdrop.className, /justify-center/);
  assert.match(dialog.className, /max-w-md/);
  assert.match(dialog.className, /max-h-/);
  assert.match(dialog.className, /overflow-y-auto/);
  assert.equal(document.body.style.overflow, "hidden");
  assert.match(dialog.textContent, /Log out\?/);
  assert.match(
    dialog.textContent,
    /Are you sure you want to log out of your account\?/
  );
  assert.ok(
    Array.from(dialog.querySelectorAll("button")).some(
      (button) => button.textContent.trim() === "Cancel"
    )
  );
  assert.ok(
    Array.from(dialog.querySelectorAll("button")).some(
      (button) => button.textContent.trim() === "Log out"
    )
  );

  await act(async () => dialog.click());
  await flushReact();
  assert.ok(document.querySelector('[role="dialog"]'));

  await act(async () => {
    Array.from(dialog.querySelectorAll("button"))
      .find((button) => button.textContent.trim() === "Cancel")
      .click();
  });
  await flushReact();
  assert.equal(document.querySelector('[role="dialog"]'), null);
  assert.equal(document.body.style.overflow, originalBodyOverflow);
  assert.equal(
    container.querySelector('[data-testid="current-path"]').textContent,
    "/worker/assignments/assignment-1"
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "worker-session-token"
  );
  assert.equal(
    calls.filter((path) => path === "/api/worker/auth/logout").length,
    0
  );

  await act(async () =>
    container.querySelector('[data-testid="browser-back"]').click()
  );
  await flushReact();
  assert.equal(
    container.querySelector('[data-testid="current-path"]').textContent,
    "/worker/assignments"
  );
  await act(async () =>
    container.querySelector('button[aria-label="Logout"]').click()
  );
  await flushReact();
  dialog = document.querySelector('[role="dialog"]');
  assert.equal(dialog.parentElement.parentElement, document.body);
  assert.equal(document.body.style.overflow, "hidden");
  await act(async () => {
    Array.from(dialog.querySelectorAll("button"))
      .find((button) => button.textContent.trim() === "Cancel")
      .click();
  });
  await flushReact();
  assert.equal(document.body.style.overflow, originalBodyOverflow);
  await act(async () =>
    container.querySelector('[data-testid="browser-forward"]').click()
  );
  await flushReact();
  assert.equal(
    container.querySelector('[data-testid="current-path"]').textContent,
    "/worker/assignments/assignment-1"
  );

  await act(async () =>
    container.querySelector('button[aria-label="Logout"]').click()
  );
  await flushReact();
  await act(async () => {
    document.dispatchEvent(
      new dom.window.KeyboardEvent("keydown", {
        key: "Escape",
        bubbles: true,
      })
    );
  });
  await flushReact();
  assert.equal(document.querySelector('[role="dialog"]'), null);
  assert.equal(document.body.style.overflow, originalBodyOverflow);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "worker-session-token"
  );
  assert.equal(
    calls.filter((path) => path === "/api/worker/auth/logout").length,
    0
  );

  await act(async () =>
    container.querySelector('button[aria-label="Logout"]').click()
  );
  await flushReact();
  dialog = document.querySelector('[role="dialog"]');
  await act(async () => dialog.parentElement.click());
  await flushReact();
  assert.equal(document.querySelector('[role="dialog"]'), null);
  assert.equal(document.body.style.overflow, originalBodyOverflow);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "worker-session-token"
  );
  assert.equal(
    calls.filter((path) => path === "/api/worker/auth/logout").length,
    0
  );

  await act(async () =>
    container.querySelector('button[aria-label="Logout"]').click()
  );
  await flushReact();
  dialog = document.querySelector('[role="dialog"]');
  const confirmButton = Array.from(dialog.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Log out"
  );
  await act(async () => {
    confirmButton.click();
    confirmButton.click();
  });
  await flushReact();
  assert.equal(document.body.style.overflow, originalBodyOverflow);

  assert.match(container.textContent, /Sign in to your workspace/);
  assert.equal(
    container.querySelector('[data-testid="current-path"]').textContent,
    "/worker/login"
  );
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.equal(dom.window.sessionStorage.getItem("worker_pending_phone"), null);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    null
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_otp_requested_at"),
    null
  );
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
  assert.equal(
    calls.filter((path) => path === "/api/worker/auth/logout").length,
    1
  );
  assert.equal(logoutOptions.method, "POST");
  assert.equal(logoutOptions.credentials, "include");
  assert.ok(calls.every((path) => path.startsWith("/api/worker/")));

  await act(async () =>
    container.querySelector('[data-testid="browser-back"]').click()
  );
  await flushReact();
  assert.equal(
    container.querySelector('[data-testid="current-path"]').textContent,
    "/worker/login"
  );
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();
});

test("Worker API refreshes after 401 and retries with the new token and options", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  const calls = [];
  let assignmentRequests = 0;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push({ path: url.pathname, options });
    if (url.pathname === "/api/worker/auth/refresh") {
      return jsonResponse({ access_token: "new-worker-token" });
    }
    assignmentRequests += 1;
    if (assignmentRequests === 1) {
      return jsonResponse({ detail: "Expired access token" }, 401);
    }
    return jsonResponse({ updated: true });
  };

  const result = await workerApi.reportWorkerAssignmentIssue(
    "assignment-1",
    "Needs another inspection"
  );
  const refreshCall = calls.find(
    (call) => call.path === "/api/worker/auth/refresh"
  );
  const retriedCall = calls[calls.length - 1];

  assert.deepEqual(result, { updated: true });
  assert.equal(refreshCall.options.method, "POST");
  assert.equal(refreshCall.options.credentials, "include");
  assert.equal(retriedCall.options.method, "PATCH");
  assert.equal(retriedCall.options.credentials, "include");
  assert.equal(
    retriedCall.options.headers.Authorization,
    "Bearer new-worker-token"
  );
  assert.equal(
    retriedCall.options.body,
    JSON.stringify({ description: "Needs another inspection" })
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "new-worker-token"
  );
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
});

test("concurrent Worker 401 responses share one refresh request", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  const refreshResponse = createDeferred();
  const refreshStarted = createDeferred();
  const bothInitialRequests = createDeferred();
  const requestCounts = new Map();
  let refreshRequests = 0;
  let initial401s = 0;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if (url.pathname === "/api/worker/auth/refresh") {
      refreshRequests += 1;
      refreshStarted.resolve();
      return refreshResponse.promise;
    }
    const count = (requestCounts.get(url.pathname) || 0) + 1;
    requestCounts.set(url.pathname, count);
    if (count === 1) {
      initial401s += 1;
      if (initial401s === 2) bothInitialRequests.resolve();
      return jsonResponse({ detail: "Expired" }, 401);
    }
    assert.equal(
      options.headers.Authorization,
      "Bearer shared-worker-token"
    );
    return jsonResponse({ ok: true, path: url.pathname });
  };

  const first = workerApi.fetchWorkerAssignments();
  const second = workerApi.fetchWorkerAssignment("assignment-1");
  await bothInitialRequests.promise;
  await refreshStarted.promise;
  refreshResponse.resolve(
    jsonResponse({ access_token: "shared-worker-token" })
  );
  const results = await Promise.all([first, second]);

  assert.equal(refreshRequests, 1);
  assert.equal(results[0].ok, true);
  assert.equal(results[1].ok, true);
});

test("Worker refresh 401 expires its session but leaves Admin authentication intact", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "expired-worker-token");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  const calls = [];
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    calls.push(path);
    if (path === "/api/worker/auth/refresh") {
      return jsonResponse({ detail: "Refresh expired" }, 401);
    }
    return jsonResponse({ detail: "Access expired" }, 401);
  };

  await assert.rejects(workerApi.fetchWorkerProfile(), { status: 401 });

  assert.deepEqual(calls, [
    "/api/worker/me",
    "/api/worker/auth/refresh",
  ]);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
});

test("Worker refresh server and network failures preserve the stored session", async () => {
  for (const failure of ["server", "network"]) {
    dom.window.sessionStorage.clear();
    dom.window.sessionStorage.setItem("worker_access_token", "worker-token");
    const networkError = new TypeError("Network unavailable");
    globalThis.fetch = async (input) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/worker/auth/refresh") {
        if (failure === "network") throw networkError;
        return jsonResponse({ detail: "Refresh unavailable" }, 503);
      }
      return jsonResponse({ detail: "Access expired" }, 401);
    };

    await assert.rejects(
      workerApi.fetchWorkerProfile(),
      (error) =>
        failure === "network"
          ? error === networkError
          : error.status === 503
    );
    assert.equal(
      dom.window.sessionStorage.getItem("worker_access_token"),
      "worker-token"
    );
  }
});

test("Worker profile loads after its access token is refreshed", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  let profileRequests = 0;
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/auth/refresh") {
      return jsonResponse({ access_token: "refreshed-worker-token" });
    }
    profileRequests += 1;
    return profileRequests === 1
      ? jsonResponse({ detail: "Access expired" }, 401)
      : jsonResponse(profile);
  };

  await render(
    createElement(
      WorkerAuthProvider,
      null,
      createElement(WorkerAuthSessionProbe)
    )
  );
  await flushReact();
  await flushReact();

  assert.equal(workerAuth.worker.id, profile.id);
  assert.equal(workerAuth.loading, false);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "refreshed-worker-token"
  );
  await unmount();
});

test("Worker refresh failures preserve provider authentication state", async () => {
  for (const failure of ["server", "network"]) {
    dom.window.sessionStorage.clear();
    dom.window.sessionStorage.setItem("worker_access_token", "worker-token");
    const networkError = new TypeError("Network unavailable");
    globalThis.fetch = async (input) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/worker/auth/refresh") {
        if (failure === "network") throw networkError;
        return jsonResponse({ detail: "Refresh unavailable" }, 503);
      }
      return jsonResponse({ detail: "Access expired" }, 401);
    };

    await render(
      createElement(
        WorkerAuthProvider,
        null,
        createElement(WorkerAuthSessionProbe)
      )
    );
    await flushReact();
    await flushReact();

    assert.equal(workerAuth.hasSession, true);
    assert.equal(
      dom.window.sessionStorage.getItem("worker_access_token"),
      "worker-token"
    );
    assert.ok(workerAuth.profileError);
    await unmount();
  }
});

test("Worker refresh 401 expires the provider session", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "expired-worker-token");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  globalThis.fetch = async () =>
    jsonResponse({ detail: "Expired" }, 401);

  await render(
    createElement(
      WorkerAuthProvider,
      null,
      createElement(WorkerAuthSessionProbe)
    )
  );
  await flushReact();
  await flushReact();

  assert.equal(workerAuth.hasSession, false);
  assert.equal(workerAuth.worker, null);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
  await unmount();
});

test("Worker logout remains local when the server logout request fails", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "worker-token");
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/me") return jsonResponse(profile);
    if (path === "/api/worker/auth/logout") {
      return jsonResponse({ detail: "Logout unavailable" }, 503);
    }
    throw new Error(`Unexpected request: ${path}`);
  };

  await render(
    createElement(
      WorkerAuthProvider,
      null,
      createElement(WorkerAuthSessionProbe)
    )
  );
  await flushReact();
  await act(async () => workerAuth.logout());

  assert.equal(workerAuth.hasSession, false);
  assert.equal(workerAuth.worker, null);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.match(workerAuth.loginNotice, /Signed out locally/);
  await unmount();
});

test("Worker logout waits for a pending refresh and uses the latest cookie", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  const refreshResponse = createDeferred();
  const refreshStarted = createDeferred();
  const requestOrder = [];
  let simulatedRefreshCookie = "old-worker-cookie";
  let cookieAtLogout;
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/me") {
      return jsonResponse({ detail: "Expired" }, 401);
    }
    if (path === "/api/worker/auth/refresh") {
      refreshStarted.resolve();
      return refreshResponse.promise.then((response) => {
        simulatedRefreshCookie = "rotated-worker-cookie";
        requestOrder.push("refresh-settled");
        return response;
      });
    }
    if (path === "/api/worker/auth/logout") {
      cookieAtLogout = simulatedRefreshCookie;
      simulatedRefreshCookie = null;
      requestOrder.push("logout-request");
      return jsonResponse({ message: "Logged out" });
    }
    throw new Error(`Unexpected request: ${path}`);
  };

  await render(
    createElement(
      WorkerAuthProvider,
      null,
      createElement(WorkerAuthSessionProbe)
    )
  );
  await refreshStarted.promise;
  let logoutPromise;
  await act(async () => {
    logoutPromise = workerAuth.logout();
    await Promise.resolve();
  });
  assert.equal(requestOrder.includes("logout-request"), false);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  refreshResponse.resolve(jsonResponse({ access_token: "stale-worker-token" }));
  await act(async () => logoutPromise);

  assert.equal(cookieAtLogout, "rotated-worker-cookie");
  assert.equal(simulatedRefreshCookie, null);
  assert.equal(workerAuth.hasSession, false);
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
  assert.ok(
    requestOrder.indexOf("refresh-settled") <
      requestOrder.indexOf("logout-request")
  );
  await unmount();
});

test("Worker OTP verification waits for refresh and supersedes its stale result", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  dom.window.sessionStorage.setItem("worker_pending_phone", profile.phone_number);
  dom.window.sessionStorage.setItem("worker_login_request_id", "login-request-1");
  dom.window.sessionStorage.setItem("worker_otp_requested_at", "1234");
  const refreshResponse = createDeferred();
  const refreshStarted = createDeferred();
  const requestOrder = [];
  let profileRequests = 0;
  let simulatedRefreshCookie = "old-worker-cookie";
  let cookieAtVerify;
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/me") {
      profileRequests += 1;
      return profileRequests === 1
        ? jsonResponse({ detail: "Expired" }, 401)
        : jsonResponse(profile);
    }
    if (path === "/api/worker/auth/refresh") {
      refreshStarted.resolve();
      return refreshResponse.promise.then((response) => {
        simulatedRefreshCookie = "rotated-old-worker-cookie";
        requestOrder.push("refresh-settled");
        return response;
      });
    }
    if (path === "/api/worker/auth/verify-otp") {
      requestOrder.push("verify-request");
      cookieAtVerify = simulatedRefreshCookie;
      simulatedRefreshCookie = "new-worker-login-cookie";
      return jsonResponse({ access_token: "new-worker-token" });
    }
    throw new Error(`Unexpected request: ${path}`);
  };

  await render(
    createElement(
      WorkerAuthProvider,
      null,
      createElement(WorkerAuthSessionProbe)
    )
  );
  await refreshStarted.promise;
  let verifyPromise;
  await act(async () => {
    verifyPromise = workerAuth.verifyOtp("123456");
    await Promise.resolve();
  });
  assert.equal(requestOrder.includes("verify-request"), false);
  refreshResponse.resolve(jsonResponse({ access_token: "stale-worker-token" }));
  await act(async () => verifyPromise);
  await flushReact();

  assert.ok(
    requestOrder.indexOf("refresh-settled") <
      requestOrder.indexOf("verify-request")
  );
  assert.equal(cookieAtVerify, "rotated-old-worker-cookie");
  assert.equal(simulatedRefreshCookie, "new-worker-login-cookie");
  assert.equal(
    dom.window.sessionStorage.getItem("worker_access_token"),
    "new-worker-token"
  );
  assert.equal(workerAuth.worker.id, profile.id);
  await unmount();
});

test("Worker failed refresh does not block OTP verification or logout", async () => {
  for (const action of ["verify", "logout"]) {
    dom.window.sessionStorage.clear();
    dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
    dom.window.sessionStorage.setItem("worker_pending_phone", profile.phone_number);
    dom.window.sessionStorage.setItem("worker_login_request_id", "login-request-1");
    const refreshResponse = createDeferred();
    const refreshStarted = createDeferred();
    const requestOrder = [];
    let profileRequests = 0;
    globalThis.fetch = async (input) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/worker/me") {
        profileRequests += 1;
        return profileRequests === 1
          ? jsonResponse({ detail: "Expired" }, 401)
          : jsonResponse(profile);
      }
      if (path === "/api/worker/auth/refresh") {
        refreshStarted.resolve();
        return refreshResponse.promise.catch((error) => {
          requestOrder.push("refresh-failed");
          throw error;
        });
      }
      if (path === "/api/worker/auth/verify-otp") {
        requestOrder.push("verify-request");
        return jsonResponse({ access_token: "new-worker-token" });
      }
      if (path === "/api/worker/auth/logout") {
        requestOrder.push("logout-request");
        return jsonResponse({ message: "Logged out" });
      }
      throw new Error(`Unexpected request: ${path}`);
    };

    await render(
      createElement(
        WorkerAuthProvider,
        null,
        createElement(WorkerAuthSessionProbe)
      )
    );
    await refreshStarted.promise;
    let operationPromise;
    await act(async () => {
      operationPromise =
        action === "verify"
          ? workerAuth.verifyOtp("123456")
          : workerAuth.logout();
      await Promise.resolve();
    });
    const operationPath =
      action === "verify" ? "verify-request" : "logout-request";
    assert.equal(requestOrder.includes(operationPath), false);
    refreshResponse.reject(new TypeError("Refresh network unavailable"));
    await act(async () => operationPromise);

    assert.ok(
      requestOrder.indexOf("refresh-failed") <
        requestOrder.indexOf(operationPath)
    );
    if (action === "verify") {
      assert.equal(
        dom.window.sessionStorage.getItem("worker_access_token"),
        "new-worker-token"
      );
    } else {
      assert.equal(
        dom.window.sessionStorage.getItem("worker_access_token"),
        null
      );
    }
    await unmount();
  }
});

test("a retried Worker request returning 401 does not refresh again", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_access_token", "old-worker-token");
  let refreshRequests = 0;
  let assignmentRequests = 0;
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/auth/refresh") {
      refreshRequests += 1;
      return jsonResponse({ access_token: "new-worker-token" });
    }
    assignmentRequests += 1;
    return jsonResponse({ detail: "Still unauthorized" }, 401);
  };

  await assert.rejects(workerApi.fetchWorkerAssignments(), { status: 401 });

  assert.equal(refreshRequests, 1);
  assert.equal(assignmentRequests, 2);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
});

test("invalid OTP displays an error and does not store a Worker token", async () => {
  dom.window.sessionStorage.clear();
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/auth/request-otp")) {
      return workerLoginRequestResponse(
        "login-request-invalid-otp",
        "abcdef0123456789abcdef0123456789"
      );
    }
    return jsonResponse({ detail: "Invalid authentication" }, 401);
  };

  await render(
    createRoutedHarness("/worker/login", [
      ["/worker/login", createElement(WorkerLoginPage)],
      ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
    ])
  );
  await setInputValue(
    container.querySelector('input[aria-label="Phone number"]'),
    "+12025550123"
  );
  await act(async () => {
    container.querySelector('form button[type="submit"]').click();
  });
  await flushReact();
  await setInputValue(
    container.querySelector('input[aria-label="Six-digit OTP"]'),
    "123456"
  );
  await act(async () => {
    container.querySelector('form button[type="submit"]').click();
  });
  await flushReact();

  assert.match(container.textContent, /invalid or expired/i);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    "login-request-invalid-otp"
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_pending_phone"),
    profile.phone_number
  );
  assert.ok(
    dom.window.sessionStorage.getItem("worker_otp_requested_at")
  );
  assert.ok(container.querySelector('a[target="_blank"]'));
  await unmount();
});

test("Worker login request failures stay on login and show an error", async () => {
  dom.window.sessionStorage.clear();
  globalThis.fetch = async () =>
    jsonResponse({ detail: "Unavailable" }, 503);

  await render(
    createRoutedHarness("/worker/login", [
      ["/worker/login", createElement(WorkerLoginPage)],
      ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
    ])
  );
  await setInputValue(
    container.querySelector('input[aria-label="Phone number"]'),
    "+12025550123"
  );
  await act(async () => {
    container.querySelector('form button[type="submit"]').click();
  });
  await flushReact();

  assert.match(container.textContent, /Unable to submit the OTP request/);
  assert.match(container.textContent, /Sign in to your workspace/);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    null
  );
  assert.equal(container.querySelector('a[href^="https://wa.me/"]'), null);
  await unmount();
});

test("Worker resend replaces the login request ID and WhatsApp link", async () => {
  dom.window.sessionStorage.clear();
  const originalDateNow = Date.now;
  const originalSetInterval = dom.window.setInterval;
  const originalClearInterval = dom.window.clearInterval;
  let currentTime = originalDateNow();
  let updateClock;
  let requestCount = 0;
  let verificationBody;
  Date.now = () => currentTime;
  dom.window.setInterval = (callback) => {
    updateClock = callback;
    return 1;
  };
  dom.window.clearInterval = () => {};
  globalThis.fetch = async (input, options = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/auth/request-otp")) {
      requestCount += 1;
      return workerLoginRequestResponse(
        `login-request-${requestCount}`,
        requestCount === 1
          ? "abcdef0123456789abcdef0123456789"
          : "0123456789abcdef0123456789abcdef"
      );
    }
    if (path.endsWith("/auth/verify-otp")) {
      verificationBody = JSON.parse(options.body);
      return jsonResponse({ access_token: "worker-session-token" });
    }
    if (path.endsWith("/me")) return jsonResponse(profile);
    throw new Error(`Unexpected request: ${path}`);
  };

  try {
    await render(
      createRoutedHarness("/worker/login", [
        ["/worker/login", createElement(WorkerLoginPage)],
        ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
        [
          "/worker/assignments",
          createElement("p", null, "Worker dashboard"),
        ],
      ])
    );
    await setInputValue(
      container.querySelector('input[aria-label="Phone number"]'),
      "+12025550123"
    );
    await act(async () => {
      container.querySelector('form button[type="submit"]').click();
    });
    await flushReact();

    const whatsappLink = container.querySelector('a[target="_blank"]');
    const firstLink = whatsappLink.getAttribute("href");
    assert.equal(
      dom.window.sessionStorage.getItem("worker_login_request_id"),
      "login-request-1"
    );

    currentTime += 61_000;
    await act(async () => updateClock());
    const resendButton = Array.from(container.querySelectorAll("button")).find(
      (button) => button.textContent.includes("Resend OTP")
    );
    assert.ok(resendButton);
    await act(async () => resendButton.click());
    await flushReact();

    assert.equal(requestCount, 2);
    assert.equal(
      dom.window.sessionStorage.getItem("worker_login_request_id"),
      "login-request-2"
    );
    assert.notEqual(
      container.querySelector('a[target="_blank"]').getAttribute("href"),
      firstLink
    );
    assert.equal(
      container.querySelector('a[target="_blank"]').getAttribute("href"),
      "https://wa.me/12025550999?text=LOGIN%200123456789abcdef0123456789abcdef"
    );
    await setInputValue(
      container.querySelector('input[aria-label="Six-digit OTP"]'),
      "000123"
    );
    await act(async () => {
      container.querySelector('form button[type="submit"]').click();
    });
    await flushReact();
    assert.equal(verificationBody.login_request_id, "login-request-2");
  } finally {
    await unmount();
    Date.now = originalDateNow;
    dom.window.setInterval = originalSetInterval;
    dom.window.clearInterval = originalClearInterval;
  }
});

test("OTP resend respects persisted cooldown and recovers from request errors", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem("worker_pending_phone", profile.phone_number);
  dom.window.sessionStorage.setItem(
    "worker_login_request_id",
    "old-login-request"
  );
  dom.window.sessionStorage.setItem(
    "worker_otp_requested_at",
    String(Date.now())
  );
  let requestCount = 0;
  const resendCalls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    requestCount += 1;
    resendCalls.push({
      path: url.pathname,
      phone_number: JSON.parse(options.body).phone_number,
    });
    return requestCount === 1
      ? jsonResponse({ detail: "Unavailable" }, 503)
      : workerLoginRequestResponse(
          "new-login-request",
          "0123456789abcdef0123456789abcdef"
        );
  };

  await render(
    createRoutedHarness("/worker/verify-otp", [
      ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
    ])
  );
  const cooldownButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Resend available in")
  );
  assert.ok(cooldownButton);
  assert.equal(cooldownButton.disabled, true);
  await act(async () => cooldownButton.click());
  assert.equal(requestCount, 0);
  await unmount();

  const previousRequestAt = Date.now() - 61_000;
  dom.window.sessionStorage.setItem(
    "worker_otp_requested_at",
    String(previousRequestAt)
  );
  await render(
    createRoutedHarness("/worker/verify-otp", [
      ["/worker/verify-otp", createElement(WorkerVerifyOtpPage)],
    ])
  );

  let resendButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Resend OTP")
  );
  assert.ok(resendButton);
  assert.equal(resendButton.disabled, false);
  await act(async () => resendButton.click());
  await flushReact();
  assert.match(container.textContent, /Unable to request another OTP/);
  assert.equal(requestCount, 1);
  assert.equal(
    Number(dom.window.sessionStorage.getItem("worker_otp_requested_at")),
    previousRequestAt
  );
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    "old-login-request"
  );

  resendButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Resend OTP")
  );
  await act(async () => resendButton.click());
  await flushReact();
  assert.equal(requestCount, 2);
  assert.equal(
    dom.window.sessionStorage.getItem("worker_login_request_id"),
    "new-login-request"
  );
  assert.equal(
    container.querySelector('a[target="_blank"]').getAttribute("href"),
    "https://wa.me/12025550999?text=LOGIN%200123456789abcdef0123456789abcdef"
  );
  assert.deepEqual(resendCalls, [
    {
      path: "/api/worker/auth/request-otp",
      phone_number: profile.phone_number,
    },
    {
      path: "/api/worker/auth/request-otp",
      phone_number: profile.phone_number,
    },
  ]);
  assert.match(container.textContent, /Your login request is ready/);
  assert.equal(
    Array.from(container.querySelectorAll("button")).find((button) =>
      button.textContent.includes("Resend available in")
    ).disabled,
    true
  );
  await unmount();
});

test("an expired Worker token returns to Worker login without clearing Admin auth", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "expired-worker-token"
  );
  dom.window.sessionStorage.setItem("worker_pending_phone", "+12025550123");
  dom.window.localStorage.setItem("admin_token", "admin-session-token");
  globalThis.fetch = async () =>
    jsonResponse({ detail: "Unauthorized" }, 401);

  await render(createRootHarness("/worker/assignments"));
  await flushReact();

  assert.match(container.textContent, /Sign in to your workspace/);
  assert.equal(dom.window.sessionStorage.getItem("worker_access_token"), null);
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-session-token");
  await unmount();
});

test("a restored Worker session loads only the Worker's assignments", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "restored-worker-token"
  );
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push({ path: url.pathname, authorization: options.headers.Authorization });
    if (url.pathname.endsWith("/me")) return jsonResponse(profile);
    if (url.pathname.endsWith("/assignments")) {
      return jsonResponse({
        items: [assignment()],
        total: 1,
        page: 1,
        page_size: 20,
      });
    }
    throw new Error(`Unexpected request: ${url.pathname}`);
  };

  await render(createRootHarness("/worker/assignments"));
  await flushReact();

  assert.match(container.textContent, /My assignments/);
  assert.match(container.textContent, /Repair the damaged streetlight/);
  assert.ok(calls.every((call) => call.path.startsWith("/api/worker/")));
  assert.ok(
    calls.every(
      (call) => call.authorization === "Bearer restored-worker-token"
    )
  );
  await unmount();
});

test("assignment list supports status filtering and pagination", async () => {
  dom.window.sessionStorage.clear();
  const calls = [];
  globalThis.fetch = async (input) => {
    const url = new URL(input, "http://localhost");
    calls.push(url);
    const page = Number(url.searchParams.get("page"));
    return jsonResponse({
      items: [
        assignment({
          id: `assignment-${page}`,
          complaint_description: `Page ${page} street repair`,
        }),
      ],
      total: 21,
      page,
      page_size: 20,
    });
  };

  await render(
    createElement(
      MemoryRouter,
      null,
      createElement(
        WorkerAuthProvider,
        null,
        createElement(WorkerAssignmentsPage)
      )
    )
  );
  await flushReact();
  assert.match(container.textContent, /Page 1 street repair/);
  assert.match(container.textContent, /assignment-1/);
  assert.match(container.textContent, /complaint-1/);
  assert.equal(calls[0].searchParams.get("is_current"), "true");

  const select = container.querySelector('select[aria-label="Filter by status"]');
  select.value = "IN_PROGRESS";
  await act(async () => {
    select.dispatchEvent(new dom.window.Event("change", { bubbles: true }));
    await Promise.resolve();
  });
  await flushReact();
  assert.equal(calls.at(-1).searchParams.get("status"), "IN_PROGRESS");
  assert.equal(calls.at(-1).searchParams.get("page"), "1");

  const nextButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Next")
  );
  await act(async () => nextButton.click());
  await flushReact();
  assert.equal(calls.at(-1).searchParams.get("page"), "2");
  assert.match(container.textContent, /Page 2 street repair/);

  const historyButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "History"
  );
  await act(async () => historyButton.click());
  await flushReact();
  assert.equal(calls.at(-1).searchParams.get("is_current"), "false");
  assert.equal(calls.at(-1).searchParams.get("page"), "1");

  const allButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "All"
  );
  await act(async () => allButton.click());
  await flushReact();
  assert.equal(calls.at(-1).searchParams.get("is_current"), null);
  await unmount();
});

test("assignment list shows empty and recoverable error states", async () => {
  dom.window.sessionStorage.clear();
  globalThis.fetch = async () =>
    jsonResponse({ items: [], total: 0, page: 1, page_size: 20 });
  await render(
    createElement(
      MemoryRouter,
      null,
      createElement(
        WorkerAuthProvider,
        null,
        createElement(WorkerAssignmentsPage)
      )
    )
  );
  await flushReact();
  assert.match(container.textContent, /No assignments found/);
  await unmount();

  globalThis.fetch = async () =>
    jsonResponse({ detail: "Server error" }, 500);
  await render(
    createElement(
      MemoryRouter,
      null,
      createElement(
        WorkerAuthProvider,
        null,
        createElement(WorkerAssignmentsPage)
      )
    )
  );
  await flushReact();
  assert.match(container.textContent, /Unable to load your assignments/);
  assert.ok(
    Array.from(container.querySelectorAll("button")).some((button) =>
      button.textContent.includes("Retry")
    )
  );
  await unmount();
});

test("accept and start actions follow the assignment lifecycle", async () => {
  for (const [status, actionName, expectedStatus, endpoint] of [
    ["ASSIGNED", "Accept assignment", "ACCEPTED", "accept"],
    ["ACCEPTED", "Start work", "IN_PROGRESS", "start"],
  ]) {
    dom.window.sessionStorage.clear();
    let current = assignment({ status });
    const calls = [];
    globalThis.fetch = async (input, options = {}) => {
      const url = new URL(input, "http://localhost");
      calls.push({ path: url.pathname, method: options.method || "GET" });
      if ((options.method || "GET") === "GET") return jsonResponse(current);
      current = assignment({
        ...current,
        status: expectedStatus,
        accepted_at:
          expectedStatus === "ACCEPTED"
            ? "2026-01-03T03:04:05Z"
            : current.accepted_at,
        started_at:
          expectedStatus === "IN_PROGRESS"
            ? "2026-01-04T03:04:05Z"
            : current.started_at,
      });
      return jsonResponse(current);
    };

    await render(createDetailHarness());
    await flushReact();
    const actionButton = Array.from(container.querySelectorAll("button")).find(
      (button) => button.textContent.includes(actionName)
    );
    assert.ok(actionButton, `${actionName} should be available`);
    await act(async () => actionButton.click());
    await flushReact();

    assert.equal(calls.at(-1).method, "PATCH");
    assert.equal(
      calls.at(-1).path,
      `/api/worker/assignments/assignment-1/${endpoint}`
    );
    assert.ok(
      container.textContent
        .toUpperCase()
        .includes(expectedStatus.replace("_", " "))
    );
    await unmount();
  }
});

test("duplicate action submissions are locked and historical work has no actions", async () => {
  dom.window.sessionStorage.clear();
  const response = createDeferred();
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if ((options.method || "GET") === "GET") {
      return jsonResponse(assignment());
    }
    calls.push(url.pathname);
    return response.promise;
  };

  await render(createDetailHarness());
  await flushReact();
  const acceptButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Accept assignment")
  );
  await act(async () => {
    acceptButton.click();
    acceptButton.click();
    await Promise.resolve();
  });
  assert.equal(calls.length, 1);
  response.resolve(
    jsonResponse(assignment({ status: "ACCEPTED", accepted_at: "2026-01-03T03:04:05Z" }))
  );
  await flushReact();
  await unmount();

  globalThis.fetch = async () =>
    jsonResponse(assignment({ is_current: false }));
  await render(createDetailHarness());
  await flushReact();
  assert.match(container.textContent, /Historical assignment/);
  assert.doesNotMatch(container.textContent, /Accept assignment|Start work|Report an issue/);
  await unmount();
});

test("assignment actions update status and work completion does not resolve complaint", async () => {
  dom.window.sessionStorage.clear();
  let current = assignment({
    status: "IN_PROGRESS",
    started_at: "2026-01-03T03:04:05Z",
  });
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push({ path: url.pathname, method: options.method || "GET" });
    if ((options.method || "GET") === "GET") return jsonResponse(current);
    current = assignment({
      ...current,
      status: "WORK_COMPLETED",
      completed_at: "2026-01-04T03:04:05Z",
      complaint_status: "SUBMITTED",
    });
    return jsonResponse(current);
  };

  await render(createDetailHarness());
  await flushReact();
  const submitButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Submit work for review")
  );
  assert.ok(submitButton);
  await act(async () => submitButton.click());
  assert.match(
    container.textContent,
    /Describe the work completed and attach supporting photos or documents/i
  );

  const confirmButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Submit Work for Review")
  );
  const comments = container.querySelector(
    'textarea[aria-label="Completion comments"]'
  );
  await setInputValue(comments, "Repaired the damaged streetlight.");
  await act(async () => confirmButton.click());
  await flushReact();

  assert.equal(calls.at(-1).method, "PATCH");
  assert.equal(calls.at(-1).path, "/api/worker/assignments/assignment-1/complete");
  assert.match(container.textContent, /complaint-1/);
  assert.match(container.textContent, /assignment-1/);
  assert.match(container.textContent, /Work Completed/);
  assert.match(container.textContent, /Complaint status\s*Submitted/);
  assert.match(container.textContent, /Complaint status has not changed/);
  assert.doesNotMatch(container.textContent, /Complaint status\s*Resolved/);
  await unmount();
});

test("Worker can resume an assignment after Admin requests rework", async () => {
  dom.window.sessionStorage.clear();
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    const method = options.method || "GET";
    if (method === "GET") {
      return jsonResponse(assignment({ status: "NEEDS_REWORK" }));
    }
    calls.push({ path: url.pathname, method });
    return jsonResponse(
      assignment({
        status: "IN_PROGRESS",
        started_at: "2026-01-03T03:04:05Z",
      })
    );
  };

  await render(createDetailHarness());
  await flushReact();
  const resumeButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Resume work")
  );

  assert.ok(resumeButton);
  await act(async () => resumeButton.click());
  await flushReact();

  assert.deepEqual(calls, [
    {
      path: "/api/worker/assignments/assignment-1/start",
      method: "PATCH",
    },
  ]);
  assert.match(container.textContent, /Work started/);
  await unmount();
});

test("Worker sees rework instructions and request time while rework is needed", async () => {
  dom.window.sessionStorage.clear();
  const requestedAt = "2026-01-03T03:04:05Z";
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    const method = options.method || "GET";
    if (method === "GET") {
      return jsonResponse(
        assignment({
          status: "NEEDS_REWORK",
          rework_reason: "Replace the damaged connector and attach a photo.",
          rework_requested_at: requestedAt,
        })
      );
    }
    calls.push({ path: url.pathname, method });
    return jsonResponse(
      assignment({ status: "IN_PROGRESS", started_at: requestedAt })
    );
  };

  await render(createDetailHarness());
  await flushReact();

  assert.match(container.textContent, /Action required: rework instructions/);
  assert.match(
    container.textContent,
    /Replace the damaged connector and attach a photo\./
  );
  assert.ok(
    container.textContent.includes(`Requested ${formatWorkerDate(requestedAt)}`)
  );

  const resumeButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Resume work")
  );
  assert.ok(resumeButton);
  await act(async () => resumeButton.click());
  await flushReact();
  assert.deepEqual(calls, [
    {
      path: "/api/worker/assignments/assignment-1/start",
      method: "PATCH",
    },
  ]);
  await unmount();
});

test("Worker rework instructions are omitted when the reason is missing or blank", async () => {
  for (const reworkReason of [null, "   "]) {
    dom.window.sessionStorage.clear();
    globalThis.fetch = async () =>
      jsonResponse(
        assignment({
          status: "NEEDS_REWORK",
          rework_reason: reworkReason,
          rework_requested_at: "2026-01-03T03:04:05Z",
        })
      );

    await render(createDetailHarness());
    await flushReact();
    assert.doesNotMatch(container.textContent, /rework instructions/i);
    assert.match(container.textContent, /Resume work/);
    await unmount();
  }
});

test("issue reporting trims a valid reason and rejects whitespace-only input", async () => {
  dom.window.sessionStorage.clear();
  const calls = [];
  const initial = assignment();
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if ((options.method || "GET") === "GET") return jsonResponse(initial);
    calls.push({ path: url.pathname, body: JSON.parse(options.body) });
    return jsonResponse(
      assignment({
        ...initial,
        status: "ISSUE_REPORTED",
        issue_description: calls.at(-1).body.description,
        issue_reported_at: "2026-01-05T03:04:05Z",
      })
    );
  };

  await render(createDetailHarness());
  await flushReact();
  const reportButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Report an issue")
  );
  await act(async () => reportButton.click());

  const textarea = container.querySelector(
    'textarea[aria-label="Issue description"]'
  );
  await setInputValue(textarea, "   ");
  const submitIssue = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Report Issue")
  );
  await act(async () => submitIssue.click());
  assert.match(container.textContent, /Enter an issue description or attach supporting evidence/);
  assert.equal(calls.length, 0);

  await setInputValue(textarea, "  Access is blocked.  ");
  await act(async () => submitIssue.click());
  await flushReact();
  assert.equal(calls[0].path, "/api/worker/assignments/assignment-1/report-issue");
  assert.equal(calls[0].body.description, "Access is blocked.");
  assert.match(container.textContent, /Issue Reported/);
  await unmount();
});

test("completion dialog passes selected files and comments as multipart data", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  let submittedBody;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if ((options.method || "GET") === "GET") {
      return jsonResponse(
        assignment({
          status: "IN_PROGRESS",
          started_at: "2026-01-03T03:04:05Z",
        })
      );
    }
    submittedBody = options.body;
    return jsonResponse(
      assignment({
        status: "WORK_COMPLETED",
        completed_at: "2026-01-04T03:04:05Z",
      })
    );
  };

  await render(createDetailHarness());
  await flushReact();
  const submitButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Submit work for review")
  );
  await act(async () => submitButton.click());

  const comments = container.querySelector(
    'textarea[aria-label="Completion comments"]'
  );
  await setInputValue(comments, "  Repaired the streetlight.  ");
  const fileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  await setFileInputFiles(fileInput, [
    new dom.window.File(["image bytes"], "completion.jpg", {
      type: "image/jpeg",
    }),
  ]);
  const submit = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Submit Work for Review")
  );
  await act(async () => submit.click());
  await flushReact();

  assert.ok(submittedBody instanceof dom.window.FormData);
  assert.equal(submittedBody.get("comments"), "Repaired the streetlight.");
  assert.equal(submittedBody.getAll("files").length, 1);
  assert.equal(submittedBody.getAll("files")[0].name, "completion.jpg");
  await unmount();
});

test("issue dialog passes selected files and comments as multipart data", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  let submittedBody;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if ((options.method || "GET") === "GET") {
      return jsonResponse(assignment({ status: "IN_PROGRESS" }));
    }
    submittedBody = options.body;
    return jsonResponse(
      assignment({
        status: "ISSUE_REPORTED",
        issue_description: "Access is blocked.",
      })
    );
  };

  await render(createDetailHarness());
  await flushReact();
  const reportButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Report an issue")
  );
  await act(async () => reportButton.click());
  const comments = container.querySelector(
    'textarea[aria-label="Issue description"]'
  );
  await setInputValue(comments, "  Access is blocked.  ");
  const fileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  await setFileInputFiles(fileInput, [
    new dom.window.File(["image bytes"], "issue.jpg", {
      type: "image/jpeg",
    }),
  ]);
  const submit = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Report Issue")
  );
  await act(async () => submit.click());
  await flushReact();

  assert.ok(submittedBody instanceof dom.window.FormData);
  assert.equal(submittedBody.get("comments"), "Access is blocked.");
  assert.equal(submittedBody.getAll("files").length, 1);
  assert.equal(submittedBody.getAll("files")[0].name, "issue.jpg");
  await unmount();
});

test("completion and issue dialog cancellation clears attachment and comment state", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  globalThis.fetch = async (input, options = {}) => {
    if ((options.method || "GET") === "GET") {
      return jsonResponse(
        assignment({
          status: "IN_PROGRESS",
          started_at: "2026-01-03T03:04:05Z",
        })
      );
    }
    return jsonResponse(assignment({ status: "WORK_COMPLETED" }));
  };

  await render(createDetailHarness());
  await flushReact();

  const submitButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Submit work for review")
  );
  await act(async () => submitButton.click());
  let comments = container.querySelector(
    'textarea[aria-label="Completion comments"]'
  );
  await setInputValue(comments, "Temporary completion comment");
  let fileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  await setFileInputFiles(fileInput, [
    new dom.window.File(["image bytes"], "temporary.jpg", {
      type: "image/jpeg",
    }),
  ]);
  const cancelCompletion = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Cancel"
  );
  await act(async () => cancelCompletion.click());

  await act(async () => submitButton.click());
  comments = container.querySelector(
    'textarea[aria-label="Completion comments"]'
  );
  fileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  assert.equal(comments.value, "");
  assert.equal(fileInput.files.length, 0);
  const cancelAgain = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Cancel"
  );
  await act(async () => cancelAgain.click());

  const reportButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Report an issue")
  );
  await act(async () => reportButton.click());
  const issueDescription = container.querySelector(
    'textarea[aria-label="Issue description"]'
  );
  await setInputValue(issueDescription, "Temporary issue comment");
  fileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  await setFileInputFiles(fileInput, [
    new dom.window.File(["image bytes"], "temporary-issue.jpg", {
      type: "image/jpeg",
    }),
  ]);
  const cancelIssue = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Cancel"
  );
  await act(async () => cancelIssue.click());

  await act(async () => reportButton.click());
  const reopenedIssueDescription = container.querySelector(
    'textarea[aria-label="Issue description"]'
  );
  const reopenedFileInput = container.querySelector(
    'input[type="file"][accept*="image/jpeg"]'
  );
  assert.equal(reopenedIssueDescription.value, "");
  assert.equal(reopenedFileInput.files.length, 0);
  await unmount();
});

test.skip("legacy standalone attachment upload test", async () => {
  dom.window.sessionStorage.clear();
  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  const calls = [];
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    const method = options.method || "GET";
    calls.push({ path: url.pathname, method, options });
    if (url.pathname === "/api/worker/me") return jsonResponse(profile);
    if (method === "GET") {
      return jsonResponse(assignment({ status: "ACCEPTED" }));
    }
    return jsonResponse({
      id: "attachment-1",
      assignment_id: "assignment-1",
      original_filename: "site-photo.png",
      mime_type: "image/png",
      file_size_bytes: 4096,
      uploader_worker_id: profile.id,
      created_at: "2026-01-05T03:04:05Z",
    });
  };

  await render(createDetailHarness());
  await flushReact();
  const fileInput = container.querySelector('input[type="file"]');
  const file = new dom.window.File(
    [new Uint8Array(4096)],
    "site-photo.png",
    { type: "image/png" }
  );
  await setFileInputFiles(fileInput, [file]);

  assert.match(container.textContent, /site-photo\.png/);
  assert.match(container.textContent, /4\.0 KB/);

  const uploadButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Upload attachment")
  );
  await act(async () => uploadButton.click());
  await flushReact();

  const uploadCall = calls.find(
    (call) =>
      call.path === "/api/worker/assignments/assignment-1/attachments"
  );
  assert.ok(uploadCall);
  assert.equal(uploadCall.method, "POST");
  assert.equal(uploadCall.options.credentials, "include");
  assert.equal(
    uploadCall.options.headers.Authorization,
    "Bearer worker-session-token"
  );
  assert.equal(uploadCall.options.headers["Content-Type"], undefined);
  assert.ok(uploadCall.options.body instanceof dom.window.FormData);
  assert.equal(uploadCall.options.body.get("file").name, "site-photo.png");
  assert.match(container.textContent, /site-photo\.png uploaded successfully/);
  assert.doesNotMatch(container.textContent, /storage_key|bucket|supabase/i);
  assert.equal(fileInput.value, "");
  assert.doesNotMatch(container.textContent, /4\.0 KB/);
  await unmount();
});

test.skip("attachment picker validates type and size and supports removing a file", async () => {
  dom.window.sessionStorage.clear();
  globalThis.fetch = async () =>
    jsonResponse(assignment({ status: "IN_PROGRESS" }));

  await render(createDetailHarness());
  await flushReact();
  const fileInput = container.querySelector('input[type="file"]');

  await setFileInputFiles(fileInput, [
    new dom.window.File(["plain text"], "notes.txt", {
      type: "text/plain",
    }),
  ]);
  assert.match(container.textContent, /Choose a PDF, JPEG, PNG, or WebP file/);

  await setFileInputFiles(fileInput, [
    new dom.window.File(
      [new Uint8Array(10 * 1024 * 1024 + 1)],
      "too-large.pdf",
      { type: "application/pdf" }
    ),
  ]);
  assert.match(container.textContent, /Files must be 10 MB or smaller/);

  await setFileInputFiles(fileInput, [
    new dom.window.File(["document"], "document.pdf", {
      type: "application/pdf",
    }),
  ]);
  assert.match(container.textContent, /document\.pdf/);
  const removeButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Remove"
  );
  await act(async () => removeButton.click());
  assert.doesNotMatch(container.textContent, /document\.pdf/);
  assert.equal(
    Array.from(container.querySelectorAll("button")).find((button) =>
      button.textContent.includes("Upload attachment")
    ).disabled,
    true
  );
  await unmount();
});

test.skip("attachment picker matches supported file extensions with MIME types", async () => {
  dom.window.sessionStorage.clear();
  globalThis.fetch = async () =>
    jsonResponse(assignment({ status: "ACCEPTED" }));

  await render(createDetailHarness());
  await flushReact();
  const fileInput = container.querySelector('input[type="file"]');
  const cases = [
    { name: "payload.exe", type: "image/png", accepted: false },
    { name: "photo.png", type: "application/pdf", accepted: false },
    { name: "photo.png", type: "", accepted: true },
    { name: "report.pdf", type: "application/pdf", accepted: true },
    { name: "photo.jpg", type: "image/jpeg", accepted: true },
    { name: "diagram.webp", type: "image/webp", accepted: true },
  ];

  for (const { name, type, accepted } of cases) {
    await setFileInputFiles(fileInput, [
      new dom.window.File(["file contents"], name, { type }),
    ]);
    if (accepted) {
      assert.match(container.textContent, new RegExp(name.replace(".", "\\.")));
      assert.doesNotMatch(
        container.textContent,
        /Choose a PDF, JPEG, PNG, or WebP file/
      );
    } else {
      assert.match(
        container.textContent,
        /Choose a PDF, JPEG, PNG, or WebP file/
      );
      assert.doesNotMatch(container.textContent, new RegExp(name));
    }
  }

  await unmount();
});

test.skip("attachment upload is available only in accepted and in-progress states", async () => {
  for (const status of [
    "ASSIGNED",
    "ACCEPTED",
    "IN_PROGRESS",
    "WORK_COMPLETED",
  ]) {
    dom.window.sessionStorage.clear();
    globalThis.fetch = async () => jsonResponse(assignment({ status }));

    await render(createDetailHarness());
    await flushReact();
    assert.match(container.textContent, /Attachments/);
    assert.equal(
      Boolean(container.querySelector('input[type="file"]')),
      ["ACCEPTED", "IN_PROGRESS"].includes(status)
    );
    await unmount();
  }
});

test.skip("attachment upload shows loading, prevents duplicate submissions, and reports failure", async () => {
  dom.window.sessionStorage.clear();
  const uploadResponse = createDeferred();
  let uploadCount = 0;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    if ((options.method || "GET") === "GET") {
      return jsonResponse(assignment({ status: "ACCEPTED" }));
    }
    uploadCount += 1;
    return uploadResponse.promise;
  };

  await render(createDetailHarness());
  await flushReact();
  const fileInput = container.querySelector('input[type="file"]');
  await setFileInputFiles(fileInput, [
    new dom.window.File(["proof"], "proof.pdf", {
      type: "application/pdf",
    }),
  ]);
  const uploadButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Upload attachment")
  );

  await act(async () => {
    uploadButton.click();
    uploadButton.click();
    await Promise.resolve();
  });
  assert.equal(uploadCount, 1);
  assert.match(container.textContent, /Uploading\.\.\./);
  assert.equal(uploadButton.disabled, true);

  await act(async () => {
    uploadResponse.resolve(jsonResponse({ detail: "Server error" }, 500));
    await uploadResponse.promise;
    await Promise.resolve();
  });
  await flushReact();
  assert.match(container.textContent, /Unable to upload this attachment/);
  await unmount();
});

test("root routing keeps Worker and Admin applications and authentication isolated", async () => {
  await unmount();
  dom.window.sessionStorage.clear();
  dom.window.localStorage.clear();
  dom.window.localStorage.setItem("admin_token", "admin-only-token");

  const storage = dom.window.localStorage;
  const originalGetItem = storage.getItem;
  const originalGlobalStorage = Object.getOwnPropertyDescriptor(
    globalThis,
    "localStorage"
  );
  let adminTokenReads = 0;
  Object.defineProperty(storage, "getItem", {
    configurable: true,
    value(key) {
      if (key === "admin_token") adminTokenReads += 1;
      return originalGetItem.call(this, key);
    },
  });
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: storage,
  });

  try {
    await render(createRootHarness("/worker/login"));
    await flushReact();
    assert.match(container.textContent, /Sign in to your workspace/);
    assert.equal(adminTokenReads, 0);
    assert.equal(originalGetItem.call(storage, "admin_token"), "admin-only-token");
    await unmount();

    storage.removeItem("admin_token");
    await render(createAdminRootHarness("/admin"));
    await flushReact();
    assert.match(document.body.textContent, /Admin Login/);
    await unmount();

    const readsAfterAdminUnmount = adminTokenReads;
    await render(createRootHarness("/worker/login"));
    await flushReact();
    assert.match(container.textContent, /Sign in to your workspace/);
    assert.equal(adminTokenReads, readsAfterAdminUnmount);
    assert.equal(originalGetItem.call(storage, "admin_token"), null);
    await unmount();
  } finally {
    delete storage.getItem;
    await unmount();
    if (originalGlobalStorage) {
      Object.defineProperty(
        globalThis,
        "localStorage",
        originalGlobalStorage
      );
    } else {
      delete globalThis.localStorage;
    }
  }
});

test("RootRoutes matches Worker login and OTP paths under the Worker parent route", async () => {
  dom.window.sessionStorage.clear();

  await render(createRootHarness("/worker/login"));
  await flushReact();
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();

  await render(createRootHarness("/worker/verify-otp"));
  await flushReact();
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();

  dom.window.sessionStorage.setItem("worker_pending_phone", profile.phone_number);
  dom.window.sessionStorage.setItem("worker_otp_requested_at", "1234");
  await render(createRootHarness("/worker/verify-otp"));
  await flushReact();
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();

  dom.window.sessionStorage.setItem(
    "worker_login_request_id",
    "worker-login-request"
  );
  await render(createRootHarness("/worker/verify-otp"));
  await flushReact();
  assert.match(container.textContent, /Enter your OTP/);
  await unmount();
  dom.window.sessionStorage.clear();
});

test("RootRoutes protects assignments and redirects unknown Worker paths", async () => {
  dom.window.sessionStorage.clear();

  await render(createRootHarness("/worker/assignments"));
  await flushReact();
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();

  await render(createRootHarness("/worker/unknown"));
  await flushReact();
  assert.match(container.textContent, /Sign in to your workspace/);
  await unmount();

  dom.window.sessionStorage.setItem(
    "worker_access_token",
    "worker-session-token"
  );
  globalThis.fetch = async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/worker/me") return jsonResponse(profile);
    if (path === "/api/worker/assignments") {
      return jsonResponse({
        items: [],
        total: 0,
        page: 1,
        page_size: 20,
      });
    }
    throw new Error(`Unexpected request: ${path}`);
  };

  await render(createRootHarness("/worker/assignments"));
  await flushReact();
  assert.match(container.textContent, /My assignments/);
  await unmount();

  await render(createRootHarness("/worker/unknown"));
  await flushReact();
  assert.match(container.textContent, /My assignments/);
  await unmount();
  dom.window.sessionStorage.clear();
});
