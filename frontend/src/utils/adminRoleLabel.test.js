import assert from "node:assert/strict";
import test from "node:test";
import { getAdminRoleLabel } from "./adminRoleLabel.js";

test("admin role labels are human-readable", () => {
  assert.equal(getAdminRoleLabel("SUPER_ADMIN"), "Super Admin");
  assert.equal(getAdminRoleLabel("ADMIN"), "Admin");
});

test("unknown roles use a safe fallback label", () => {
  for (const role of [
    "UNEXPECTED",
    "constructor",
    "toString",
    "__proto__",
    undefined,
  ]) {
    assert.equal(getAdminRoleLabel(role), "Unknown role");
  }
});
