import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let AdminAccountFormDialog;
let adminProfileStateReducer;
let buildAdminProfilePayload;
let buildAdminCreatePayload;
let getAdminProfileErrorMessage;
let getAdminCreateErrorMessage;
let loadAdminProfile;
let submitAdminProfileUpdate;
let submitAdminCreation;
let validateAdminProfileForm;
let validateAdminCreateForm;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/AdminAccountFormDialog.jsx"
  );
  AdminAccountFormDialog = module.default;
  adminProfileStateReducer = module.adminProfileStateReducer;
  buildAdminProfilePayload = module.buildAdminProfilePayload;
  buildAdminCreatePayload = module.buildAdminCreatePayload;
  getAdminProfileErrorMessage = module.getAdminProfileErrorMessage;
  getAdminCreateErrorMessage = module.getAdminCreateErrorMessage;
  loadAdminProfile = module.loadAdminProfile;
  submitAdminProfileUpdate = module.submitAdminProfileUpdate;
  validateAdminProfileForm = module.validateAdminProfileForm;
  submitAdminCreation = module.submitAdminCreation;
  validateAdminCreateForm = module.validateAdminCreateForm;
});

after(async () => {
  if (server) {
    await server.close();
  }
});

const validValues = {
  name: "  Alex Admin  ",
  email: "  Alex@Example.com ",
  initialPassword: "SecureInitialPassword123",
};

test("required fields are validated before submission", () => {
  const errors = validateAdminCreateForm({
    name: "   ",
    email: "",
    initialPassword: "",
  });

  assert.equal(errors.name, "Full name is required.");
  assert.equal(errors.email, "Email is required.");
  assert.equal(errors.initialPassword, "Initial password is required.");
});

test("name and email validation enforces trimmed length and email format", () => {
  assert.equal(
    validateAdminCreateForm({
      ...validValues,
      name: ` ${"a".repeat(256)} `,
    }).name,
    "Full name must be 255 characters or fewer."
  );
  assert.equal(
    validateAdminCreateForm({
      ...validValues,
      email: "not-an-email",
    }).email,
    "Enter a valid email address."
  );
});

test("initial password requires at least twelve characters", () => {
  assert.equal(
    validateAdminCreateForm({
      ...validValues,
      initialPassword: "Short12345",
    }).initialPassword,
    "Initial password must be at least 12 characters."
  );
});

test("initial password rejects whitespace-only values", () => {
  assert.equal(
    validateAdminCreateForm({
      ...validValues,
      initialPassword: "            ",
    }).initialPassword,
    "Initial password cannot be blank."
  );
});

test("creation payload trims name and email and omits role", () => {
  assert.deepEqual(buildAdminCreatePayload(validValues), {
    name: "Alex Admin",
    email: "Alex@Example.com",
    initial_password: "SecureInitialPassword123",
  });
});

test("creation submits the expected payload and calls the success refresh callback", async () => {
  const createdAdmin = { id: "admin-1", name: "Alex Admin" };
  const submissionLock = { current: false };
  let request;
  let refreshedAdmin;

  const result = await submitAdminCreation({
    token: "admin-token",
    values: validValues,
    submissionLock,
    createAccount: async (token, payload) => {
      request = { token, payload };
      return createdAdmin;
    },
    onSuccess: (admin) => {
      refreshedAdmin = admin;
    },
  });

  assert.deepEqual(request, {
    token: "admin-token",
    payload: {
      name: "Alex Admin",
      email: "Alex@Example.com",
      initial_password: "SecureInitialPassword123",
    },
  });
  assert.deepEqual(result, { status: "success", admin: createdAdmin });
  assert.equal(refreshedAdmin, createdAdmin);
  assert.equal(submissionLock.current, false);
});

test("duplicate email errors use a helpful message and preserve form values", async () => {
  const values = { ...validValues };
  const result = await submitAdminCreation({
    token: "admin-token",
    values,
    submissionLock: { current: false },
    createAccount: async () => {
      const error = new Error("An Admin with this email already exists");
      error.status = 409;
      error.detail = error.message;
      throw error;
    },
  });

  assert.equal(result.status, "error");
  assert.equal(
    getAdminCreateErrorMessage(result.error),
    "An admin account with this email already exists. Use a different email."
  );
  assert.deepEqual(values, validValues);
});

test("concurrent submissions only call the API once", async () => {
  let resolveRequest;
  let requestCount = 0;
  let successCount = 0;
  const submissionLock = { current: false };
  const createAccount = () => {
    requestCount += 1;
    return new Promise((resolve) => {
      resolveRequest = resolve;
    });
  };
  const options = {
    token: "admin-token",
    values: validValues,
    submissionLock,
    createAccount,
    onSuccess: () => {
      successCount += 1;
    },
  };

  const firstSubmission = submitAdminCreation(options);
  const secondResult = await submitAdminCreation(options);

  assert.equal(secondResult.status, "duplicate");
  assert.equal(requestCount, 1);
  resolveRequest({ id: "admin-1" });
  assert.equal((await firstSubmission).status, "success");
  assert.equal(successCount, 1);
  assert.equal(submissionLock.current, false);
});

test("dialog renders accessible fields with the password hidden by default", () => {
  const markup = renderToStaticMarkup(
    createElement(AdminAccountFormDialog, {
      open: true,
      token: "admin-token",
      onClose() {},
      onSuccess() {},
    })
  );

  assert.match(markup, /aria-labelledby="admin-account-dialog-title"/);
  assert.match(markup, /for="admin-create-name"/);
  assert.match(markup, /for="admin-create-email"/);
  assert.match(markup, /for="admin-create-password"/);
  assert.match(markup, /type="password"/);
  assert.match(markup, /Show initial password/);
  assert.doesNotMatch(markup, /SUPER_ADMIN/);
});

const originalProfile = {
  name: "Alex Admin",
  email: "alex@example.com",
};

test("edit dialog starts in an accessible loading state with profile-only fields", () => {
  const markup = renderToStaticMarkup(
    createElement(AdminAccountFormDialog, {
      open: true,
      mode: "edit",
      adminId: "admin-1",
      token: "admin-token",
      onClose() {},
      onSuccess() {},
    })
  );

  assert.match(markup, /Edit Admin Profile/);
  assert.match(markup, /role="status"/);
  assert.match(markup, /Loading admin details/);
  assert.doesNotMatch(markup, /initial_password|password reset|SUPER_ADMIN/i);
});

test("profile fetch populates the selected admin and ignores stale responses", async () => {
  let resolveFirst;
  const firstRequest = loadAdminProfile({
    adminId: "admin-1",
    token: "admin-token",
    fetchAccount: () =>
      new Promise((resolve) => {
        resolveFirst = resolve;
      }),
  });
  let state = adminProfileStateReducer(undefined, {
    type: "begin",
    adminId: "admin-1",
  });
  state = adminProfileStateReducer(state, {
    type: "loaded",
    adminId: "admin-1",
    admin: { ...originalProfile },
  });
  assert.equal(state.status, "ready");
  assert.deepEqual(state.values, originalProfile);
  assert.deepEqual(state.original, originalProfile);

  state = adminProfileStateReducer(state, {
    type: "begin",
    adminId: "admin-2",
  });
  state = adminProfileStateReducer(state, {
    type: "loaded",
    adminId: "admin-1",
    admin: { name: "Stale Admin", email: "stale@example.com" },
  });
  assert.equal(state.adminId, "admin-2");
  assert.equal(state.status, "loading");
  assert.deepEqual(state.values, { name: "", email: "" });

  resolveFirst({ name: "Alex Admin", email: "alex@example.com" });
  assert.equal((await firstRequest).status, "success");
});

test("profile form requires trimmed name and a valid email within backend limits", () => {
  assert.deepEqual(
    validateAdminProfileForm({ name: "  ", email: "bad-email" }),
    {
      name: "Name is required.",
      email: "Enter a valid email address.",
    }
  );
  assert.equal(
    validateAdminProfileForm({
      name: "a".repeat(256),
      email: "a".repeat(245) + "@example.com",
    }).name,
    "Name must be 255 characters or fewer."
  );
  assert.equal(
    validateAdminProfileForm({
      name: "Alex",
      email: "a".repeat(245) + "@example.com",
    }).email,
    "Email must be 255 characters or fewer."
  );
});

test("profile payload contains only actual trimmed changes and ignores email case", () => {
  assert.equal(
    buildAdminProfilePayload(
      { name: " Alex Admin ", email: "ALEX@example.com " },
      originalProfile
    ),
    null
  );
  assert.deepEqual(
    buildAdminProfilePayload(
      { name: " New Name ", email: "alex@example.com " },
      originalProfile
    ),
    { name: "New Name" }
  );
});

test("unchanged profile submission does not call the update API", async () => {
  let requestCount = 0;
  const result = await submitAdminProfileUpdate({
    token: "admin-token",
    adminId: "admin-1",
    values: originalProfile,
    original: originalProfile,
    submissionLock: { current: false },
    updateProfile: async () => {
      requestCount += 1;
    },
  });

  assert.equal(result.status, "unchanged");
  assert.equal(requestCount, 0);
});

test("profile update sends only changed values and signals success for list refresh", async () => {
  const updatedAdmin = { ...originalProfile, name: "New Name" };
  let request;
  let refreshedAdmin;
  const result = await submitAdminProfileUpdate({
    token: "admin-token",
    adminId: "admin-1",
    values: { name: " New Name ", email: "alex@example.com" },
    original: originalProfile,
    submissionLock: { current: false },
    updateProfile: async (...args) => {
      request = args;
      return updatedAdmin;
    },
    onSuccess: (admin) => {
      refreshedAdmin = admin;
    },
  });

  assert.deepEqual(request, ["admin-token", "admin-1", { name: "New Name" }]);
  assert.deepEqual(result, { status: "success", admin: updatedAdmin });
  assert.equal(refreshedAdmin, updatedAdmin);
});

test("profile update prevents concurrent duplicate submissions", async () => {
  let resolveUpdate;
  let requestCount = 0;
  const submissionLock = { current: false };
  const options = {
    token: "admin-token",
    adminId: "admin-1",
    values: { ...originalProfile, name: "Updated" },
    original: originalProfile,
    submissionLock,
    updateProfile: () => {
      requestCount += 1;
      return new Promise((resolve) => {
        resolveUpdate = resolve;
      });
    },
  };

  const firstUpdate = submitAdminProfileUpdate(options);
  assert.equal((await submitAdminProfileUpdate(options)).status, "duplicate");
  assert.equal(requestCount, 1);
  resolveUpdate({ ...originalProfile, name: "Updated" });
  assert.equal((await firstUpdate).status, "success");
  assert.equal(submissionLock.current, false);
});

test("profile update errors preserve duplicate, missing-admin, and server details", async () => {
  const cases = [
    [409, "An Admin with this email already exists"],
    [404, "Admin not found"],
    [500, "Request failed (500)"],
  ];

  for (const [status, message] of cases) {
    const result = await submitAdminProfileUpdate({
      token: "admin-token",
      adminId: "admin-1",
      values: { ...originalProfile, name: "Updated" },
      original: originalProfile,
      submissionLock: { current: false },
      updateProfile: async () => {
        const error = new Error(message);
        error.status = status;
        throw error;
      },
    });

    assert.equal(result.status, "error");
    assert.equal(getAdminProfileErrorMessage(result.error), message);
  }
});

test("stale profile fetch results cannot populate a switched or closed dialog", async () => {
  let resolveRequest;
  let active = true;
  const resultPromise = loadAdminProfile({
    adminId: "admin-1",
    token: "admin-token",
    isCurrent: () => active,
    fetchAccount: () =>
      new Promise((resolve) => {
        resolveRequest = resolve;
      }),
  });

  active = false;
  resolveRequest({ ...originalProfile });
  assert.deepEqual(await resultPromise, { status: "stale" });
});
