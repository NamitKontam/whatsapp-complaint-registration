import assert from "node:assert/strict";
import test from "node:test";
import { changeCurrentAdminPassword } from "./adminApi.js";

function jsonResponse(status, body) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: async () => body,
  };
}

async function withMockedFetch(mockFetch, callback) {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = mockFetch;
  try {
    return await callback();
  } finally {
    globalThis.fetch = originalFetch;
  }
}

test("password change sends an authenticated PATCH and handles 204 without JSON", async () => {
  let request;
  await withMockedFetch(async (url, options) => {
    request = { url, options };
    return {
      status: 204,
      ok: true,
      json: async () => assert.fail("204 responses must not be parsed as JSON"),
    };
  }, async () => {
    const result = await changeCurrentAdminPassword("session-token", {
      current_password: "current-password-value",
      new_password: "new-password-value",
    });
    assert.equal(result, undefined);
  });

  assert.equal(request.url, "/api/admin/auth/me/password");
  assert.equal(request.options.method, "PATCH");
  assert.equal(
    request.options.headers.Authorization,
    "Bearer session-token"
  );
  assert.deepEqual(JSON.parse(request.options.body), {
    current_password: "current-password-value",
    new_password: "new-password-value",
  });
  assert.equal(
    Object.prototype.hasOwnProperty.call(
      JSON.parse(request.options.body),
      "confirm_password"
    ),
    false
  );
});

test("password change preserves incorrect-current-password and session errors", async (t) => {
  for (const [status, detail, expectedMessage] of [
    [400, "Current password is incorrect", "Current password is incorrect"],
    [401, "Invalid token", "UNAUTHORIZED"],
  ]) {
    await t.test(`HTTP ${status}`, async () => {
      await withMockedFetch(
        async () => jsonResponse(status, { detail }),
        async () => {
          await assert.rejects(
            changeCurrentAdminPassword("session-token", {
              current_password: "current-password-value",
              new_password: "new-password-value",
            }),
            (error) =>
              error.status === status &&
              error.detail === detail &&
              error.message === expectedMessage
          );
        }
      );
    });
  }
});
