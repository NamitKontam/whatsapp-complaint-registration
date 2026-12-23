import assert from "node:assert/strict";
import test from "node:test";
import {
  buildCategoryPayload,
  buildDepartmentPayload,
  getAvailableAdminPage,
  getDepartmentManagementErrorMessage,
  getManagementContentState,
  validateCategoryForm,
  validateDepartmentForm,
} from "./departmentManagement.js";

test("eligible Admin filtering happens before pagination", () => {
  const admins = [
    { id: "member-1" },
    { id: "member-2" },
    { id: "eligible-1" },
    { id: "eligible-2" },
    { id: "eligible-3" },
  ];
  const members = [
    { admin_id: "member-1" },
    { admin_id: "member-2" },
  ];

  assert.deepEqual(
    getAvailableAdminPage({
      admins,
      members,
      page: 1,
      pageSize: 2,
    }),
    {
      items: [{ id: "eligible-1" }, { id: "eligible-2" }],
      total: 3,
      page: 1,
      pageCount: 2,
    }
  );
  assert.deepEqual(
    getAvailableAdminPage({
      admins,
      members,
      page: 2,
      pageSize: 2,
    }),
    {
      items: [{ id: "eligible-3" }],
      total: 3,
      page: 2,
      pageCount: 2,
    }
  );
});

test("eligible Admin page is clamped when membership exclusions change", () => {
  assert.deepEqual(
    getAvailableAdminPage({
      admins: [{ id: "existing" }],
      members: [{ admin_id: "existing" }],
      page: 5,
      pageSize: 20,
    }),
    {
      items: [],
      total: 0,
      page: 1,
      pageCount: 1,
    }
  );
});

test("management content states cover loading, error, empty, and populated data", () => {
  assert.equal(
    getManagementContentState({
      loading: true,
      error: null,
      items: [],
    }),
    "loading"
  );
  assert.equal(
    getManagementContentState({
      loading: false,
      error: new Error("Unavailable"),
      items: [],
    }),
    "error"
  );
  assert.equal(
    getManagementContentState({
      loading: false,
      error: null,
      items: [],
    }),
    "empty"
  );
  assert.equal(
    getManagementContentState({
      loading: false,
      error: null,
      items: [{ id: "department-1" }],
    }),
    "content"
  );
});

test("department and category forms validate required text and slug format", () => {
  assert.deepEqual(validateDepartmentForm({ name: "  " }), {
    name: "Department name is required.",
  });
  assert.deepEqual(validateDepartmentForm({ name: " Public Works " }), {});
  assert.deepEqual(
    validateCategoryForm({ name: "Road damage", slug: "Road / Damage" }),
    {
      slug: "Use lowercase letters, numbers, and single hyphens in the slug.",
    }
  );
  assert.deepEqual(
    validateCategoryForm({ name: "Road damage", slug: " ROAD-DAMAGE " }),
    {}
  );
});

test("department and category payload builders send complete create and precise updates", () => {
  assert.deepEqual(
    buildDepartmentPayload({
      name: " Public Works ",
      description: " Roads ",
      is_active: true,
    }),
    {
      name: "Public Works",
      description: "Roads",
    }
  );
  assert.deepEqual(
    buildDepartmentPayload(
      {
        name: "Public Works",
        description: "",
        is_active: false,
      },
      {
        name: "Public Works",
        description: "Roads",
        is_active: true,
      }
    ),
    {
      description: null,
      is_active: false,
    }
  );
  assert.deepEqual(
    buildCategoryPayload({
      name: "Road damage",
      slug: "ROAD-DAMAGE",
      description: "",
      is_active: true,
    }),
    {
      name: "Road damage",
      slug: "road-damage",
      description: null,
      is_active: true,
    }
  );
});

test("API validation and conflict details are presented to the user", () => {
  assert.equal(
    getDepartmentManagementErrorMessage({
      status: 409,
      detail: "A department with this name already exists",
    }),
    "A department with this name already exists"
  );
  assert.equal(
    getDepartmentManagementErrorMessage({
      status: 422,
      detail: [{ loc: ["body", "name"], msg: "Name is required" }],
    }),
    "Name is required"
  );
  assert.match(
    getDepartmentManagementErrorMessage({ status: 401 }),
    /session has expired/
  );
});
