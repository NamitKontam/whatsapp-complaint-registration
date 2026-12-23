import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createServer } from "vite";

let server;
let saveCurrentAdminProfile;
let getAuthProfileErrorMessage;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const authModule = await server.ssrLoadModule("/src/context/AuthContext.jsx");
  saveCurrentAdminProfile = authModule.saveCurrentAdminProfile;
  getAuthProfileErrorMessage = authModule.getAuthProfileErrorMessage;
});

after(async () => {
  if (server) await server.close();
});

test("profile update applies the returned profile without changing its token", async () => {
  const token = "existing-token";
  const profile = { id: "admin-1", name: "Updated Name" };
  let appliedProfile;
  let request;

  const result = await saveCurrentAdminProfile({
    token,
    profile: { name: "Updated Name" },
    updateProfile: async (...args) => {
      request = args;
      return profile;
    },
    onProfile: (value) => {
      appliedProfile = value;
    },
  });

  assert.deepEqual(request, [token, { name: "Updated Name" }]);
  assert.deepEqual(result, profile);
  assert.deepEqual(appliedProfile, profile);
  assert.equal(token, "existing-token");
});

test("profile update preserves failed form state and does not apply failed response", async () => {
  const conflict = Object.assign(new Error("Email already used"), {
    status: 409,
    detail: "Email already used",
  });
  let applied = false;
  let unauthorized = false;

  await assert.rejects(
    saveCurrentAdminProfile({
      token: "token-1",
      profile: { email: "used@example.com" },
      updateProfile: async () => {
        throw conflict;
      },
      onProfile: () => {
        applied = true;
      },
      onUnauthorized: () => {
        unauthorized = true;
      },
    }),
    (error) => error === conflict
  );
  assert.equal(applied, false);
  assert.equal(unauthorized, false);
});

test("current 401 invalidates the session but other update failures do not", async () => {
  const unauthorizedError = Object.assign(new Error("UNAUTHORIZED"), {
    status: 401,
  });
  let invalidated = false;

  await assert.rejects(
    saveCurrentAdminProfile({
      token: "token-1",
      profile: { name: "Alex" },
      updateProfile: async () => {
        throw unauthorizedError;
      },
      onUnauthorized: () => {
        invalidated = true;
      },
    }),
    (error) => error === unauthorizedError
  );
  assert.equal(invalidated, true);
});

test("stale profile update responses are not applied", async () => {
  let applied = false;

  await assert.rejects(
    saveCurrentAdminProfile({
      token: "old-token",
      profile: { name: "Stale Name" },
      updateProfile: async () => ({ id: "old-admin" }),
      isCurrent: () => false,
      onProfile: () => {
        applied = true;
      },
    }),
    /session changed/
  );
  assert.equal(applied, false);
});

test("profile-load error messages remain useful for server and unknown errors", () => {
  assert.equal(
    getAuthProfileErrorMessage(new Error("Profile service unavailable")),
    "Profile service unavailable"
  );
  assert.equal(
    getAuthProfileErrorMessage(new Error("UNAUTHORIZED")),
    "Unable to load your admin profile. Please try again."
  );
});
