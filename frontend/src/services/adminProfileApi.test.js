import assert from "node:assert/strict";
import test from "node:test";
import { updateCurrentAdminProfile } from "./adminApi.js";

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

test("current profile update sends an authenticated PATCH with only profile fields", async () => {
  const profile = { id: "admin-1", name: "Alex Admin", email: "alex@example.com" };
  let request;

  await withMockedFetch(async (url, options) => {
    request = { url, options };
    return jsonResponse(200, profile);
  }, async () => {
    const result = await updateCurrentAdminProfile("token-1", {
      name: "Alex Admin",
      email: "alex@example.com",
    });
    assert.deepEqual(result, profile);
  });

  assert.equal(request.url, "/api/admin/auth/me");
  assert.equal(request.options.method, "PATCH");
  assert.equal(request.options.headers.Authorization, "Bearer token-1");
  assert.deepEqual(JSON.parse(request.options.body), {
    name: "Alex Admin",
    email: "alex@example.com",
  });
});

test("current profile update preserves status and backend error detail", async (t) => {
  for (const [status, detail] of [
    [409, "An admin with this email already exists"],
    [403, "Not permitted"],
    [404, "Admin not found"],
  ]) {
    await t.test(`HTTP ${status}`, async () => {
      await withMockedFetch(
        async () => jsonResponse(status, { detail }),
        async () => {
          await assert.rejects(
            updateCurrentAdminProfile("token-1", { email: "used@example.com" }),
            (error) =>
              error.status === status &&
              error.detail === detail &&
              error.message === detail
          );
        }
      );
    });
  }
});
