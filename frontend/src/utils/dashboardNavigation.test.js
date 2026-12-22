import assert from "node:assert/strict";
import test from "node:test";
import {
  getDashboardPageTitle,
  getNavigationItems,
  resolveDashboardView,
} from "./dashboardNavigation.js";

test("navigation exposes management items only to exact SUPER_ADMIN role", () => {
  assert.deepEqual(
    getNavigationItems("ADMIN").map(({ id }) => id),
    ["dashboard", "complaints", "worker-management", "my-account"]
  );
  assert.deepEqual(
    getNavigationItems("SUPER_ADMIN").map(({ id }) => id),
    [
      "dashboard",
      "complaints",
      "worker-management",
      "my-account",
      "admin-management",
      "admin-activity",
      "department-management",
    ]
  );
  assert.deepEqual(
    getNavigationItems("SUPERADMIN").map(({ id }) => id),
    ["dashboard", "complaints", "worker-management", "my-account"]
  );
});

test("dashboard view selection preserves complaint detail priority", () => {
  assert.equal(resolveDashboardView("dashboard", null), "dashboard");
  assert.equal(resolveDashboardView("complaints", null), "complaints");
  assert.equal(resolveDashboardView("admin-management", null), "admin-management");
  assert.equal(resolveDashboardView("admin-activity", null), "admin-activity");
  assert.equal(
    resolveDashboardView("department-management", null),
    "department-management"
  );
  assert.equal(resolveDashboardView("my-account", null), "my-account");
  assert.equal(
    getDashboardPageTitle("worker-management"),
    "Worker Management"
  );
  assert.equal(resolveDashboardView("admin-activity", "complaint-1"), "complaint-detail");
  assert.equal(getDashboardPageTitle("admin-management"), "Admin Management");
  assert.equal(getDashboardPageTitle("admin-activity"), "Activity Log");
  assert.equal(
    getDashboardPageTitle("department-management"),
    "Department Management"
  );
  assert.equal(getDashboardPageTitle("my-account"), "My Account");
});
