import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement } from "react";
import { JSDOM } from "jsdom";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let createRoot;
let ComplaintRoutingDialog;
let ComplaintDistributionPanel;
let SuperAdminComplaintDistributionControls;
let dom;

const departments = [
  { id: "department-a", name: "Department A", is_active: true },
  { id: "department-b", name: "Department B", is_active: true },
];

const complaintBase = {
  id: "complaint-1",
  complaint_number: "CMP-1",
  status: "SUBMITTED",
  department_id: null,
  department_name: null,
  category_id: null,
  category_name: null,
  assigned_admin_id: null,
  assigned_admin_name: null,
};

function categoryMapping(
  departmentId,
  categoryId,
  {
    name = categoryId,
    isActive = true,
    categoryIsActive = true,
  } = {}
) {
  return {
    id: `mapping-${categoryId}`,
    department_id: departmentId,
    category_id: categoryId,
    category_name: name,
    category_slug: categoryId,
    category_is_active: categoryIsActive,
    is_active: isActive,
    created_at: "2026-12-21T00:00:00Z",
  };
}

function departmentMember(
  adminId,
  {
    name = adminId,
    role = "ADMIN",
    membershipActive = true,
    adminActive = true,
  } = {}
) {
  return {
    id: `membership-${adminId}`,
    department_id: "department-a",
    admin_id: adminId,
    name,
    email: `${adminId}@example.com`,
    role,
    admin_is_active: adminActive,
    is_active: membershipActive,
    created_by_admin_id: null,
    created_at: "2026-12-21T00:00:00Z",
  };
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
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

function memberList(items = []) {
  return {
    items,
    total: items.length,
    page: 1,
    page_size: 100,
  };
}

function makeRoutingFetch({
  categoriesByDepartment = {},
  membersByDepartment = {},
  onMutation = () => jsonResponse({ ok: true }),
  calls = [],
}) {
  return async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    const method = options.method || "GET";

    const categoryMatch = url.pathname.match(
      /^\/api\/admin\/departments\/([^/]+)\/categories$/
    );
    if (method === "GET" && categoryMatch) {
      calls.push({ path: url.pathname, search: url.search, method, options });
      return jsonResponse({
        department_id: categoryMatch[1],
        items: categoriesByDepartment[categoryMatch[1]] || [],
      });
    }

    const memberMatch = url.pathname.match(
      /^\/api\/admin\/departments\/([^/]+)\/members$/
    );
    if (method === "GET" && memberMatch) {
      calls.push({ path: url.pathname, search: url.search, method, options });
      return jsonResponse(
        memberList(membersByDepartment[memberMatch[1]] || [])
      );
    }

    calls.push({ path: url.pathname, search: url.search, method, options });
    return onMutation({ path: url.pathname, method, options });
  };
}

async function mount(Component, props) {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(createElement(Component, props));
  });
  return {
    container,
    async unmount() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

async function flushReact() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

async function changeSelect(container, label, value) {
  await act(async () => {
    const select = container.querySelector(
      `select[aria-label="${label}"]`
    );
    assert.ok(select, `expected select "${label}"`);
    select.value = value;
    select.dispatchEvent(new window.Event("change", { bubbles: true }));
    await Promise.resolve();
  });
  await flushReact();
}

async function submitForm(container, selector) {
  await act(async () => {
    const form = container.querySelector(selector);
    assert.ok(form, `expected form "${selector}"`);
    form.dispatchEvent(
      new window.Event("submit", { bubbles: true, cancelable: true })
    );
    await Promise.resolve();
  });
}

async function submitFormTwice(container, selector) {
  await act(async () => {
    const form = container.querySelector(selector);
    assert.ok(form, `expected form "${selector}"`);
    for (let attempt = 0; attempt < 2; attempt += 1) {
      form.dispatchEvent(
        new window.Event("submit", { bubbles: true, cancelable: true })
      );
    }
    await Promise.resolve();
  });
}

function optionValues(container, label) {
  return Array.from(
    container.querySelector(`select[aria-label="${label}"]`).options,
    (option) => option.value
  );
}

function selectedValue(container, label) {
  return container.querySelector(`select[aria-label="${label}"]`).value;
}

let originalFetch;
let originalNavigator;
let originalActEnvironment;

before(async () => {
  originalFetch = globalThis.fetch;
  originalNavigator = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  originalActEnvironment = globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost",
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.Event = dom.window.Event;
  globalThis.MouseEvent = dom.window.MouseEvent;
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
  const [routing, distribution, superAdminControls] = await Promise.all([
    server.ssrLoadModule("/src/components/ComplaintRoutingDialog.jsx"),
    server.ssrLoadModule("/src/components/ComplaintDistributionPanel.jsx"),
    server.ssrLoadModule(
      "/src/components/SuperAdminComplaintDistributionControls.jsx"
    ),
  ]);
  ComplaintRoutingDialog = routing.default;
  ComplaintDistributionPanel = distribution.default;
  SuperAdminComplaintDistributionControls = superAdminControls.default;
});

after(async () => {
  if (server) await server.close();
  dom?.window.close();
  globalThis.fetch = originalFetch;
  delete globalThis.window;
  delete globalThis.document;
  delete globalThis.HTMLElement;
  delete globalThis.Event;
  delete globalThis.MouseEvent;
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  if (originalNavigator) {
    Object.defineProperty(globalThis, "navigator", originalNavigator);
  } else {
    delete globalThis.navigator;
  }
});

function dialogProps(overrides = {}) {
  return {
    complaint: { ...complaintBase },
    departments,
    token: "admin-token",
    onClose() {},
    onRefresh() {},
    onSuccess() {},
    onUnauthorized() {},
    ...overrides,
  };
}

test("selecting a department loads its categories and members using API shapes", async () => {
  const calls = [];
  globalThis.fetch = makeRoutingFetch({
    calls,
    categoriesByDepartment: {
      "department-a": [
        categoryMapping("department-a", "category-active", {
          name: "Active category",
        }),
        categoryMapping("department-a", "category-inactive-mapping", {
          isActive: false,
        }),
        categoryMapping("department-a", "category-inactive", {
          categoryIsActive: false,
        }),
      ],
    },
    membersByDepartment: {
      "department-a": [
        departmentMember("admin-active", { name: "Active Admin" }),
        departmentMember("admin-inactive-membership", {
          membershipActive: false,
        }),
        departmentMember("admin-inactive-account", { adminActive: false }),
        departmentMember("super-admin", { role: "SUPER_ADMIN" }),
      ],
    },
  });
  const mounted = await mount(
    ComplaintRoutingDialog,
    dialogProps()
  );
  try {
    assert.equal(calls.length, 0);
    await changeSelect(
      mounted.container,
      "Classification department",
      "department-a"
    );

    assert.ok(
      calls.some(
        (call) =>
          call.method === "GET" &&
          call.path === "/api/admin/departments/department-a/categories"
      )
    );
    assert.ok(
      calls.some(
        (call) =>
          call.method === "GET" &&
          call.path === "/api/admin/departments/department-a/members" &&
          call.search === "?page=1&page_size=100"
      )
    );
    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
      "category-active",
    ]);
  } finally {
    await mounted.unmount();
  }

  globalThis.fetch = makeRoutingFetch({
    categoriesByDepartment: {
      "department-a": [
        categoryMapping("department-a", "category-active"),
      ],
    },
    membersByDepartment: {
      "department-a": [
        departmentMember("admin-active", { name: "Active Admin" }),
        departmentMember("admin-inactive-membership", {
          membershipActive: false,
        }),
        departmentMember("admin-inactive-account", { adminActive: false }),
        departmentMember("super-admin", { role: "SUPER_ADMIN" }),
      ],
    },
  });
  const classifiedComplaint = {
    ...complaintBase,
    department_id: "department-a",
    category_id: "category-active",
    assigned_admin_id: "admin-active",
  };
  const classified = await mount(
    ComplaintRoutingDialog,
    dialogProps({ complaint: classifiedComplaint })
  );
  try {
    await flushReact();
    assert.deepEqual(
      optionValues(classified.container, "Responsible Admin"),
      ["", "admin-active"]
    );
    assert.equal(
      selectedValue(classified.container, "Responsible Admin"),
      "admin-active"
    );
  } finally {
    await classified.unmount();
  }
});

test("changing departments clears stale category and Admin selections", async () => {
  globalThis.fetch = makeRoutingFetch({
    categoriesByDepartment: {
      "department-a": [
        categoryMapping("department-a", "category-a"),
      ],
      "department-b": [
        categoryMapping("department-b", "category-b"),
      ],
    },
    membersByDepartment: {
      "department-a": [departmentMember("admin-a")],
      "department-b": [departmentMember("admin-b")],
    },
  });
  const mounted = await mount(
    ComplaintRoutingDialog,
    dialogProps({
      complaint: {
        ...complaintBase,
        department_id: "department-a",
        category_id: "category-a",
        assigned_admin_id: "admin-a",
      },
    })
  );
  try {
    await flushReact();
    assert.equal(
      selectedValue(mounted.container, "Complaint category"),
      "category-a"
    );
    assert.equal(
      selectedValue(mounted.container, "Responsible Admin"),
      "admin-a"
    );

    await changeSelect(
      mounted.container,
      "Classification department",
      "department-b"
    );

    assert.equal(
      selectedValue(mounted.container, "Complaint category"),
      ""
    );
    assert.equal(
      selectedValue(mounted.container, "Responsible Admin"),
      ""
    );
    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
      "category-b",
    ]);
  } finally {
    await mounted.unmount();
  }
});

test("a late department response cannot overwrite the latest selection", async () => {
  const lateCategories = createDeferred();
  const latestCategories = createDeferred();
  const calls = [];
  globalThis.fetch = (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push(url.pathname);
    const match = url.pathname.match(
      /^\/api\/admin\/departments\/([^/]+)\/categories$/
    );
    if (match?.[1] === "department-a") return lateCategories.promise;
    if (match?.[1] === "department-b") return latestCategories.promise;
    if (match) {
      return Promise.resolve(
        jsonResponse({
          department_id: match[1],
          items: [
            categoryMapping(match[1], "category-b", {
              name: "Department B category",
            }),
          ],
        })
      );
    }
    if (url.pathname.endsWith("/members")) {
      return Promise.resolve(jsonResponse(memberList([])));
    }
    return Promise.resolve(jsonResponse({}));
  };
  const mounted = await mount(ComplaintRoutingDialog, dialogProps());
  try {
    await changeSelect(
      mounted.container,
      "Classification department",
      "department-a"
    );
    await changeSelect(
      mounted.container,
      "Classification department",
      "department-b"
    );
    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
    ]);

    latestCategories.resolve(
      jsonResponse({
        department_id: "department-b",
        items: [
          categoryMapping("department-b", "category-b", {
            name: "Department B category",
          }),
        ],
      })
    );
    await flushReact();
    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
      "category-b",
    ]);

    lateCategories.resolve(
      jsonResponse({
        department_id: "department-a",
        items: [categoryMapping("department-a", "stale-category")],
      })
    );
    await flushReact();

    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
      "category-b",
    ]);
    assert.ok(
      calls.includes("/api/admin/departments/department-a/categories")
    );
  } finally {
    lateCategories.resolve(jsonResponse({ items: [] }));
    latestCategories.resolve(jsonResponse({ items: [] }));
    await mounted.unmount();
  }
});

test("routing option load errors offer retry and recover", async () => {
  let categoryRequestCount = 0;
  globalThis.fetch = async (input) => {
    const url = new URL(input, "http://localhost");
    if (url.pathname.endsWith("/categories")) {
      categoryRequestCount += 1;
      if (categoryRequestCount === 1) {
        return jsonResponse({ detail: "Category options unavailable" }, 503);
      }
      return jsonResponse({
        department_id: "department-a",
        items: [categoryMapping("department-a", "category-a")],
      });
    }
    if (url.pathname.endsWith("/members")) {
      return jsonResponse(memberList([departmentMember("admin-a")]));
    }
    return jsonResponse({});
  };
  const mounted = await mount(ComplaintRoutingDialog, dialogProps());
  try {
    await changeSelect(
      mounted.container,
      "Classification department",
      "department-a"
    );
    assert.match(
      mounted.container.querySelector('[role="alert"]').textContent,
      /Category options unavailable/
    );
    assert.match(mounted.container.textContent, /Retry loading options/);

    const retryButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent === "Retry loading options");
    await act(async () => {
      retryButton.click();
      await Promise.resolve();
    });
    await flushReact();

    assert.equal(categoryRequestCount, 2);
    assert.deepEqual(optionValues(mounted.container, "Complaint category"), [
      "",
      "category-a",
    ]);
    assert.doesNotMatch(mounted.container.textContent, /Retry loading options/);
  } finally {
    await mounted.unmount();
  }
});

test("classification submits the selected IDs once and refreshes the list on success", async () => {
  const classificationRequest = createDeferred();
  const calls = [];
  let refreshCount = 0;
  let closeCount = 0;
  let successMessage = "";
  globalThis.fetch = makeRoutingFetch({
    calls,
    categoriesByDepartment: {
      "department-a": [
        categoryMapping("department-a", "category-a"),
      ],
    },
    onMutation: () => classificationRequest.promise,
  });
  const mounted = await mount(
    ComplaintRoutingDialog,
    dialogProps({
      onClose: () => {
        closeCount += 1;
      },
      onRefresh: () => {
        refreshCount += 1;
      },
      onSuccess: (message) => {
        successMessage = message;
      },
    })
  );
  try {
    await changeSelect(
      mounted.container,
      "Classification department",
      "department-a"
    );
    await changeSelect(
      mounted.container,
      "Complaint category",
      "category-a"
    );
    const submit = mounted.container.querySelector(
      'button[type="submit"]'
    );
    await act(async () => {
      submit.click();
      submit.click();
      await Promise.resolve();
    });

    const requests = calls.filter(
      (call) =>
        call.path ===
        "/api/admin/complaints/complaint-1/classification"
    );
    assert.equal(requests.length, 1);
    assert.equal(requests[0].method, "PATCH");
    assert.deepEqual(JSON.parse(requests[0].options.body), {
      department_id: "department-a",
      category_id: "category-a",
    });
    assert.match(mounted.container.textContent, /Saving\.\.\./);

    classificationRequest.resolve(jsonResponse({ id: "complaint-1" }));
    await flushReact();
    assert.equal(successMessage, "Complaint classification saved.");
    assert.equal(refreshCount, 1);
    assert.equal(closeCount, 1);
  } finally {
    classificationRequest.resolve(jsonResponse({ id: "complaint-1" }));
    await mounted.unmount();
  }
});

test("classification validation errors stay visible and 401 logs out", async (t) => {
  for (const scenario of [
    { status: 409, detail: "Department category is inactive", logout: false },
    {
      status: 401,
      detail: "Your session has expired. Sign in again to continue.",
      logout: true,
    },
  ]) {
    await t.test(`HTTP ${scenario.status}`, async () => {
      let logoutCount = 0;
      globalThis.fetch = makeRoutingFetch({
        categoriesByDepartment: {
          "department-a": [
            categoryMapping("department-a", "category-a"),
          ],
        },
        onMutation: () =>
          jsonResponse({ detail: scenario.detail }, scenario.status),
      });
      const mounted = await mount(
        ComplaintRoutingDialog,
        dialogProps({
          onUnauthorized: () => {
            logoutCount += 1;
          },
        })
      );
      try {
        await changeSelect(
          mounted.container,
          "Classification department",
          "department-a"
        );
        await changeSelect(
          mounted.container,
          "Complaint category",
          "category-a"
        );
        await submitForm(mounted.container, "form");
        assert.match(
          mounted.container.querySelector('[role="alert"]').textContent,
          new RegExp(scenario.detail)
        );
        assert.equal(logoutCount, scenario.logout ? 1 : 0);
        assert.equal(
          mounted.container.querySelector('[role="dialog"]') !== null,
          true
        );
        assert.doesNotMatch(
          mounted.container.textContent,
          /Retry loading options/
        );
      } finally {
        await mounted.unmount();
      }
    });
  }
});

test("an unclassified complaint cannot submit an Admin assignment", async () => {
  const calls = [];
  globalThis.fetch = makeRoutingFetch({
    calls,
    categoriesByDepartment: {
      "department-a": [categoryMapping("department-a", "category-a")],
    },
    membersByDepartment: {
      "department-a": [departmentMember("admin-a")],
    },
    onMutation: ({ path, method, options }) => {
      calls.push({ path, method, body: options.body });
      return jsonResponse({});
    },
  });
  const mounted = await mount(
    ComplaintRoutingDialog,
    dialogProps()
  );
  try {
    assert.match(
      mounted.container.textContent,
      /Classify this complaint before assigning/
    );
    assert.equal(
      mounted.container.querySelector(
        'select[aria-label="Responsible Admin"]'
      ),
      null
    );
    await submitForm(mounted.container, "form:last-of-type");
    assert.equal(
      calls.some((call) => call.path.endsWith("/assignment")),
      false
    );
  } finally {
    await mounted.unmount();
  }
});

async function assertAssignmentSubmission({
  complaint,
  selectedAdminId,
  expectedAdminId,
  expectedLabel,
}) {
  const calls = [];
  let refreshCount = 0;
  let closeCount = 0;
  globalThis.fetch = makeRoutingFetch({
    calls,
    categoriesByDepartment: {
      "department-a": [
        categoryMapping("department-a", "category-a"),
      ],
    },
    membersByDepartment: {
      "department-a": [
        departmentMember("admin-current", { name: "Current Admin" }),
        departmentMember("admin-alternate", { name: "Alternate Admin" }),
        departmentMember("inactive", { membershipActive: false }),
        departmentMember("disabled", { adminActive: false }),
        departmentMember("super-admin", { role: "SUPER_ADMIN" }),
      ],
    },
    onMutation: () => jsonResponse({ id: "complaint-1" }),
  });
  const mounted = await mount(
    ComplaintRoutingDialog,
    dialogProps({
      complaint,
      onRefresh: () => {
        refreshCount += 1;
      },
      onClose: () => {
        closeCount += 1;
      },
    })
  );
  try {
    await flushReact();
    assert.deepEqual(
      optionValues(mounted.container, "Responsible Admin"),
      ["", "admin-current", "admin-alternate"]
    );
    await changeSelect(
      mounted.container,
      "Responsible Admin",
      selectedAdminId
    );
    await submitFormTwice(mounted.container, "form:last-of-type");

    const request = calls.find((call) =>
      call.path.endsWith("/assignment")
    );
    assert.ok(request);
    assert.equal(
      calls.filter((call) => call.path.endsWith("/assignment")).length,
      1
    );
    assert.equal(request.method, "PATCH");
    assert.deepEqual(JSON.parse(request.options.body), {
      admin_id: expectedAdminId,
    });
    assert.equal(refreshCount, 1);
    assert.equal(closeCount, 1);
    assert.match(expectedLabel, /Admin/);
  } finally {
    await mounted.unmount();
  }
}

test("assignment sends the selected eligible Admin and refreshes the list", async () => {
  await assertAssignmentSubmission({
    complaint: {
      ...complaintBase,
      department_id: "department-a",
      department_name: "Department A",
      category_id: "category-a",
      category_name: "Category A",
    },
    selectedAdminId: "admin-alternate",
    expectedAdminId: "admin-alternate",
    expectedLabel: "Assign Admin",
  });
});

test("reassignment submits a different eligible member", async () => {
  await assertAssignmentSubmission({
    complaint: {
      ...complaintBase,
      department_id: "department-a",
      department_name: "Department A",
      category_id: "category-a",
      category_name: "Category A",
      assigned_admin_id: "admin-current",
      assigned_admin_name: "Current Admin",
    },
    selectedAdminId: "admin-alternate",
    expectedAdminId: "admin-alternate",
    expectedLabel: "Reassign Admin",
  });
});

test("assignment errors are shown and unauthorized assignment logs out", async (t) => {
  for (const scenario of [
    { status: 409, detail: "Admin is not an active department member", logout: false },
    {
      status: 401,
      detail: "Your session has expired. Sign in again to continue.",
      logout: true,
    },
  ]) {
    await t.test(`HTTP ${scenario.status}`, async () => {
      let logoutCount = 0;
      globalThis.fetch = makeRoutingFetch({
        categoriesByDepartment: {
          "department-a": [categoryMapping("department-a", "category-a")],
        },
        membersByDepartment: {
          "department-a": [departmentMember("admin-a")],
        },
        onMutation: () =>
          jsonResponse({ detail: scenario.detail }, scenario.status),
      });
      const mounted = await mount(
        ComplaintRoutingDialog,
        dialogProps({
          complaint: {
            ...complaintBase,
            department_id: "department-a",
            category_id: "category-a",
          },
          onUnauthorized: () => {
            logoutCount += 1;
          },
        })
      );
      try {
        await flushReact();
        await changeSelect(
          mounted.container,
          "Responsible Admin",
          "admin-a"
        );
        await submitForm(mounted.container, "form:last-of-type");
        assert.match(
          mounted.container.querySelector('[role="alert"]').textContent,
          new RegExp(scenario.detail)
        );
        assert.doesNotMatch(
          mounted.container.textContent,
          /Retry loading options/
        );
        assert.equal(logoutCount, scenario.logout ? 1 : 0);
      } finally {
        await mounted.unmount();
      }
    });
  }
});

test("distribution waits for confirmation, cancel is inert, and confirm runs once", async () => {
  const distributionRequest = createDeferred();
  const calls = [];
  let refreshCount = 0;
  globalThis.fetch = async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    calls.push({
      path: url.pathname,
      method: options.method || "GET",
      body: options.body,
    });
    return distributionRequest.promise;
  };
  const mounted = await mount(ComplaintDistributionPanel, {
    departments,
    token: "admin-token",
    onRefresh: () => {
      refreshCount += 1;
    },
  });
  try {
    assert.equal(
      calls.filter((call) => call.method === "POST").length,
      0
    );

    const distributeButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent.includes("Distribute complaints"));
    await act(async () => {
      distributeButton.click();
    });
    assert.match(mounted.container.textContent, /Confirm automatic distribution/);
    assert.equal(
      calls.filter((call) => call.method === "POST").length,
      0
    );

    const cancelButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent === "Cancel");
    await act(async () => cancelButton.click());
    assert.doesNotMatch(
      mounted.container.textContent,
      /Confirm automatic distribution/
    );
    assert.equal(
      calls.filter((call) => call.method === "POST").length,
      0
    );

    await act(async () => distributeButton.click());
    const confirmButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent === "Confirm distribution");
    await act(async () => {
      confirmButton.click();
      confirmButton.click();
      await Promise.resolve();
    });
    const posts = calls.filter((call) => call.method === "POST");
    assert.equal(posts.length, 1);
    assert.equal(
      posts[0].path,
      "/api/admin/departments/department-a/distribute-complaints"
    );

    distributionRequest.resolve(
      jsonResponse({
        department_id: "department-a",
        assigned_count: 2,
        eligible_unassigned_complaints_processed: 2,
        eligible_admin_count: 1,
        assignments: [],
        unassigned_complaint_count: 0,
        unassigned_due_to_no_eligible_admin: false,
      })
    );
    await flushReact();
    assert.match(mounted.container.textContent, /Distribution complete/);
    assert.match(mounted.container.textContent, /Eligible complaints processed/);
    assert.equal(refreshCount, 1);
  } finally {
    distributionRequest.resolve(jsonResponse({}));
    await mounted.unmount();
  }
});

test("distribution displays the no-eligible-Admin outcome", async () => {
  globalThis.fetch = async () =>
    jsonResponse({
      department_id: "department-a",
      assigned_count: 0,
      eligible_unassigned_complaints_processed: 4,
      eligible_admin_count: 0,
      assignments: [],
      unassigned_complaint_count: 4,
      unassigned_due_to_no_eligible_admin: true,
    });
  const mounted = await mount(ComplaintDistributionPanel, {
    departments,
    token: "admin-token",
    onRefresh() {},
  });
  try {
    const buttons = Array.from(mounted.container.querySelectorAll("button"));
    await act(async () => buttons[0].click());
    const confirmButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent === "Confirm distribution");
    await act(async () => confirmButton.click());
    await flushReact();
    assert.match(mounted.container.textContent, /No eligible Admins were available/);
    assert.match(mounted.container.textContent, /4 complaint\(s\) remain unassigned/);
  } finally {
    await mounted.unmount();
  }
});

test("distribution 401 invokes logout and displays a useful session error", async () => {
  let logoutCount = 0;
  globalThis.fetch = async () =>
    jsonResponse({ detail: "Authentication required" }, 401);
  const mounted = await mount(ComplaintDistributionPanel, {
    departments,
    token: "admin-token",
    onRefresh() {},
    onUnauthorized: () => {
      logoutCount += 1;
    },
  });
  try {
    const buttons = Array.from(mounted.container.querySelectorAll("button"));
    await act(async () => buttons[0].click());
    const confirmButton = Array.from(
      mounted.container.querySelectorAll("button")
    ).find((button) => button.textContent === "Confirm distribution");
    await act(async () => confirmButton.click());
    await flushReact();
    assert.equal(logoutCount, 1);
    assert.match(
      mounted.container.querySelector('[role="alert"]').textContent,
      /Your session has expired/
    );
  } finally {
    await mounted.unmount();
  }
});

test("distribution controls render only for Super Admin", () => {
  const render = (role) =>
    renderToStaticMarkup(
      createElement(SuperAdminComplaintDistributionControls, {
        role,
        departments,
        token: "admin-token",
      })
    );

  assert.equal(render("ADMIN"), "");
  assert.match(render("SUPER_ADMIN"), /Automatic distribution/);
});
