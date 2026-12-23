import assert from "node:assert/strict";
import test from "node:test";
import {
  canManageComplaintRouting,
  canRouteComplaint,
  getActiveDepartmentCategories,
  getCurrentEligibleAdminId,
  getComplaintRoutingErrorMessage,
  getEligibleDepartmentMembers,
} from "./complaintRouting.js";

test("routing controls are available only to Super Admin", () => {
  assert.equal(canManageComplaintRouting("SUPER_ADMIN"), true);
  assert.equal(canManageComplaintRouting("ADMIN"), false);
  assert.equal(canManageComplaintRouting(undefined), false);
});

test("classification options exclude inactive category mappings and categories", () => {
  assert.deepEqual(
    getActiveDepartmentCategories([
      {
        category_id: "active",
        category_name: "Active",
        is_active: true,
        category_is_active: true,
      },
      {
        category_id: "inactive-mapping",
        category_name: "Inactive mapping",
        is_active: false,
        category_is_active: true,
      },
      {
        category_id: "inactive-category",
        category_name: "Inactive category",
        is_active: true,
        category_is_active: false,
      },
    ]),
    [{ id: "active", name: "Active" }]
  );
});

test("assignment options include only active regular Admin memberships", () => {
  const members = [
    {
      admin_id: "eligible",
      role: "ADMIN",
      is_active: true,
      admin_is_active: true,
    },
    {
      admin_id: "eligible-alternate",
      role: "ADMIN",
      is_active: true,
      admin_is_active: true,
    },
    {
      admin_id: "inactive-membership",
      role: "ADMIN",
      is_active: false,
      admin_is_active: true,
    },
    {
      admin_id: "inactive-account",
      role: "ADMIN",
      is_active: true,
      admin_is_active: false,
    },
    {
      admin_id: "super-admin",
      role: "SUPER_ADMIN",
      is_active: true,
      admin_is_active: true,
    },
  ];

  assert.deepEqual(
    getEligibleDepartmentMembers(members).map((member) => member.admin_id),
    ["eligible", "eligible-alternate"]
  );
  assert.equal(getCurrentEligibleAdminId(members, "eligible"), "eligible");
  assert.equal(
    getCurrentEligibleAdminId(members, "inactive-membership"),
    ""
  );
});

test("routing requires an assignable complaint lifecycle status", () => {
  assert.equal(canRouteComplaint("SUBMITTED"), true);
  assert.equal(canRouteComplaint("UNDER_REVIEW"), true);
  assert.equal(canRouteComplaint("RESOLVED"), false);
  assert.equal(canRouteComplaint("REJECTED"), false);
});

test("routing errors translate expired sessions and preserve backend details", () => {
  assert.equal(
    getComplaintRoutingErrorMessage(
      { status: 401, message: "UNAUTHORIZED" },
      "Fallback"
    ),
    "Your session has expired. Sign in again to continue."
  );
  assert.equal(
    getComplaintRoutingErrorMessage(
      { status: 409, message: "Department category is inactive" },
      "Fallback"
    ),
    "Department category is inactive"
  );
});
