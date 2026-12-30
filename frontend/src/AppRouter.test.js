import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { createServer } from "vite";

let server;
let RootApplication;
let dom;
let root;
let container;
let originalFetch;
let originalGlobals;

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

async function flushReact() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 10));
  });
}

async function mountApp(fetchMock, url, token = null) {
  dom.reconfigure({ url: `http://localhost${url}` });
  dom.window.history.replaceState({}, "", url);
  dom.window.localStorage.clear();
  if (token) {
    dom.window.localStorage.setItem("admin_token", token);
  }
  globalThis.fetch = fetchMock;
  container = document.createElement("div");
  document.body.append(container);
  const { createRoot } = await import("react-dom/client");
  root = createRoot(container);
  await act(async () => {
    root.render(createElement(RootApplication));
  });
  await flushReact();
}

async function unmountApp() {
  if (root) {
    await act(async () => root.unmount());
    root = null;
  }
  container?.remove();
  container = null;
}

before(async () => {
  originalFetch = globalThis.fetch;
  originalGlobals = new Map(
    ["window", "document", "navigator", "localStorage", "HTMLElement"].map(
      (key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]
    )
  );
  dom = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost/",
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
  ({ default: RootApplication } = await server.ssrLoadModule(
    "/src/AppRouter.jsx"
  ));
});

after(async () => {
  await unmountApp();
  if (server) await server.close();
  globalThis.fetch = originalFetch;
  for (const [key, descriptor] of originalGlobals) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom.window.close();
});

function defaultFetch() {
  return async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      return jsonResponse({
        id: "admin-1",
        name: "Admin",
        role: "ADMIN",
        is_active: true,
      });
    }
    if (path === "/api/admin/dashboard/summary") {
      return jsonResponse({
        total_complaints: 0,
        submitted: 0,
        under_review: 0,
        resolved: 0,
        rejected: 0,
        recent_complaints: [],
      });
    }
    if (/^\/api\/admin\/complaints\/[0-9a-f-]{36}$/.test(path)) {
      return jsonResponse({
        id: path.split("/").pop(),
        complaint_number: "CMP-TEST-1",
        customer_name: "Customer",
        whatsapp_profile_name: null,
        department_id: null,
        department_name: null,
        category_id: null,
        category_name: null,
        assigned_admin_id: null,
        assigned_admin_name: null,
        status: "SUBMITTED",
        messages: [],
        timeline: [],
      });
    }
    if (path === "/api/admin/complaints") {
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 10 });
    }
    if (path.includes("/api/admin/complaints/")) {
      return jsonResponse({ detail: "Complaint unavailable" }, 404);
    }
    if (path === "/api/admin/auth/login") {
      return jsonResponse({ access_token: "admin-access" });
    }
    return jsonResponse({ detail: "Unexpected request" }, 500);
  };
}

test("unauthenticated direct complaint URL renders login and preserves URL", async () => {
  const complaintId = "550e8400-e29b-41d4-a716-446655440000";
  await mountApp(defaultFetch(), `/complaints/${complaintId}`);

  assert.equal(dom.window.location.pathname, `/complaints/${complaintId}`);
  assert.match(container.textContent, /Admin Login/);
  await unmountApp();
});

test("successful login redirects to the originally requested complaint", async () => {
  const complaintId = "550e8400-e29b-41d4-a716-446655440000";
  await mountApp(defaultFetch(), `/complaints/${complaintId}`);

  const email = container.querySelector('input[type="email"]');
  const password = container.querySelector('input[type="password"]');
  const form = container.querySelector("form");
  const setValue = Object.getOwnPropertyDescriptor(
    dom.window.HTMLInputElement.prototype,
    "value"
  ).set;

  await act(async () => {
    setValue.call(email, "admin@example.com");
    email.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    setValue.call(password, "password");
    password.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    form.dispatchEvent(
      new dom.window.Event("submit", { bubbles: true, cancelable: true })
    );
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, `/complaints/${complaintId}`);
  await unmountApp();
});

test("authenticated direct complaint URL stays on the detail route", async () => {
  const complaintId = "550e8400-e29b-41d4-a716-446655440000";
  let detailRequest = null;
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (/^\/api\/admin\/complaints\/[0-9a-f-]{36}$/.test(path)) {
      detailRequest = path;
      return defaultFetch()(input, options);
    }
    return defaultFetch()(input, options);
  };
  await mountApp(fetchMock, `/complaints/${complaintId}`, "admin-token");

  assert.equal(dom.window.location.pathname, `/complaints/${complaintId}`);
  assert.equal(detailRequest, `/api/admin/complaints/${complaintId}`);
  await flushReact();
  assert.match(container.textContent, /CMP-TEST-1/);
  await unmountApp();
});

test("View all Recent Complaints updates the URL to /complaints", async () => {
  await mountApp(defaultFetch(), "/", "admin-token");

  await flushReact();
  const viewAll = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent?.trim().toLowerCase() === "view all"
  );
  assert.ok(viewAll);

  await act(async () => {
    viewAll.dispatchEvent(
      new dom.window.MouseEvent("click", { bubbles: true })
    );
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, "/complaints");
  assert.match(container.textContent, /Complaints/);
  await unmountApp();
});

test("Worker login renders without triggering Admin authentication", async () => {
  let adminProfileRequests = 0;
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      adminProfileRequests += 1;
    }
    if (path === "/api/worker/me") {
      return jsonResponse({ detail: "No Worker session" }, 401);
    }
    return defaultFetch()(input, options);
  };

  dom.window.sessionStorage.clear();
  await mountApp(fetchMock, "/worker/login", "admin-token");

  assert.equal(adminProfileRequests, 0);
  assert.match(container.textContent, /Sign in to your workspace/);
  assert.ok(container.querySelector('input[aria-label="Phone number"]'));
  assert.ok(
    Array.from(container.querySelectorAll("button")).some((button) =>
      button.textContent.includes("Request OTP")
    )
  );
  await unmountApp();
});

for (const { role, path } of [
  {
    role: "ADMIN",
    path: "/complaints/550e8400-e29b-41d4-a716-446655440000",
  },
  { role: "SUPER_ADMIN", path: "/" },
]) {
  test(`${role} logout requires confirmation and returns to login`, async () => {
    let logoutRequests = 0;
    const fetchMock = async (input, options) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path === "/api/admin/auth/me") {
        return jsonResponse({
          id: "admin-1",
          name: role === "ADMIN" ? "Department Admin" : "Super Admin",
          role,
          is_active: true,
        });
      }
      if (path === "/api/admin/auth/logout") {
        logoutRequests += 1;
        return jsonResponse({ message: "Logged out" });
      }
      return defaultFetch()(input, options);
    };

    const originalBodyOverflow = document.body.style.overflow;
    await mountApp(fetchMock, path, "admin-token");
    const logoutButton = container.querySelector(
      'button[aria-label="Logout"]'
    );
    assert.ok(logoutButton);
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
    await act(async () => {
      Array.from(dialog.querySelectorAll("button"))
        .find((button) => button.textContent.trim() === "Cancel")
        .click();
    });
    await flushReact();
    assert.equal(document.querySelector('[role="dialog"]'), null);
    assert.equal(document.body.style.overflow, originalBodyOverflow);
    assert.equal(dom.window.localStorage.getItem("admin_token"), "admin-token");
    assert.equal(logoutRequests, 0);
    assert.doesNotMatch(container.textContent, /Admin Login/);
    assert.equal(dom.window.location.pathname, path);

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
    assert.equal(logoutRequests, 1);
    assert.equal(dom.window.localStorage.getItem("admin_token"), null);
    assert.match(container.textContent, /Admin Login/);
    assert.doesNotMatch(container.textContent, /Department Admin|Super Admin/);
    assert.equal(dom.window.location.pathname, path);

    await act(async () => {
      dom.window.history.pushState({}, "", "/complaints");
      dom.window.dispatchEvent(new dom.window.PopStateEvent("popstate"));
    });
    await flushReact();
    assert.match(container.textContent, /Admin Login/);
    await unmountApp();
  });
}

test("Admin navigation does not remount the AuthProvider", async () => {
  let profileRequests = 0;
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      profileRequests += 1;
      return jsonResponse({
        id: "admin-1",
        name: "Admin",
        role: "ADMIN",
        is_active: true,
      });
    }
    return defaultFetch()(input, options);
  };
  await mountApp(fetchMock, "/", "admin-token");

  assert.equal(profileRequests, 1);
  await act(async () => {
    dom.window.history.pushState(
      {},
      "",
      "/complaints/550e8400-e29b-41d4-a716-446655440000"
    );
    dom.window.dispatchEvent(new dom.window.PopStateEvent("popstate"));
  });
  await flushReact();
  assert.equal(profileRequests, 1);

  await act(async () => {
    dom.window.history.pushState({}, "", "/complaints");
    dom.window.dispatchEvent(new dom.window.PopStateEvent("popstate"));
  });
  await flushReact();
  assert.equal(profileRequests, 1);

  await unmountApp();
});

test("sidebar navigation clears a direct complaint route and browser history restores it", async () => {
  const complaintId = "550e8400-e29b-41d4-a716-446655440000";
  await mountApp(
    defaultFetch(),
    `/complaints/${complaintId}`,
    "admin-token"
  );

  await flushReact();
  assert.equal(dom.window.location.pathname, `/complaints/${complaintId}`);
  assert.match(container.textContent, /CMP-TEST-1/);

  const myAccountButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent?.trim() === "My Account"
  );
  assert.ok(myAccountButton);

  await act(async () => {
    myAccountButton.dispatchEvent(
      new dom.window.MouseEvent("click", { bubbles: true })
    );
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, "/my-account");
  assert.doesNotMatch(container.textContent, /CMP-TEST-1/);

  await act(async () => {
    dom.window.history.back();
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, `/complaints/${complaintId}`);
  assert.match(container.textContent, /CMP-TEST-1/);

  await act(async () => {
    dom.window.history.forward();
    await new Promise((resolve) => setTimeout(resolve, 30));
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, "/my-account");
  assert.doesNotMatch(container.textContent, /CMP-TEST-1/);
  await unmountApp();
});

test("login with no requested complaint keeps the default root behavior", async () => {
  await mountApp(defaultFetch(), "/");

  const email = container.querySelector('input[type="email"]');
  const password = container.querySelector('input[type="password"]');
  const form = container.querySelector("form");
  const setValue = Object.getOwnPropertyDescriptor(
    dom.window.HTMLInputElement.prototype,
    "value"
  ).set;

  await act(async () => {
    setValue.call(email, "admin@example.com");
    email.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    setValue.call(password, "password");
    password.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    form.dispatchEvent(
      new dom.window.Event("submit", { bubbles: true, cancelable: true })
    );
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, "/");
  await unmountApp();
});

test("logging in as an Admin after a Super Admin logout returns to the dashboard", async () => {
  let currentRole = "SUPER_ADMIN";
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      return jsonResponse({
        id: "admin-1",
        name: currentRole === "ADMIN" ? "Department Admin" : "Super Admin",
        role: currentRole,
        is_active: true,
      });
    }
    if (path === "/api/admin/auth/logout") {
      return jsonResponse({ message: "Logged out" });
    }
    if (path === "/api/admin/auth/login") {
      currentRole = "ADMIN";
      return jsonResponse({ access_token: "admin-access" });
    }
    return defaultFetch()(input, options);
  };
  await mountApp(fetchMock, "/admin-management", "super-admin-token");

  const logoutButton = container.querySelector(
    'button[aria-label="Logout"]'
  );
  assert.ok(logoutButton);
  await act(async () => logoutButton.click());
  await flushReact();
  const dialog = document.querySelector('[role="dialog"]');
  const confirmButton = Array.from(dialog.querySelectorAll("button")).find(
    (button) => button.textContent.trim() === "Log out"
  );
  await act(async () => confirmButton.click());
  await flushReact();

  assert.match(container.textContent, /Admin Login/);
  assert.equal(dom.window.location.pathname, "/admin-management");

  const email = container.querySelector('input[type="email"]');
  const password = container.querySelector('input[type="password"]');
  const form = container.querySelector("form");
  const setValue = Object.getOwnPropertyDescriptor(
    dom.window.HTMLInputElement.prototype,
    "value"
  ).set;
  await act(async () => {
    setValue.call(email, "admin@example.com");
    email.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    setValue.call(password, "password");
    password.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    form.dispatchEvent(
      new dom.window.Event("submit", { bubbles: true, cancelable: true })
    );
  });
  await flushReact();

  assert.equal(dom.window.location.pathname, "/");
  assert.match(container.textContent, /Dashboard Overview/);
  assert.doesNotMatch(container.textContent, /Access denied/);
  await unmountApp();
});
