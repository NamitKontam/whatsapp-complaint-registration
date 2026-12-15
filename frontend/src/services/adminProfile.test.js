import assert from "node:assert/strict";
import test from "node:test";
import { requestAdminProfile } from "./adminProfile.js";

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

test("profile refresh returns and applies the current admin profile", async () => {
  const profile = { id: "admin-1", role: "SUPER_ADMIN" };
  let appliedProfile;
  let request;

  await withMockedFetch(async (url, options) => {
    request = { url, options };
    return jsonResponse(200, profile);
  }, async () => {
    const result = await requestAdminProfile("token-1", {
      onProfile: (value) => {
        appliedProfile = value;
      },
    });

    assert.deepEqual(result, profile);
  });

  assert.deepEqual(appliedProfile, profile);
  assert.equal(request.url, "/api/admin/auth/me");
  assert.equal(request.options.headers.Authorization, "Bearer token-1");
});

test("a current 401 invokes session invalidation and preserves error status", async () => {
  let invalidated = false;

  await withMockedFetch(
    async () => jsonResponse(401, { detail: "Invalid token" }),
    async () => {
      await assert.rejects(
        requestAdminProfile("token-1", {
          onUnauthorized: () => {
            invalidated = true;
          },
        }),
        (error) =>
          error.message === "Invalid token" &&
          error.status === 401 &&
          error.detail === "Invalid token"
      );
    }
  );

  assert.equal(invalidated, true);
});

test("403 and 5xx responses preserve the session", async (t) => {
  for (const status of [403, 503]) {
    await t.test(`status ${status}`, async () => {
      let invalidated = false;
      await withMockedFetch(
        async () => jsonResponse(status, { detail: "Request rejected" }),
        async () => {
          await assert.rejects(
            requestAdminProfile("token-1", {
              onUnauthorized: () => {
                invalidated = true;
              },
            }),
            (error) => error.status === status
          );
        }
      );
      assert.equal(invalidated, false);
    });
  }
});

test("network failures propagate without invalidating the session", async () => {
  const networkError = new TypeError("Network unavailable");
  let invalidated = false;

  await withMockedFetch(async () => {
    throw networkError;
  }, async () => {
    await assert.rejects(
      requestAdminProfile("token-1", {
        onUnauthorized: () => {
          invalidated = true;
        },
      }),
      (error) => error === networkError
    );
  });

  assert.equal(invalidated, false);
});

test("stale profile responses cannot overwrite the current admin", async () => {
  let resolveResponse;
  let isCurrent = true;
  let appliedProfile;
  const pendingResponse = new Promise((resolve) => {
    resolveResponse = resolve;
  });

  await withMockedFetch(async () => pendingResponse, async () => {
    const refresh = requestAdminProfile("old-token", {
      isCurrent: () => isCurrent,
      onProfile: (profile) => {
        appliedProfile = profile;
      },
    });
    isCurrent = false;
    resolveResponse(jsonResponse(200, { id: "stale-admin" }));

    await assert.rejects(refresh, /session changed/);
  });

  assert.equal(appliedProfile, undefined);
});
