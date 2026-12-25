import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { createLatestRequestGuard } from "../utils/adminManagementList.js";

let server;
let AdminActivityLogContent;
let ADMIN_ACTIVITY_PAGE_SIZE;
let INITIAL_ADMIN_ACTIVITY_FILTERS;
let INITIAL_ADMIN_ACTIVITY_QUERY_STATE;
let adminActivityQueryReducer;
let buildAdminActivityQuery;
let getAdminActivityErrorMessage;
let getAdminActivityPagination;
let formatAdminActivityTimestamp;
let getAdminActivityActionLabel;
let getAdminActivityActor;
let getAdminActivityChanges;
let getAdminActivitySourceLabel;
let getAdminActivityTarget;
let localDateBoundToIso;
let validateAdminActivityFilters;
let hasSuperadminPageAccess;
let canAccessDashboardPage;
let loadAdminActivity;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const activityModule = await server.ssrLoadModule(
    "/src/pages/AdminActivityLogPage.jsx"
  );
  AdminActivityLogContent = activityModule.AdminActivityLogContent;
  ADMIN_ACTIVITY_PAGE_SIZE = activityModule.ADMIN_ACTIVITY_PAGE_SIZE;
  INITIAL_ADMIN_ACTIVITY_FILTERS =
    activityModule.INITIAL_ADMIN_ACTIVITY_FILTERS;
  INITIAL_ADMIN_ACTIVITY_QUERY_STATE =
    activityModule.INITIAL_ADMIN_ACTIVITY_QUERY_STATE;
  adminActivityQueryReducer = activityModule.adminActivityQueryReducer;
  buildAdminActivityQuery = activityModule.buildAdminActivityQuery;
  getAdminActivityErrorMessage = activityModule.getAdminActivityErrorMessage;
  getAdminActivityPagination = activityModule.getAdminActivityPagination;
  formatAdminActivityTimestamp =
    activityModule.formatAdminActivityTimestamp;
  getAdminActivityActionLabel = activityModule.getAdminActivityActionLabel;
  getAdminActivityActor = activityModule.getAdminActivityActor;
  getAdminActivityChanges = activityModule.getAdminActivityChanges;
  getAdminActivitySourceLabel = activityModule.getAdminActivitySourceLabel;
  getAdminActivityTarget = activityModule.getAdminActivityTarget;
  localDateBoundToIso = activityModule.localDateBoundToIso;
  validateAdminActivityFilters =
    activityModule.validateAdminActivityFilters;
  loadAdminActivity = activityModule.loadAdminActivity;

  const dashboardModule = await server.ssrLoadModule(
    "/src/pages/DashboardPage.jsx"
  );
  hasSuperadminPageAccess = dashboardModule.hasSuperadminPageAccess;
  canAccessDashboardPage = dashboardModule.canAccessDashboardPage;
});

after(async () => {
  if (server) await server.close();
});

const activityItem = {
  id: "activity-1",
  actor_admin_id: "actor-1",
  actor_admin_name: "Alex Actor",
  target_admin_id: "target-1",
  target_admin_name: "Taylor Target",
  action: "ROLE_CHANGED",
  source: "API",
  before_values: { role: "ADMIN" },
  after_values: { role: "SUPER_ADMIN" },
  created_at: "2025-06-01T10:00:00+00:00",
};

test("initial activity request uses page one, page size twenty, and descending order", async () => {
  let request;
  const activity = { items: [], total: 0, page: 1, page_size: 20 };
  const result = await loadAdminActivity({
    token: "admin-token",
    fetchActivity: async (...args) => {
      request = args;
      return activity;
    },
  });

  assert.equal(ADMIN_ACTIVITY_PAGE_SIZE, 20);
  assert.deepEqual(request, [
    "admin-token",
    { page: 1, pageSize: 20, sortOrder: "desc" },
  ]);
  assert.deepEqual(result, { status: "success", activity });
});

test("activity action, actor, target, page, and sort filters serialize to the API options", () => {
  const filters = {
    ...INITIAL_ADMIN_ACTIVITY_FILTERS,
    action: "ROLE_CHANGED",
    actorAdminId: "  123e4567-e89b-12d3-a456-426614174000 ",
    targetAdminId: "987e6543-e21b-12d3-a456-426614174000",
    sortOrder: "asc",
  };

  assert.deepEqual(buildAdminActivityQuery(filters, 3), {
    page: 3,
    pageSize: 20,
    sortOrder: "asc",
    action: "ROLE_CHANGED",
    actorAdminId: "123e4567-e89b-12d3-a456-426614174000",
    targetAdminId: "987e6543-e21b-12d3-a456-426614174000",
  });
});

test("date filters convert local calendar bounds to UTC across a DST boundary", () => {
  const previousTimezone = process.env.TZ;
  try {
    process.env.TZ = "America/Los_Angeles";
    assert.equal(
      localDateBoundToIso("2025-03-09", "start"),
      "2025-03-09T08:00:00.000Z"
    );
    assert.equal(
      localDateBoundToIso("2025-03-09", "end"),
      "2025-03-10T06:59:59.999999Z"
    );
    assert.match(
      localDateBoundToIso("2025-03-09", "end"),
      /\.\d{6}Z$/
    );

    assert.deepEqual(
      buildAdminActivityQuery(
        {
          ...INITIAL_ADMIN_ACTIVITY_FILTERS,
          startDate: "2025-03-09",
          endDate: "2025-03-09",
        },
        1
      ),
      {
        page: 1,
        pageSize: 20,
        sortOrder: "desc",
        startDate: "2025-03-09T08:00:00.000Z",
        endDate: "2025-03-10T06:59:59.999999Z",
      }
    );
  } finally {
    if (previousTimezone === undefined) {
      delete process.env.TZ;
    } else {
      process.env.TZ = previousTimezone;
    }
  }
});

test("invalid dates and reversed date ranges are rejected without an API request", async () => {
  let requestCount = 0;
  const invalidDate = {
    ...INITIAL_ADMIN_ACTIVITY_FILTERS,
    startDate: "2025-02-30",
  };
  assert.equal(localDateBoundToIso("2025-02-30", "start"), null);
  assert.equal(validateAdminActivityFilters(invalidDate), "Enter a valid start date.");

  const invalidRange = {
    ...INITIAL_ADMIN_ACTIVITY_FILTERS,
    startDate: "2025-03-10",
    endDate: "2025-03-09",
  };
  assert.equal(
    validateAdminActivityFilters(invalidRange),
    "Start date must be on or before end date."
  );
  const result = await loadAdminActivity({
    token: "admin-token",
    filters: invalidRange,
    fetchActivity: async () => {
      requestCount += 1;
    },
  });
  assert.deepEqual(result, {
    status: "invalid",
    message: "Start date must be on or before end date.",
  });
  assert.equal(requestCount, 0);
});

test("invalid UUID filters do not trigger API requests", async () => {
  let requestCount = 0;
  const result = await loadAdminActivity({
    token: "admin-token",
    filters: {
      ...INITIAL_ADMIN_ACTIVITY_FILTERS,
      actorAdminId: "not-a-uuid",
    },
    fetchActivity: async () => {
      requestCount += 1;
    },
  });

  assert.deepEqual(result, {
    status: "invalid",
    message: "Actor Admin ID must be a valid UUID.",
  });
  assert.equal(requestCount, 0);
});

test("applying valid filters resets the page and invalid filters preserve committed state", () => {
  const state = {
    ...INITIAL_ADMIN_ACTIVITY_QUERY_STATE,
    draftFilters: {
      ...INITIAL_ADMIN_ACTIVITY_FILTERS,
      action: "ROLE_CHANGED",
    },
    committedFilters: {
      ...INITIAL_ADMIN_ACTIVITY_FILTERS,
      sortOrder: "asc",
    },
    page: 4,
  };
  const applied = adminActivityQueryReducer(state, {
    type: "apply-filters",
  });
  assert.equal(applied.page, 1);
  assert.equal(applied.committedFilters.action, "ROLE_CHANGED");
  assert.equal(applied.committedFilters.sortOrder, "desc");

  const invalidState = {
    ...applied,
    page: 3,
    draftFilters: {
      ...applied.draftFilters,
      actorAdminId: "not-a-uuid",
    },
  };
  const rejected = adminActivityQueryReducer(invalidState, {
    type: "apply-filters",
  });
  assert.equal(rejected.page, 3);
  assert.equal(rejected.committedFilters, invalidState.committedFilters);
  assert.equal(
    rejected.filterValidationError,
    "Actor Admin ID must be a valid UUID."
  );

  const cleared = adminActivityQueryReducer(
    { ...applied, page: 5 },
    { type: "clear-filters" }
  );
  assert.equal(cleared.page, 1);
  assert.deepEqual(cleared.committedFilters, INITIAL_ADMIN_ACTIVITY_FILTERS);
  assert.deepEqual(cleared.draftFilters, INITIAL_ADMIN_ACTIVITY_FILTERS);
});

test("pagination uses response metadata and handles empty results", () => {
  assert.deepEqual(
    getAdminActivityPagination({ page: 1, page_size: 20, total: 45 }),
    {
      currentPage: 1,
      totalPages: 3,
      canGoPrevious: false,
      canGoNext: true,
    }
  );
  assert.deepEqual(
    getAdminActivityPagination({ page: 2, page_size: 20, total: 45 }),
    {
      currentPage: 2,
      totalPages: 3,
      canGoPrevious: true,
      canGoNext: true,
    }
  );
  assert.deepEqual(
    getAdminActivityPagination({ page: 3, page_size: 20, total: 45 }),
    {
      currentPage: 3,
      totalPages: 3,
      canGoPrevious: true,
      canGoNext: false,
    }
  );
  assert.deepEqual(
    getAdminActivityPagination({ page: 1, page_size: 20, total: 0 }),
    {
      currentPage: 1,
      totalPages: 1,
      canGoPrevious: false,
      canGoNext: false,
    }
  );
  assert.equal(
    adminActivityQueryReducer(
      { ...INITIAL_ADMIN_ACTIVITY_QUERY_STATE, page: 2 },
      { type: "set-page", page: 1 }
    ).page,
    1
  );
  assert.equal(
    adminActivityQueryReducer(
      { ...INITIAL_ADMIN_ACTIVITY_QUERY_STATE, page: 1 },
      { type: "set-page", page: 0 }
    ).page,
    1
  );
});

test("activity API errors retain useful permission and validation details", () => {
  assert.equal(
    getAdminActivityErrorMessage({ status: 401 }),
    "Your session has expired. Please sign in again."
  );
  assert.equal(
    getAdminActivityErrorMessage({ status: 403, message: "Forbidden" }),
    "You do not have permission to view admin activity."
  );
  assert.equal(
    getAdminActivityErrorMessage({
      status: 422,
      message: "Request failed (422)",
      detail: [
        {
          loc: ["query", "start_date"],
          msg: "Input should be a valid datetime",
        },
      ],
    }),
    "Input should be a valid datetime"
  );
});

test("all supported actions have friendly labels", () => {
  assert.deepEqual(
    [
      "ADMIN_CREATED",
      "PROFILE_UPDATED",
      "ROLE_CHANGED",
      "ACTIVATED",
      "DEACTIVATED",
    ].map(getAdminActivityActionLabel),
    [
      "Admin created",
      "Profile updated",
      "Role changed",
      "Admin activated",
      "Admin deactivated",
    ]
  );
  assert.equal(getAdminActivityActionLabel("UNEXPECTED"), "Unknown activity");
});

test("bootstrap activity uses a clear actor label when actor fields are null", () => {
  const item = {
    actor_admin_id: null,
    actor_admin_name: null,
    source: "BOOTSTRAP",
  };

  assert.deepEqual(getAdminActivityActor(item), {
    name: "Bootstrap",
    id: null,
  });
  assert.equal(getAdminActivitySourceLabel(item.source), "Bootstrap");
});

test("actor and target names fall back without losing available IDs", () => {
  assert.deepEqual(
    getAdminActivityActor({
      actor_admin_id: "actor-2",
      actor_admin_name: "  ",
      source: "API",
    }),
    { name: "Unknown admin", id: "actor-2" }
  );
  assert.deepEqual(
    getAdminActivityTarget({
      target_admin_id: "target-2",
      target_admin_name: null,
    }),
    { name: "Unknown admin", id: "target-2" }
  );
  assert.deepEqual(getAdminActivityActor(activityItem), {
    name: "Alex Actor",
    id: "actor-1",
  });
  assert.deepEqual(getAdminActivityTarget(activityItem), {
    name: "Taylor Target",
    id: "target-1",
  });
});

test("activity details include only allowlisted before and after values", () => {
  const item = {
    ...activityItem,
    before_values: {
      name: "Old Name",
      email: "old@example.com",
      role: "ADMIN",
      is_active: false,
      password: "secret-before",
    },
    after_values: {
      name: "New Name",
      email: "new@example.com",
      role: "SUPER_ADMIN",
      is_active: true,
      access_token: "secret-after",
    },
  };

  assert.deepEqual(getAdminActivityChanges(item), [
    { key: "name", label: "Name", before: "Old Name", after: "New Name" },
    {
      key: "email",
      label: "Email",
      before: "old@example.com",
      after: "new@example.com",
    },
    { key: "role", label: "Role", before: "Admin", after: "Super Admin" },
    {
      key: "is_active",
      label: "Account status",
      before: "Inactive",
      after: "Active",
    },
  ]);
});

test("timestamps use the complaints-page locale format and reject invalid values", () => {
  const timestamp = "2025-06-01T10:00:00+00:00";
  assert.equal(
    formatAdminActivityTimestamp(timestamp),
    new Date(timestamp).toLocaleString()
  );
  assert.equal(formatAdminActivityTimestamp("not-a-date"), "—");
});

test("activity content renders loading, error, empty, and populated states", () => {
  const loadingMarkup = renderToStaticMarkup(
    createElement(AdminActivityLogContent, {
      items: [],
      total: 0,
      loading: true,
      error: null,
      onRetry() {},
    })
  );
  assert.match(loadingMarkup, /role="status"/);
  assert.match(loadingMarkup, /Loading activity records/);

  const errorMarkup = renderToStaticMarkup(
    createElement(AdminActivityLogContent, {
      items: [],
      total: 0,
      loading: false,
      error: Object.assign(new Error("Request failed (500)"), { status: 500 }),
      onRetry() {},
    })
  );
  assert.match(errorMarkup, /role="alert"/);
  assert.match(errorMarkup, /Request failed \(500\)/);
  assert.match(errorMarkup, />Retry</);

  const emptyMarkup = renderToStaticMarkup(
    createElement(AdminActivityLogContent, {
      items: [],
      total: 0,
      loading: false,
      error: null,
      onRetry() {},
    })
  );
  assert.match(emptyMarkup, /No admin activity found/);

  const populatedItem = {
    ...activityItem,
    after_values: {
      ...activityItem.after_values,
      api_token: "sensitive-sentinel",
    },
  };
  const populatedMarkup = renderToStaticMarkup(
    createElement(AdminActivityLogContent, {
      items: [populatedItem],
      total: 1,
      loading: false,
      error: null,
      onRetry() {},
    })
  );
  assert.match(populatedMarkup, /Timestamp/);
  assert.match(populatedMarkup, /Actor/);
  assert.match(populatedMarkup, /Target/);
  assert.match(populatedMarkup, /Source/);
  assert.match(populatedMarkup, /Details/);
  assert.match(populatedMarkup, /Alex Actor/);
  assert.match(populatedMarkup, /Taylor Target/);
  assert.match(populatedMarkup, /Role:/);
  assert.match(populatedMarkup, /Admin.*Super Admin/);
  assert.match(
    populatedMarkup,
    new RegExp(formatAdminActivityTimestamp(populatedItem.created_at))
  );
  assert.doesNotMatch(
    populatedMarkup,
    /password|access_token|sensitive-sentinel/
  );
  assert.match(populatedMarkup, /overflow-x-auto/);
});

test("stale activity responses are discarded after cancellation or newer requests", async () => {
  const guard = createLatestRequestGuard();
  const canceledRequest = guard.begin();
  let resolveResponse;
  const canceledLoad = loadAdminActivity({
    token: "admin-token",
    isCurrent: canceledRequest.isCurrent,
    fetchActivity: () =>
      new Promise((resolve) => {
        resolveResponse = resolve;
      }),
  });

  canceledRequest.cancel();
  resolveResponse({ items: [activityItem], total: 1 });
  assert.deepEqual(await canceledLoad, { status: "stale" });

  const olderRequest = guard.begin();
  let rejectResponse;
  const olderLoad = loadAdminActivity({
    token: "admin-token",
    isCurrent: olderRequest.isCurrent,
    fetchActivity: () =>
      new Promise((resolve, reject) => {
        rejectResponse = reject;
      }),
  });
  const newerRequest = guard.begin();
  rejectResponse(new Error("stale failure"));

  assert.deepEqual(await olderLoad, { status: "stale" });
  assert.equal(newerRequest.isCurrent(), true);
});

test("rapid filter requests ignore older results when a newer request starts", async () => {
  const guard = createLatestRequestGuard();
  const requests = [];
  let resolveOlder;
  let resolveNewer;
  const olderRequest = guard.begin();
  const olderLoad = loadAdminActivity({
    token: "admin-token",
    filters: {
      ...INITIAL_ADMIN_ACTIVITY_FILTERS,
      action: "ROLE_CHANGED",
    },
    isCurrent: olderRequest.isCurrent,
    fetchActivity: (token, query) => {
      requests.push({ token, query });
      return new Promise((resolve) => {
        resolveOlder = resolve;
      });
    },
  });

  const newerRequest = guard.begin();
  const newerLoad = loadAdminActivity({
    token: "admin-token",
    filters: {
      ...INITIAL_ADMIN_ACTIVITY_FILTERS,
      action: "ACTIVATED",
      sortOrder: "asc",
    },
    page: 2,
    isCurrent: newerRequest.isCurrent,
    fetchActivity: (token, query) => {
      requests.push({ token, query });
      return new Promise((resolve) => {
        resolveNewer = resolve;
      });
    },
  });

  resolveNewer({ items: [activityItem], total: 1, page: 2, page_size: 20 });
  assert.equal((await newerLoad).status, "success");
  resolveOlder({ items: [], total: 0, page: 1, page_size: 20 });
  assert.deepEqual(await olderLoad, { status: "stale" });
  assert.deepEqual(requests.map(({ query }) => query), [
    { page: 1, pageSize: 20, sortOrder: "desc", action: "ROLE_CHANGED" },
    { page: 2, pageSize: 20, sortOrder: "asc", action: "ACTIVATED" },
  ]);
});

test("only the exact SUPER_ADMIN role passes the dashboard page guard", () => {
  assert.equal(hasSuperadminPageAccess("SUPER_ADMIN"), true);
  assert.equal(hasSuperadminPageAccess("ADMIN"), false);
  assert.equal(hasSuperadminPageAccess("SUPERADMIN"), false);
  assert.equal(hasSuperadminPageAccess(undefined), false);
  assert.equal(
    canAccessDashboardPage("department-management", "SUPER_ADMIN"),
    true
  );
  assert.equal(
    canAccessDashboardPage("department-management", "ADMIN"),
    false
  );
  assert.equal(
    canAccessDashboardPage("department-management", undefined),
    false
  );
  assert.equal(canAccessDashboardPage("worker-management", "ADMIN"), true);
  assert.equal(
    canAccessDashboardPage("worker-management", "SUPER_ADMIN"),
    false
  );
});
