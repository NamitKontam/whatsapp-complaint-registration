import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { createServer } from "vite";

let server;
let createRoot;
let AuthProvider;
let ComplaintDetailPage;
let dom;
let container;
let root;
let originalFetch;
let originalGlobals;

const complaintDetail = {
  complaint_number: "CMP-1",
  customer_name: "Test Customer",
  whatsapp_number: "+12025550123",
  status: "SUBMITTED",
  timeline: [],
};

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function routeFetch({ detailStatus = 200 } = {}) {
  return async (input, options = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      return jsonResponse({
        id: "admin-1",
        name: "Test Admin",
        role: "SUPER_ADMIN",
        is_active: true,
      });
    }
    if (path === "/api/admin/complaints/complaint-1") {
      return jsonResponse(
        detailStatus === 200
          ? complaintDetail
          : { detail: "Server is unavailable" },
        detailStatus
      );
    }
    if (path === "/api/admin/complaints/complaint-1/status") {
      return jsonResponse({ detail: "Status update unavailable" }, 503);
    }
    if (path === "/api/admin/complaints/complaint-1/history") {
      return jsonResponse({ items: [] });
    }
    if (
      path ===
      "/api/admin/complaints/complaint-1/worker-assignments"
    ) {
      return jsonResponse({ items: [], total: 0 });
    }
    return jsonResponse({});
  };
}

async function flushReact() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

async function renderComplaintPage(fetchMock) {
  globalThis.fetch = fetchMock;
  dom.window.localStorage.clear();
  dom.window.localStorage.setItem("admin_token", "admin-test-token");
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  await act(async () => {
    root.render(
      createElement(
        AuthProvider,
        null,
        createElement(ComplaintDetailPage, {
          complaintId: "complaint-1",
          onBack() {},
        })
      )
    );
  });
  await flushReact();
}

async function unmount() {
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
  ({ createRoot } = await import("react-dom/client"));
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const [auth, complaintPage] = await Promise.all([
    server.ssrLoadModule("/src/context/AuthContext.jsx"),
    server.ssrLoadModule("/src/pages/ComplaintDetailPage.jsx"),
  ]);
  AuthProvider = auth.AuthProvider;
  ComplaintDetailPage = complaintPage.default;
});

after(async () => {
  await unmount();
  if (server) await server.close();
  globalThis.fetch = originalFetch;
  for (const [key, descriptor] of originalGlobals) {
    if (descriptor) {
      Object.defineProperty(globalThis, key, descriptor);
    } else {
      delete globalThis[key];
    }
  }
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom.window.close();
});

test("complaint detail request failures show an error and retry action", async () => {
  await renderComplaintPage(routeFetch({ detailStatus: 503 }));

  assert.match(container.textContent, /Unable to load complaint details/);
  assert.ok(
    Array.from(container.querySelectorAll("button")).some((button) =>
      button.textContent.includes("Retry complaint details")
    )
  );
  assert.doesNotMatch(container.innerHTML, /animate-pulse/);
  await unmount();
});

test("complaint detail retry recovers after an initial request failure", async () => {
  const defaultFetch = routeFetch();
  let detailRequests = 0;
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/complaints/complaint-1") {
      detailRequests += 1;
      if (detailRequests === 1) {
        return jsonResponse({ detail: "Server is unavailable" }, 503);
      }
    }
    return defaultFetch(input, options);
  };
  await renderComplaintPage(fetchMock);

  const retryButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Retry complaint details")
  );
  assert.ok(retryButton);
  await act(async () => retryButton.click());
  await flushReact();

  assert.equal(detailRequests, 2);
  assert.match(container.textContent, /CMP-1/);
  assert.doesNotMatch(
    container.textContent,
    /Unable to load complaint details/
  );
  await unmount();
});

test("status update failures remain visible in the confirmation modal", async () => {
  await renderComplaintPage(routeFetch());
  const statusSelect = container.querySelector(
    'select[aria-label="Complaint status"]'
  );
  assert.ok(statusSelect);
  statusSelect.value = "UNDER_REVIEW";
  await act(async () => {
    statusSelect.dispatchEvent(
      new dom.window.Event("change", { bubbles: true })
    );
  });

  const updateButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Update Status")
  );
  assert.ok(updateButton);
  await act(async () => updateButton.click());
  const confirmButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent === "Confirm"
  );
  assert.ok(confirmButton);
  await act(async () => confirmButton.click());
  await flushReact();

  assert.match(
    container.textContent,
    /Unable to update complaint status\. Please try again\./
  );
  assert.match(container.textContent, /Confirm Status Update/);
  await unmount();
});
