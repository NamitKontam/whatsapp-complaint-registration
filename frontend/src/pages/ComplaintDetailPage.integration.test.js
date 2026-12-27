import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement, StrictMode } from "react";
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
  id: "complaint-1",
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

function routeFetch({
  detailStatus = 200,
  role = "ADMIN",
  classificationStatus = 200,
  assignmentItems = [],
  attachmentStatus = 200,
} = {}) {
  return async (input, options = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path === "/api/admin/auth/me") {
      return jsonResponse({
        id: "admin-1",
        name: "Test Admin",
        role,
        is_active: true,
      });
    }
    if (path === "/api/admin/departments") {
      return jsonResponse({
        items: [
          { id: "department-1", name: "Public Works", is_active: true },
        ],
        total: 1,
        page_size: 100,
      });
    }
    if (path === "/api/admin/departments/department-1/categories") {
      return jsonResponse({
        items: [
          {
            department_id: "department-1",
            category_id: "category-1",
            category_name: "Road damage",
            is_active: true,
            category_is_active: true,
          },
        ],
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
    if (
      path ===
      "/api/admin/complaints/complaint-1/classification"
    ) {
      return jsonResponse(
        classificationStatus === 200
          ? {
              id: "complaint-1",
              department_id: "department-1",
              category_id: "category-1",
              status: "SUBMITTED",
            }
          : { detail: "Classification is invalid" },
        classificationStatus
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
      return jsonResponse({
        items: assignmentItems,
        total: assignmentItems.length,
      });
    }
    if (/\/worker-assignments\/[^/]+\/attachments$/.test(path)) {
      return jsonResponse(
        attachmentStatus === 200 ? [] : { detail: "Storage unavailable" },
        attachmentStatus
      );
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

async function renderComplaintPage(fetchMock, { strictMode = false } = {}) {
  globalThis.fetch = fetchMock;
  dom.window.localStorage.clear();
  dom.window.localStorage.setItem("admin_token", "admin-test-token");
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  const page = createElement(
    AuthProvider,
    null,
    createElement(ComplaintDetailPage, {
      complaintId: "complaint-1",
      onBack() {},
    })
  );
  await act(async () => {
    root.render(strictMode ? createElement(StrictMode, null, page) : page);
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

test("Super Admins can classify a complaint in place under Strict Mode", async () => {
  const defaultFetch = routeFetch({ role: "SUPER_ADMIN" });
  let classificationCall;
  const fetchMock = async (input, options) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/classification")) {
      classificationCall = {
        method: options.method,
        body: JSON.parse(options.body),
      };
    }
    return defaultFetch(input, options);
  };
  await renderComplaintPage(fetchMock, { strictMode: true });

  const departmentSelect = container.querySelector(
    'select[aria-label="Classification department"]'
  );
  assert.ok(departmentSelect);
  departmentSelect.value = "department-1";
  await act(async () => {
    departmentSelect.dispatchEvent(
      new dom.window.Event("change", { bubbles: true })
    );
  });
  await flushReact();

  const categorySelect = container.querySelector(
    'select[aria-label="Complaint category"]'
  );
  assert.ok(categorySelect);
  categorySelect.value = "category-1";
  await act(async () => {
    categorySelect.dispatchEvent(
      new dom.window.Event("change", { bubbles: true })
    );
  });
  await flushReact();

  const saveButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Save classification")
  );
  assert.ok(saveButton);
  await act(async () => saveButton.click());
  await flushReact();

  assert.deepEqual(classificationCall, {
    method: "PATCH",
    body: {
      department_id: "department-1",
      category_id: "category-1",
    },
  });
  assert.match(container.textContent, /Complaint classification saved/);
  assert.match(container.textContent, /Department for selected category: Public Works/);
  assert.match(container.textContent, /Road damage/);
  assert.match(container.textContent, /CMP-1/);
  assert.ok(container.querySelector('select[aria-label="Complaint category"]'));
  await unmount();
});

test("Department Admins see classification as read-only", async () => {
  await renderComplaintPage(routeFetch({ role: "ADMIN" }));

  assert.match(container.textContent, /Classification/);
  assert.match(container.textContent, /Unclassified/);
  assert.match(container.textContent, /Not classified/);
  assert.equal(
    container.querySelector('select[aria-label="Classification department"]'),
    null
  );
  assert.equal(
    container.querySelector('select[aria-label="Complaint category"]'),
    null
  );
  assert.equal(
    Array.from(container.querySelectorAll("button")).some((button) =>
      button.textContent.includes("Save classification")
    ),
    false
  );
  await unmount();
});

test("classification validation errors stay on the details page", async () => {
  await renderComplaintPage(
    routeFetch({ role: "SUPER_ADMIN", classificationStatus: 422 })
  );
  assert.match(
    container.textContent,
    /Select an active department and category before saving/
  );

  const departmentSelect = container.querySelector(
    'select[aria-label="Classification department"]'
  );
  departmentSelect.value = "department-1";
  await act(async () => {
    departmentSelect.dispatchEvent(
      new dom.window.Event("change", { bubbles: true })
    );
  });
  await flushReact();

  const categorySelect = container.querySelector(
    'select[aria-label="Complaint category"]'
  );
  categorySelect.value = "category-1";
  await act(async () => {
    categorySelect.dispatchEvent(
      new dom.window.Event("change", { bubbles: true })
    );
  });
  await flushReact();

  const saveButton = Array.from(container.querySelectorAll("button")).find(
    (button) => button.textContent.includes("Save classification")
  );
  await act(async () => saveButton.click());
  await flushReact();

  assert.match(container.textContent, /Classification is invalid/);
  assert.match(container.textContent, /CMP-1/);
  assert.doesNotMatch(container.textContent, /Complaint classification saved/);
  await unmount();
});

test("Super Admins can view assignment attachments without management actions", async () => {
  const assignment = {
    id: "assignment-1",
    complaint_id: "complaint-1",
    worker_id: "worker-1",
    worker_name: "Field Worker",
    worker_phone_number: "+12025550123",
    department_id: "department-1",
    department_name: "Public Works",
    assigned_by_admin_id: "admin-1",
    assigned_by_admin_name: "Test Admin",
    status: "ISSUE_REPORTED",
    is_current: true,
    assigned_at: "2026-12-20T10:00:00Z",
    accepted_at: null,
    started_at: null,
    completed_at: null,
    issue_reported_at: "2026-12-21T10:00:00Z",
    issue_description: "A replacement part is needed.",
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-21T10:00:00Z",
  };
  await renderComplaintPage(
    routeFetch({
      role: "SUPER_ADMIN",
      assignmentItems: [assignment],
      attachmentStatus: 503,
    })
  );

  assert.match(container.textContent, /Worker assignment/);
  assert.match(container.textContent, /Assignment history/);
  assert.match(container.textContent, /Field Worker/);
  assert.match(container.textContent, /Attachments/);
  assert.match(container.textContent, /temporarily unavailable/);
  assert.doesNotMatch(container.textContent, /Active Worker in/);
  assert.doesNotMatch(container.textContent, /Request rework/);
  assert.equal(
    Array.from(container.querySelectorAll("button")).some((button) =>
      button.textContent.includes("Assign Worker")
    ),
    false
  );
  await unmount();
});
