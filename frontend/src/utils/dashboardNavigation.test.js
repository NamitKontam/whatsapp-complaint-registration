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
    ["dashboard", "complaints"]
  );
  assert.deepEqual(
    getNavigationItems("SUPER_ADMIN").map(({ id }) => id),
    ["dashboard", "complaints", "admin-management", "admin-activity"]
  );
  assert.deepEqual(
    getNavigationItems("SUPERADMIN").map(({ id }) => id),
    ["dashboard", "complaints"]
  );
});

test("dashboard view selection preserves complaint detail priority", () => {
  assert.equal(resolveDashboardView("dashboard", null), "dashboard");
  assert.equal(resolveDashboardView("complaints", null), "complaints");
  assert.equal(resolveDashboardView("admin-management", null), "admin-management");
  assert.equal(resolveDashboardView("admin-activity", null), "admin-activity");
  assert.equal(resolveDashboardView("admin-activity", "complaint-1"), "complaint-detail");
  assert.equal(getDashboardPageTitle("admin-management"), "Admin Management");
  assert.equal(getDashboardPageTitle("admin-activity"), "Activity Log");
});
