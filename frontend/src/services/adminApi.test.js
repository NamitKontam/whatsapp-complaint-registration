import assert from "node:assert/strict";
import test from "node:test";

import { fetchComplaintMedia } from "./adminApi.js";

test("authenticated media requests return the binary response as a Blob", async () => {
  const originalFetch = globalThis.fetch;
  const blob = new Blob(["image-bytes"], { type: "image/jpeg" });
  let requestUrl;
  let requestOptions;
  globalThis.fetch = async (url, options) => {
    requestUrl = url;
    requestOptions = options;
    return {
      status: 200,
      ok: true,
      blob: async () => blob,
      json() {
        assert.fail("Successful media responses must not be parsed as JSON");
      },
    };
  };

  try {
    const controller = new AbortController();
    const responseBlob = await fetchComplaintMedia("admin-token", "message/1", {
      signal: controller.signal,
    });
    assert.equal(requestUrl, "/api/admin/complaints/media/message%2F1");
    assert.equal(requestOptions.headers.Authorization, "Bearer admin-token");
    assert.equal(requestOptions.signal, controller.signal);
    assert.equal(responseBlob, blob);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("media requests preserve the existing API error conventions", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_url, _options) => ({
    status: 401,
    ok: false,
    json: async () => ({ detail: "Unauthorized" }),
  });

  try {
    await assert.rejects(
      fetchComplaintMedia("expired-token", "message-1"),
      { message: "UNAUTHORIZED" }
    );

    globalThis.fetch = async () => ({
      status: 404,
      ok: false,
      json: async () => ({ detail: "Media not found" }),
    });
    await assert.rejects(fetchComplaintMedia("admin-token", "message-1"), {
      message: "Media not found",
    });

    globalThis.fetch = async () => ({
      status: 500,
      ok: false,
      json: async () => ({}),
    });
    await assert.rejects(fetchComplaintMedia("admin-token", "message-1"), {
      message: "Request failed (500)",
    });
  } finally {
    globalThis.fetch = originalFetch;
  }
});
