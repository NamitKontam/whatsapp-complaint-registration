import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let AdminManagementActionDialog;
let cancelAdminManagementAction;
let createAdminManagementRequestGuard;
let getAdminManagementActionButtonState;
let getAdminManagementActionDialogError;
let getAdminManagementActionIdentity;
let getAdminManagementActionErrorMessage;
let isAdminManagementActionDisabled;
let submitAdminManagementAction;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/AdminManagementActionDialog.jsx"
  );
  AdminManagementActionDialog = module.default;
  cancelAdminManagementAction = module.cancelAdminManagementAction;
  createAdminManagementRequestGuard =
    module.createAdminManagementRequestGuard;
  getAdminManagementActionButtonState =
    module.getAdminManagementActionButtonState;
  getAdminManagementActionDialogError =
    module.getAdminManagementActionDialogError;
  getAdminManagementActionIdentity =
    module.getAdminManagementActionIdentity;
  getAdminManagementActionErrorMessage =
    module.getAdminManagementActionErrorMessage;
  submitAdminManagementAction = module.submitAdminManagementAction;

  const pageModule = await server.ssrLoadModule(
    "/src/pages/AdminManagementPage.jsx"
  );
  isAdminManagementActionDisabled =
    pageModule.isAdminManagementActionDisabled;
});

after(async () => {
  if (server) await server.close();
});

const adminAccount = {
  id: "admin-1",
  name: "Alex Admin",
  role: "ADMIN",
  is_active: true,
};

test("promoting an Admin submits the requested Superadmin role", async () => {
  let request;
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock: { current: false },
    changeRole: async (...args) => {
      request = args;
      return { ...adminAccount, role: "SUPER_ADMIN" };
    },
  });

  assert.deepEqual(request, ["admin-token", "admin-1", "SUPER_ADMIN"]);
  assert.equal(result.status, "success");
  assert.equal(result.admin.role, "SUPER_ADMIN");
});

test("demoting a Superadmin submits the Admin role", async () => {
  let request;
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: {
      type: "role",
      account: { ...adminAccount, role: "SUPER_ADMIN" },
      nextRole: "ADMIN",
    },
    submissionLock: { current: false },
    changeRole: async (...args) => {
      request = args;
      return { ...adminAccount, role: "ADMIN" };
    },
  });

  assert.deepEqual(request, ["admin-token", "admin-1", "ADMIN"]);
  assert.equal(result.status, "success");
});

test("activating an inactive admin submits true", async () => {
  let request;
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: {
      type: "activation",
      account: { ...adminAccount, is_active: false },
      nextIsActive: true,
    },
    submissionLock: { current: false },
    changeActivation: async (...args) => {
      request = args;
      return { ...adminAccount, is_active: true };
    },
  });

  assert.deepEqual(request, ["admin-token", "admin-1", true]);
  assert.equal(result.status, "success");
  assert.equal(result.admin.is_active, true);
});

test("deactivating an active admin submits false", async () => {
  let request;
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: {
      type: "activation",
      account: adminAccount,
      nextIsActive: false,
    },
    submissionLock: { current: false },
    changeActivation: async (...args) => {
      request = args;
      return { ...adminAccount, is_active: false };
    },
  });

  assert.deepEqual(request, ["admin-token", "admin-1", false]);
  assert.equal(result.status, "success");
});

test("successful update calls the list refresh callback after API success", async () => {
  let refreshedAdmin;
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock: { current: false },
    changeRole: async () => ({ ...adminAccount, role: "SUPER_ADMIN" }),
    onSuccess: (updatedAdmin) => {
      refreshedAdmin = updatedAdmin;
    },
  });

  assert.equal(result.status, "success");
  assert.equal(refreshedAdmin, result.admin);
});

test("cancelling closes the confirmation without submitting", () => {
  let closeCount = 0;
  const didCancel = cancelAdminManagementAction({
    submissionLock: { current: false },
    onCancel: () => {
      closeCount += 1;
    },
  });

  assert.equal(didCancel, true);
  assert.equal(closeCount, 1);
});

test("submissions are locked while pending and duplicate calls do not reach the API", async () => {
  let resolveUpdate;
  let requestCount = 0;
  const submissionLock = { current: false };
  const options = {
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock,
    changeRole: () => {
      requestCount += 1;
      return new Promise((resolve) => {
        resolveUpdate = resolve;
      });
    },
  };

  const firstRequest = submitAdminManagementAction(options);
  assert.equal(submissionLock.current, true);
  assert.equal(
    (
      await submitAdminManagementAction({
        ...options,
        changeRole: async () => {
          requestCount += 1;
        },
      })
    ).status,
    "duplicate"
  );
  assert.equal(requestCount, 1);

  resolveUpdate({ ...adminAccount, role: "SUPER_ADMIN" });
  assert.equal((await firstRequest).status, "success");
  assert.equal(submissionLock.current, false);
});

test("cancel is ignored while an update is pending", () => {
  let closeCount = 0;
  const didCancel = cancelAdminManagementAction({
    submissionLock: { current: true },
    onCancel: () => {
      closeCount += 1;
    },
  });

  assert.equal(didCancel, false);
  assert.equal(closeCount, 0);
});

test("switching action identities hides and clears an earlier error", () => {
  const roleAction = {
    type: "role",
    account: adminAccount,
    nextRole: "SUPER_ADMIN",
  };
  const activationAction = {
    type: "activation",
    account: adminAccount,
    nextIsActive: false,
  };
  const roleIdentity = getAdminManagementActionIdentity(roleAction);
  const activationIdentity =
    getAdminManagementActionIdentity(activationAction);
  const priorError = {
    actionIdentity: roleIdentity,
    message: "Role change failed",
  };

  assert.notEqual(roleIdentity, activationIdentity);
  assert.equal(getAdminManagementActionDialogError(priorError, roleIdentity), "Role change failed");
  assert.equal(getAdminManagementActionDialogError(priorError, activationIdentity), "");
});

test("stale success after close does not call success or refresh callbacks", async () => {
  const requestGuard = createAdminManagementRequestGuard();
  const requestGeneration = requestGuard.invalidate();
  const submissionLock = { current: false };
  let resolveUpdate;
  let successCount = 0;
  const request = submitAdminManagementAction({
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock,
    isCurrent: () => requestGuard.isCurrent(requestGeneration),
    changeRole: () =>
      new Promise((resolve) => {
        resolveUpdate = resolve;
      }),
    onSuccess: () => {
      successCount += 1;
    },
  });

  requestGuard.invalidate();
  resolveUpdate({ ...adminAccount, role: "SUPER_ADMIN" });

  assert.equal((await request).status, "stale");
  assert.equal(successCount, 0);
  assert.equal(submissionLock.current, false);
});

test("stale failure after close cannot populate a subsequent dialog", async () => {
  const requestGuard = createAdminManagementRequestGuard();
  const requestGeneration = requestGuard.invalidate();
  const action = {
    type: "role",
    account: adminAccount,
    nextRole: "SUPER_ADMIN",
  };
  const actionIdentity = getAdminManagementActionIdentity(action);
  let rejectUpdate;
  const request = submitAdminManagementAction({
    token: "admin-token",
    action,
    submissionLock: { current: false },
    isCurrent: () => requestGuard.isCurrent(requestGeneration),
    changeRole: () =>
      new Promise((resolve, reject) => {
        rejectUpdate = reject;
      }),
  });

  requestGuard.invalidate();
  rejectUpdate(Object.assign(new Error("Request failed (500)"), { status: 500 }));

  const result = await request;
  assert.equal(result.status, "stale");
  assert.equal(
    getAdminManagementActionDialogError(
      { actionIdentity: null, message: "" },
      actionIdentity
    ),
    ""
  );
});

test("switching target while a request is pending suppresses stale completion", async () => {
  const requestGuard = createAdminManagementRequestGuard();
  const oldGeneration = requestGuard.invalidate();
  const submissionLock = { current: false };
  let resolveOldRequest;
  let oldSuccessCount = 0;
  let newSuccessCount = 0;
  let roleRequestCount = 0;
  let activationRequestCount = 0;
  const oldRequest = submitAdminManagementAction({
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock,
    isCurrent: () => requestGuard.isCurrent(oldGeneration),
    changeRole: () => {
      roleRequestCount += 1;
      return new Promise((resolve) => {
        resolveOldRequest = resolve;
      });
    },
    onSuccess: () => {
      oldSuccessCount += 1;
    },
  });

  requestGuard.invalidate();
  const newGeneration = requestGuard.invalidate();
  const nextAction = {
    type: "activation",
    account: { ...adminAccount, id: "admin-2", is_active: false },
    nextIsActive: true,
  };
  const duplicate = await submitAdminManagementAction({
    token: "admin-token",
    action: nextAction,
    submissionLock,
    isCurrent: () => requestGuard.isCurrent(newGeneration),
    changeActivation: async () => {
      activationRequestCount += 1;
    },
  });

  assert.equal(duplicate.status, "duplicate");
  assert.equal(submissionLock.current, true);
  resolveOldRequest({ ...adminAccount, role: "SUPER_ADMIN" });
  assert.equal((await oldRequest).status, "stale");
  assert.equal(oldSuccessCount, 0);
  assert.equal(roleRequestCount, 1);
  assert.equal(submissionLock.current, false);

  const newRequest = await submitAdminManagementAction({
    token: "admin-token",
    action: nextAction,
    submissionLock,
    isCurrent: () => requestGuard.isCurrent(newGeneration),
    changeActivation: async () => {
      activationRequestCount += 1;
      return { ...nextAction.account, is_active: true };
    },
    onSuccess: () => {
      newSuccessCount += 1;
    },
  });
  assert.equal(newRequest.status, "success");
  assert.equal(activationRequestCount, 1);
  assert.equal(newSuccessCount, 1);
});

test("pending button state is accessible and duplicate submissions stay blocked", async () => {
  const action = { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" };
  assert.deepEqual(getAdminManagementActionButtonState(action, true), {
    disabled: true,
    busy: true,
    label: "Saving…",
  });

  let resolveUpdate;
  const submissionLock = { current: false };
  const firstRequest = submitAdminManagementAction({
    token: "admin-token",
    action,
    submissionLock,
    changeRole: () =>
      new Promise((resolve) => {
        resolveUpdate = resolve;
      }),
  });
  assert.equal(submissionLock.current, true);
  assert.equal(
    (
      await submitAdminManagementAction({
        token: "admin-token",
        action,
        submissionLock,
      })
    ).status,
    "duplicate"
  );
  resolveUpdate({ ...adminAccount, role: "SUPER_ADMIN" });
  await firstRequest;
  assert.deepEqual(getAdminManagementActionButtonState(action, false), {
    disabled: false,
    busy: false,
    label: "Change role to Super Admin",
  });
});

test("self-demotion and self-deactivation are disabled but other admins remain actionable", () => {
  const selfSuperadmin = {
    ...adminAccount,
    id: "current-admin",
    role: "SUPER_ADMIN",
    is_active: true,
  };

  assert.equal(
    isAdminManagementActionDisabled(
      selfSuperadmin,
      selfSuperadmin.id,
      "role"
    ),
    true
  );
  assert.equal(
    isAdminManagementActionDisabled(
      selfSuperadmin,
      selfSuperadmin.id,
      "activation"
    ),
    true
  );
  assert.equal(
    isAdminManagementActionDisabled(selfSuperadmin, "another-admin", "role"),
    false
  );
  assert.equal(
    isAdminManagementActionDisabled(selfSuperadmin, "another-admin", "activation"),
    false
  );
});

test("permission, missing-account, and conflict errors are explained", () => {
  assert.match(
    getAdminManagementActionErrorMessage(
      { status: 403, detail: "Not permitted" },
      { type: "role" }
    ),
    /not permitted/i
  );
  assert.match(
    getAdminManagementActionErrorMessage(
      { status: 401, message: "UNAUTHORIZED" },
      { type: "role" }
    ),
    /session has expired/
  );
  assert.match(
    getAdminManagementActionErrorMessage(
      { status: 404, detail: "Admin not found" },
      { type: "activation" }
    ),
    /may no longer exist/
  );
  assert.equal(
    getAdminManagementActionErrorMessage(
      {
        status: 409,
        detail: "At least one active Superadmin must remain",
      },
      { type: "role" }
    ),
    "At least one active Super Admin must remain"
  );
});

test("failed updates retain backend details and release the submission lock", async () => {
  const submissionLock = { current: false };
  const result = await submitAdminManagementAction({
    token: "admin-token",
    action: { type: "role", account: adminAccount, nextRole: "SUPER_ADMIN" },
    submissionLock,
    changeRole: async () => {
      throw Object.assign(new Error("Request failed (500)"), {
        status: 409,
        detail: "At least one active Superadmin must remain",
      });
    },
  });

  assert.equal(result.status, "error");
  assert.equal(submissionLock.current, false);
  assert.equal(
    getAdminManagementActionErrorMessage(result.error, { type: "role" }),
    "At least one active Super Admin must remain"
  );
  assert.equal(
    getAdminManagementActionErrorMessage(
      Object.assign(new Error("Request failed (500)"), { status: 500 }),
      { type: "activation" }
    ),
    "Request failed (500)"
  );
});

test("role and deactivation confirmations expose accessible details", () => {
  const roleMarkup = renderToStaticMarkup(
    createElement(AdminManagementActionDialog, {
      open: true,
      action: {
        type: "role",
        account: adminAccount,
        nextRole: "SUPER_ADMIN",
      },
      token: "admin-token",
      onClose() {},
      onSuccess() {},
    })
  );
  assert.match(roleMarkup, /aria-labelledby="admin-management-action-title"/);
  assert.match(
    roleMarkup,
    /aria-describedby="admin-management-action-description"/
  );
  assert.match(roleMarkup, /Alex Admin&#x27;s role\?/);
  assert.match(roleMarkup, /from Admin to Super Admin/);
  assert.match(roleMarkup, /aria-busy="false"/);
  assert.match(roleMarkup, /Change role to Super Admin/);

  const deactivationMarkup = renderToStaticMarkup(
    createElement(AdminManagementActionDialog, {
      open: true,
      action: {
        type: "activation",
        account: adminAccount,
        nextIsActive: false,
      },
      token: "admin-token",
      onClose() {},
      onSuccess() {},
    })
  );
  assert.match(
    deactivationMarkup,
    /status from Active to Inactive/
  );
  assert.match(deactivationMarkup, /prevent access to the admin system/);
  assert.match(deactivationMarkup, /Deactivate account/);
});
