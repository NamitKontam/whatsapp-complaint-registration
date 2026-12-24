import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { createServer } from "vite";

let server;
let AuthProvider;
let useAuth;
let dom;
let root;
let container;
let auth;
let originalFetch;
let originalGlobals;

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function AuthConsumer() {
  auth = useAuth();
  return null;
}

async function flushReact() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function mountProvider(fetchMock, initialToken = null) {
  globalThis.fetch = fetchMock;
  dom.window.localStorage.clear();
  if (initialToken) {
    dom.window.localStorage.setItem("admin_token", initialToken);
  }
  container = document.createElement("div");
  document.body.append(container);
  const { createRoot } = await import("react-dom/client");
  root = createRoot(container);
  await act(async () => {
    root.render(
      createElement(
        AuthProvider,
        null,
        createElement(AuthConsumer)
      )
    );
  });
  await flushReact();
}

async function unmountProvider() {
  if (root) {
    await act(async () => root.unmount());
    root = null;
  }
  container?.remove();
  container = null;
  auth = null;
}

before(async () => {
  originalFetch = globalThis.fetch;
  originalGlobals = new Map(
    ["window", "document", "navigator", "localStorage", "HTMLElement"].map(
      (key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]
    )
  );
  dom = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost",
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: dom.window.navigator,
  });
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: dom.window.localStorage,
  });
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  ({ AuthProvider, useAuth } = await server.ssrLoadModule(
    "/src/context/AuthContext.jsx"
  ));
});

after(async () => {
  await unmountProvider();
  if (server) await server.close();
  globalThis.fetch = originalFetch;
  for (const [key, descriptor] of originalGlobals) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom.window.close();
});

test("Admin login and logout include cookies and only retain the access token", async () => {
  const requests = [];
  await mountProvider(async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    requests.push({ path, options });
    if (path === "/api/admin/auth/login") {
      return jsonResponse({ access_token: "admin-access", token_type: "bearer" });
    }
    if (path === "/api/admin/auth/me") {
      return jsonResponse({
        id: "admin-1",
        role: "ADMIN",
        is_active: true,
      });
    }
    if (path === "/api/admin/auth/logout") return jsonResponse({ message: "ok" });
    return jsonResponse({ detail: "Unexpected request" }, 500);
  });

  await act(async () => auth.login("admin@example.com", "password"));
  await flushReact();
  assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-access");
  assert.equal(auth.admin.role, "ADMIN");
  const loginRequest = requests.find(
    (request) => request.path === "/api/admin/auth/login"
  );
  assert.equal(loginRequest.options.credentials, "include");
  assert.equal(loginRequest.options.method, "POST");
  assert.deepEqual(JSON.parse(loginRequest.options.body), {
    email: "admin@example.com",
    password: "password",
  });

  await act(async () => auth.logout());
  assert.equal(dom.window.localStorage.getItem("admin_token"), null);
  const logoutRequest = requests.find(
    (request) => request.path === "/api/admin/auth/logout"
  );
  assert.equal(logoutRequest.options.credentials, "include");
  assert.equal(logoutRequest.options.method, "POST");
  assert.equal(
    requests.some((request) =>
      JSON.stringify(request.options.body || {}).includes("refresh_token")
    ),
    false
  );
  await unmountProvider();
});

test("refreshed Admin and Super Admin access tokens update the provider", async () => {
  for (const role of ["ADMIN", "SUPER_ADMIN"]) {
    let profileRequests = 0;
    const requests = [];
    await mountProvider(async (input, options) => {
      const path = new URL(input, "http://localhost").pathname;
      requests.push({ path, options });
      if (path === "/api/admin/auth/me") {
        profileRequests += 1;
        if (profileRequests === 1) {
          return jsonResponse({ detail: "Expired access token" }, 401);
        }
        return jsonResponse({
          id: "admin-1",
          role,
          is_active: true,
        });
      }
      if (path === "/api/admin/auth/refresh") {
        return jsonResponse({ access_token: `refreshed-${role}` });
      }
      return jsonResponse({ detail: "Unexpected request" }, 500);
    }, "expired-access");

    await flushReact();
    assert.equal(auth.token, `refreshed-${role}`);
    assert.equal(auth.admin.role, role);
    assert.equal(
      dom.window.localStorage.getItem("admin_token"),
      `refreshed-${role}`
    );
    const refreshRequest = requests.find(
      (request) => request.path === "/api/admin/auth/refresh"
    );
    assert.equal(refreshRequest.options.credentials, "include");
    assert.ok(
      requests
        .filter((request) => request.path === "/api/admin/auth/me")
        .every((request) => request.options.credentials === "include")
    );
    await unmountProvider();
  }
});

test("a rejected refresh clears the Admin token and provider session", async () => {
  const requests = [];
  await mountProvider(async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    requests.push({ path, options });
    if (path === "/api/admin/auth/me") {
      return jsonResponse({ detail: "Expired access token" }, 401);
    }
    if (path === "/api/admin/auth/refresh") {
      return jsonResponse({ detail: "Refresh session expired" }, 401);
    }
    return jsonResponse({ detail: "Unexpected request" }, 500);
  }, "expired-access");

  await flushReact();
  assert.equal(auth.token, null);
  assert.equal(auth.admin, null);
  assert.equal(dom.window.localStorage.getItem("admin_token"), null);
  assert.equal(
    requests.filter((request) => request.path === "/api/admin/auth/refresh")
      .length,
    1
  );
  assert.equal(
    requests.some((request) => request.path === "/api/admin/auth/logout"),
    false
  );
  await unmountProvider();
});

test("refresh server and network errors keep the Admin session", async () => {
  for (const failure of ["server", "network"]) {
    await mountProvider(async (input) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/admin/auth/me") {
        return jsonResponse({ detail: "Expired access token" }, 401);
      }
      if (path === "/api/admin/auth/refresh") {
        if (failure === "network") throw new TypeError("Network unavailable");
        return jsonResponse({ detail: "Refresh unavailable" }, 503);
      }
      return jsonResponse({ detail: "Unexpected request" }, 500);
    }, "expired-access");

    await flushReact();
    assert.equal(auth.token, "expired-access");
    assert.equal(
      dom.window.localStorage.getItem("admin_token"),
      "expired-access"
    );
    await unmountProvider();
  }
});

test("logout invalidates an in-flight refresh response", async () => {
  let releaseRefresh;
  let markRefreshStarted;
  let simulatedRefreshCookie = "old-session-cookie";
  let cookieAtLogoutRequest;
  const requestOrder = [];
  const refreshResponse = new Promise((resolve) => {
    releaseRefresh = resolve;
  });
  const refreshStarted = new Promise((resolve) => {
    markRefreshStarted = resolve;
  });
  await mountProvider(async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      return jsonResponse({ detail: "Expired access token" }, 401);
    }
    if (path === "/api/admin/auth/refresh") {
      markRefreshStarted();
      return refreshResponse.then((response) => {
        simulatedRefreshCookie = "refreshed-session-cookie";
        requestOrder.push("refresh-settled");
        return response;
      });
    }
    if (path === "/api/admin/auth/logout") {
      cookieAtLogoutRequest = simulatedRefreshCookie;
      simulatedRefreshCookie = null;
      requestOrder.push("logout-request");
      return jsonResponse({ message: "ok" });
    }
    return jsonResponse({ detail: "Unexpected request" }, 500);
  }, "old-access");
  await refreshStarted;

  let logoutPromise;
  await act(async () => {
    logoutPromise = auth.logout();
    await Promise.resolve();
  });
  assert.equal(requestOrder.includes("logout-request"), false);
  releaseRefresh(jsonResponse({ access_token: "stale-refreshed-access" }));
  await act(async () => logoutPromise);
  await flushReact();

  assert.equal(auth.token, null);
  assert.equal(dom.window.localStorage.getItem("admin_token"), null);
  assert.equal(cookieAtLogoutRequest, "refreshed-session-cookie");
  assert.equal(simulatedRefreshCookie, null);
  assert.ok(
    requestOrder.indexOf("refresh-settled") <
      requestOrder.indexOf("logout-request")
  );
  await unmountProvider();
});

test("a successful new login invalidates an older in-flight refresh", async () => {
  let releaseRefresh;
  let markRefreshStarted;
  let profileRequests = 0;
  let simulatedRefreshCookie = "old-session-cookie";
  let cookieAtLoginRequest;
  const requestOrder = [];
  const refreshResponse = new Promise((resolve) => {
    releaseRefresh = resolve;
  });
  const refreshStarted = new Promise((resolve) => {
    markRefreshStarted = resolve;
  });
  await mountProvider(async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      profileRequests += 1;
      if (profileRequests === 1) {
        return jsonResponse({ detail: "Expired access token" }, 401);
      }
      return jsonResponse({
        id: "new-admin",
        role: "ADMIN",
        is_active: true,
      });
    }
    if (path === "/api/admin/auth/refresh") {
      markRefreshStarted();
      return refreshResponse.then((response) => {
        simulatedRefreshCookie = "refreshed-old-session-cookie";
        requestOrder.push("refresh-settled");
        return response;
      });
    }
    if (path === "/api/admin/auth/login") {
      requestOrder.push("login-request");
      cookieAtLoginRequest = simulatedRefreshCookie;
      simulatedRefreshCookie = "new-login-cookie";
      return jsonResponse({ access_token: "new-login-access" });
    }
    return jsonResponse({ detail: "Unexpected request" }, 500);
  }, "old-access");
  await refreshStarted;

  let loginPromise;
  await act(async () => {
    loginPromise = auth.login("new-admin@example.com", "password");
    await Promise.resolve();
  });
  assert.equal(requestOrder.includes("login-request"), false);
  releaseRefresh(jsonResponse({ access_token: "stale-refreshed-access" }));
  await act(async () => loginPromise);
  await flushReact();

  assert.equal(auth.token, "new-login-access");
  assert.equal(
    dom.window.localStorage.getItem("admin_token"),
    "new-login-access"
  );
  assert.equal(auth.admin.role, "ADMIN");
  assert.equal(cookieAtLoginRequest, "refreshed-old-session-cookie");
  assert.equal(simulatedRefreshCookie, "new-login-cookie");
  assert.ok(
    requestOrder.indexOf("refresh-settled") <
      requestOrder.indexOf("login-request")
  );
  await unmountProvider();
});

test("failed in-flight refresh does not block a new login or logout", async () => {
  for (const action of ["login", "logout"]) {
    let rejectRefresh;
    let markRefreshStarted;
    const requestOrder = [];
    const refreshResponse = new Promise((_, reject) => {
      rejectRefresh = reject;
    });
    const refreshStarted = new Promise((resolve) => {
      markRefreshStarted = resolve;
    });
    await mountProvider(async (input) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/admin/auth/me") {
        return jsonResponse({ detail: "Expired access token" }, 401);
      }
      if (path === "/api/admin/auth/refresh") {
        markRefreshStarted();
        return refreshResponse.catch((error) => {
          requestOrder.push("refresh-failed");
          throw error;
        });
      }
      if (path === "/api/admin/auth/login") {
        requestOrder.push("login-request");
        return jsonResponse({ access_token: "new-login-access" });
      }
      if (path === "/api/admin/auth/logout") {
        requestOrder.push("logout-request");
        return jsonResponse({ message: "ok" });
      }
      return jsonResponse({ detail: "Unexpected request" }, 500);
    }, "old-access");
    await refreshStarted;

    let operationPromise;
    await act(async () => {
      operationPromise =
        action === "login"
          ? auth.login("new-admin@example.com", "password")
          : auth.logout();
      await Promise.resolve();
    });
    const requestPath =
      action === "login" ? "login-request" : "logout-request";
    assert.equal(requestOrder.includes(requestPath), false);
    rejectRefresh(new TypeError("Refresh network unavailable"));
    await act(async () => operationPromise);

    assert.ok(
      requestOrder.indexOf("refresh-failed") <
        requestOrder.indexOf(requestPath)
    );
    if (action === "login") {
      assert.equal(auth.token, "new-login-access");
    } else {
      assert.equal(auth.token, null);
    }
    await unmountProvider();
  }
});
