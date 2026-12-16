import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let MyAccountPageView;
let getMyAccountProfileErrorMessage;
let getBackendFieldErrors;
let submitCurrentAdminProfile;
let completeAdminPasswordChange;
let getAdminPasswordChangeErrorMessage;
let handleAdminPasswordChangeError;
let submitAdminPasswordChange;
let validateAdminPasswordChange;
let validateAdminProfileForm;
let maxAdminPasswordLength;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const pageModule = await server.ssrLoadModule("/src/pages/MyAccountPage.jsx");
  MyAccountPageView = pageModule.MyAccountPageView;
  getMyAccountProfileErrorMessage = pageModule.getMyAccountProfileErrorMessage;
  getBackendFieldErrors = pageModule.getBackendFieldErrors;
  submitCurrentAdminProfile = pageModule.submitCurrentAdminProfile;
  completeAdminPasswordChange = pageModule.completeAdminPasswordChange;
  getAdminPasswordChangeErrorMessage =
    pageModule.getAdminPasswordChangeErrorMessage;
  handleAdminPasswordChangeError =
    pageModule.handleAdminPasswordChangeError;
  submitAdminPasswordChange = pageModule.submitAdminPasswordChange;
  validateAdminPasswordChange =
    pageModule.validateAdminPasswordChange;
  maxAdminPasswordLength = pageModule.MAX_ADMIN_PASSWORD_LENGTH;
  const formModule = await server.ssrLoadModule(
    "/src/utils/adminProfileForm.js"
  );
  validateAdminProfileForm = formModule.validateAdminProfileForm;
});

after(async () => {
  if (server) await server.close();
});

const profileBase = {
  id: "admin-1",
  name: "Alex Admin",
  email: "alex@example.com",
  is_active: true,
};

test("My Account renders profile, role, and activation details for both roles", () => {
  for (const [role, expectedRoleLabel] of [
    ["ADMIN", "Admin"],
    ["SUPER_ADMIN", "Super Admin"],
  ]) {
    const markup = renderToStaticMarkup(
      createElement(MyAccountPageView, {
        admin: { ...profileBase, role },
        onUpdateProfile: async () => {},
      })
    );
    assert.match(markup, /Alex Admin/);
    assert.match(markup, /alex@example\.com/);
    assert.match(markup, new RegExp(expectedRoleLabel));
    assert.match(markup, /Active/);
    assert.match(markup, /Edit Profile/);
  }
});

test("password section renders three required inputs with accessible visibility controls", () => {
  const markup = renderToStaticMarkup(
    createElement(MyAccountPageView, {
      admin: { ...profileBase, role: "ADMIN" },
      token: "token-1",
      onUpdateProfile: async () => {},
      onLogout: () => {},
    })
  );

  assert.match(markup, /Change Password/);
  assert.match(markup, /name="currentPassword"[^>]*type="password"[^>]*required=""/);
  assert.match(markup, /name="newPassword"[^>]*type="password"[^>]*required=""/);
  assert.match(markup, /name="confirmPassword"[^>]*type="password"[^>]*required=""/);
  assert.equal((markup.match(/maxLength="1024"/gi) || []).length, 3);
  assert.match(markup, /aria-label="Show current password"/);
  assert.match(markup, /aria-label="Show new password"/);
  assert.match(markup, /aria-label="Show confirm new password"/);
});

test("profile form validation requires name and a valid email", () => {
  assert.deepEqual(validateAdminProfileForm({ name: " ", email: "bad" }), {
    name: "Name is required.",
    email: "Enter a valid email address.",
  });
  assert.deepEqual(
    validateAdminProfileForm({
      name: "Alex Admin",
      email: "alex@example.com",
    }),
    {}
  );
});

test("password validation requires all fields and enforces the password rules", () => {
  assert.deepEqual(
    validateAdminPasswordChange({
      currentPassword: "",
      newPassword: "",
      confirmPassword: "",
    }),
    {
      currentPassword: "Current password is required.",
      newPassword: "New password is required.",
      confirmPassword: "Please confirm your new password.",
    }
  );

  const base = {
    currentPassword: "old-password-value",
    newPassword: "new-password-value",
    confirmPassword: "new-password-value",
  };
  assert.equal(
    validateAdminPasswordChange({
      ...base,
      newPassword: "short",
      confirmPassword: "short",
    }).newPassword,
    "New password must be at least 12 characters."
  );
  assert.equal(
    validateAdminPasswordChange({
      ...base,
      newPassword: "            ",
      confirmPassword: "            ",
    }).newPassword,
    "New password cannot be blank."
  );
  assert.equal(
    validateAdminPasswordChange({
      ...base,
      confirmPassword: "different-password",
    }).confirmPassword,
    "Passwords do not match."
  );
  assert.equal(
    validateAdminPasswordChange({
      currentPassword: "same-password-value",
      newPassword: "same-password-value",
      confirmPassword: "same-password-value",
    }).newPassword,
    "New password must differ from your current password."
  );
  const oversizedPassword = "x".repeat(maxAdminPasswordLength + 1);
  assert.equal(
    validateAdminPasswordChange({
      ...base,
      currentPassword: oversizedPassword,
    }).currentPassword,
    `Current password must be ${maxAdminPasswordLength} characters or fewer.`
  );
  assert.equal(
    validateAdminPasswordChange({
      ...base,
      newPassword: oversizedPassword,
      confirmPassword: oversizedPassword,
    }).newPassword,
    `New password must be ${maxAdminPasswordLength} characters or fewer.`
  );
  assert.deepEqual(validateAdminPasswordChange(base), {});
});

test("successful password submission excludes confirmation, clears fields, and logs out", async () => {
  let values = {
    currentPassword: "old-password-value",
    newPassword: "new-password-value",
    confirmPassword: "new-password-value",
  };
  let sentPayload;
  let logoutNotice;
  const events = [];
  const result = await submitAdminPasswordChange({
    values,
    submissionLock: { current: false },
    changePassword: async (payload) => {
      sentPayload = payload;
    },
    onSuccess: () => {
      completeAdminPasswordChange({
        clearFields: () => {
          values = {
            currentPassword: "",
            newPassword: "",
            confirmPassword: "",
          };
          events.push("cleared");
        },
        logout: (notice) => {
          logoutNotice = notice;
          events.push("logged-out");
        },
      });
    },
  });

  assert.equal(result.status, "success");
  assert.deepEqual(sentPayload, {
    current_password: "old-password-value",
    new_password: "new-password-value",
  });
  assert.deepEqual(values, {
    currentPassword: "",
    newPassword: "",
    confirmPassword: "",
  });
  assert.deepEqual(events, ["cleared", "logged-out"]);
  assert.equal(
    logoutNotice,
    "Password changed successfully. Please sign in with your new password."
  );
  assert.equal(
    Object.hasOwn(sentPayload, "confirm_password"),
    false
  );
});

test("password submission reports loading and blocks duplicate requests", async () => {
  let resolveRequest;
  const lock = { current: false };
  const loadingStates = [];
  let requestCount = 0;
  const options = {
    values: {
      currentPassword: "old-password-value",
      newPassword: "new-password-value",
      confirmPassword: "new-password-value",
    },
    submissionLock: lock,
    changePassword: (requestPayload) => {
      requestCount += 1;
      assert.deepEqual(requestPayload, {
        current_password: "old-password-value",
        new_password: "new-password-value",
      });
      return new Promise((resolve) => {
        resolveRequest = resolve;
      });
    },
    onSubmitting: (isSubmitting) => loadingStates.push(isSubmitting),
  };

  const firstSubmission = submitAdminPasswordChange(options);
  const duplicateSubmission = await submitAdminPasswordChange(options);
  assert.equal(duplicateSubmission.status, "duplicate");
  assert.equal(requestCount, 1);
  assert.deepEqual(loadingStates, [true]);

  resolveRequest();
  assert.equal((await firstSubmission).status, "success");
  assert.deepEqual(loadingStates, [true, false]);
  assert.equal(lock.current, false);
});

test("password success after unmount does not clear fields, log out, or update loading state", async () => {
  let resolveRequest;
  let isMounted = true;
  let successCalled = false;
  const loadingStates = [];
  const resultPromise = submitAdminPasswordChange({
    values: {
      currentPassword: "old-password-value",
      newPassword: "new-password-value",
      confirmPassword: "new-password-value",
    },
    submissionLock: { current: false },
    changePassword: () =>
      new Promise((resolve) => {
        resolveRequest = resolve;
      }),
    isCurrent: () => isMounted,
    onSubmitting: (value) => loadingStates.push(value),
    onSuccess: () => {
      successCalled = true;
    },
  });

  assert.deepEqual(loadingStates, [true]);
  isMounted = false;
  resolveRequest();

  assert.equal((await resultPromise).status, "stale");
  assert.equal(successCalled, false);
  assert.deepEqual(loadingStates, [true]);
});

test("password failure after unmount does not invoke state or logout callbacks", async () => {
  let rejectRequest;
  let isMounted = true;
  let successCalled = false;
  const loadingStates = [];
  const resultPromise = submitAdminPasswordChange({
    values: {
      currentPassword: "old-password-value",
      newPassword: "new-password-value",
      confirmPassword: "new-password-value",
    },
    submissionLock: { current: false },
    changePassword: () =>
      new Promise((resolve, reject) => {
        rejectRequest = reject;
      }),
    isCurrent: () => isMounted,
    onSubmitting: (value) => loadingStates.push(value),
    onSuccess: () => {
      successCalled = true;
    },
  });

  isMounted = false;
  rejectRequest(Object.assign(new Error("Request failed"), { status: 500 }));

  assert.equal((await resultPromise).status, "stale");
  assert.equal(successCalled, false);
  assert.deepEqual(loadingStates, [true]);
});

test("incorrect-current-password errors stay on the page and never expose backend details", () => {
  const backendError = Object.assign(
    new Error("sensitive backend detail"),
    { status: 400, detail: "sensitive backend detail" }
  );
  let displayedError;
  let logoutCalled = false;
  const result = handleAdminPasswordChangeError(backendError, {
    logout: () => {
      logoutCalled = true;
    },
    onError: (message) => {
      displayedError = message;
    },
  });

  assert.equal(result, "error");
  assert.equal(
    displayedError,
    "The current password is incorrect. Check it and try again."
  );
  assert.equal(logoutCalled, false);
  assert.equal(displayedError.includes("sensitive"), false);
  assert.equal(
    getAdminPasswordChangeErrorMessage({ status: 503 }),
    "Unable to change your password right now. Please try again."
  );
  assert.equal(
    getAdminPasswordChangeErrorMessage({
      status: 422,
      detail: "sensitive password validation detail",
    }),
    "The password change was rejected. Check the password requirements and try again."
  );
});

test("401 password-change errors log out and redirect with an expiration notice", () => {
  let logoutNotice;
  let displayedError;
  const result = handleAdminPasswordChangeError(
    Object.assign(new Error("UNAUTHORIZED"), { status: 401 }),
    {
      logout: (notice) => {
        logoutNotice = notice;
      },
      onError: (message) => {
        displayedError = message;
      },
    }
  );

  assert.equal(result, "unauthorized");
  assert.equal(logoutNotice, "Your session has expired. Please sign in again.");
  assert.equal(displayedError, undefined);
});

test("profile submission sends only changed values and applies a successful update", async () => {
  let payload;
  let appliedAdmin;
  const result = await submitCurrentAdminProfile({
    values: { name: " Alex Updated ", email: "alex@example.com" },
    original: profileBase,
    submissionLock: { current: false },
    updateProfile: async (value) => {
      payload = value;
      return { ...profileBase, name: "Alex Updated" };
    },
    onSuccess: (admin) => {
      appliedAdmin = admin;
    },
  });

  assert.deepEqual(payload, { name: "Alex Updated" });
  assert.equal(result.status, "success");
  assert.deepEqual(appliedAdmin, result.admin);
});

test("profile completion after unmount does not call callbacks or update loading state", async () => {
  let resolveRequest;
  let isMounted = true;
  let successCalled = false;
  const loadingStates = [];
  const resultPromise = submitCurrentAdminProfile({
    values: { name: "Alex Updated", email: "alex@example.com" },
    original: profileBase,
    submissionLock: { current: false },
    updateProfile: () =>
      new Promise((resolve) => {
        resolveRequest = resolve;
      }),
    isCurrent: () => isMounted,
    onSubmitting: (value) => loadingStates.push(value),
    onSuccess: () => {
      successCalled = true;
    },
  });

  assert.deepEqual(loadingStates, [true]);
  isMounted = false;
  resolveRequest({ ...profileBase, name: "Alex Updated" });

  assert.equal((await resultPromise).status, "stale");
  assert.equal(successCalled, false);
  assert.deepEqual(loadingStates, [true]);
});

test("profile failure after unmount does not expose errors or update loading state", async () => {
  let rejectRequest;
  let isMounted = true;
  let successCalled = false;
  const loadingStates = [];
  const resultPromise = submitCurrentAdminProfile({
    values: { name: "Alex Updated", email: "alex@example.com" },
    original: profileBase,
    submissionLock: { current: false },
    updateProfile: () =>
      new Promise((resolve, reject) => {
        rejectRequest = reject;
      }),
    isCurrent: () => isMounted,
    onSubmitting: (value) => loadingStates.push(value),
    onSuccess: () => {
      successCalled = true;
    },
  });

  isMounted = false;
  rejectRequest(Object.assign(new Error("Request failed"), { status: 500 }));

  assert.equal((await resultPromise).status, "stale");
  assert.equal(successCalled, false);
  assert.deepEqual(loadingStates, [true]);
});

test("profile submission preserves validation and duplicate-email errors", async () => {
  const invalid = await submitCurrentAdminProfile({
    values: { name: "", email: "bad" },
    original: profileBase,
    submissionLock: { current: false },
    updateProfile: async () => assert.fail("Invalid form must not submit"),
  });
  assert.equal(invalid.status, "invalid");

  const conflict = Object.assign(
    new Error("An admin with this email already exists"),
    {
      status: 409,
      detail: "An admin with this email already exists",
    }
  );
  const result = await submitCurrentAdminProfile({
    values: { name: "Alex Admin", email: "used@example.com" },
    original: profileBase,
    submissionLock: { current: false },
    updateProfile: async () => {
      throw conflict;
    },
  });

  assert.equal(result.status, "error");
  assert.equal(getMyAccountProfileErrorMessage(result.error), conflict.detail);
});

test("duplicate profile submissions are ignored while the first request is pending", async () => {
  let resolveRequest;
  let requestCount = 0;
  const submissionLock = { current: false };
  const options = {
    values: { name: "Alex Updated", email: "alex@example.com" },
    original: profileBase,
    submissionLock,
    updateProfile: () => {
      requestCount += 1;
      return new Promise((resolve) => {
        resolveRequest = resolve;
      });
    },
  };

  const firstSubmission = submitCurrentAdminProfile(options);
  const duplicateSubmission = await submitCurrentAdminProfile(options);
  assert.equal(duplicateSubmission.status, "duplicate");
  assert.equal(requestCount, 1);

  resolveRequest({ ...profileBase, name: "Alex Updated" });
  assert.equal((await firstSubmission).status, "success");
  assert.equal(submissionLock.current, false);
});

test("backend validation details are displayed clearly", () => {
  const error = {
    status: 422,
    message: "Invalid profile",
    detail: [
      { loc: ["body", "email"], msg: "Email address is invalid" },
    ],
  };
  assert.equal(
    getMyAccountProfileErrorMessage(error),
    "Please check the name and email and try again."
  );
  assert.deepEqual(getBackendFieldErrors(error), {
    email: "Email address is invalid",
  });
});
