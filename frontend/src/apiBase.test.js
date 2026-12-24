import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import {
  buildApiUrl,
  fetchApi,
  normalizeApiBaseUrl,
  shouldAddNgrokWarningHeader,
} from "./apiBase.js";
import { fetchDepartments } from "./services/adminApi.js";
import { requestWorkerOtp } from "./worker/workerApi.js";

test("API base normalizes an origin with a trailing slash", () => {
  assert.equal(
    normalizeApiBaseUrl("https://backend.example.com///"),
    "https://backend.example.com",
  );
});

test("API base accepts an origin without /api and does not duplicate it", () => {
  const origin = "https://backend.example.com";
  assert.equal(buildApiUrl("/api/admin/me", origin), "https://backend.example.com/api/admin/me");
  assert.equal(
    buildApiUrl("/api/worker/me", `${origin}/api/`),
    "https://backend.example.com/api/worker/me",
  );
});

test("missing API origin preserves relative development behavior", () => {
  assert.equal(buildApiUrl("/api/admin/me", ""), "/api/admin/me");
  assert.equal(buildApiUrl("/api/worker/me", "   "), "/api/worker/me");
});

test("ngrok warning header is restricted to HTTPS supported ngrok hosts", () => {
  assert.equal(
    shouldAddNgrokWarningHeader("https://staging.ngrok-free.dev"),
    true,
  );
  assert.equal(
    shouldAddNgrokWarningHeader("https://staging.example.ngrok.app"),
    true,
  );
  assert.equal(
    shouldAddNgrokWarningHeader("http://staging.ngrok-free.dev"),
    false,
  );
  assert.equal(
    shouldAddNgrokWarningHeader("https://backend.example.com"),
    false,
  );
  assert.equal(
    shouldAddNgrokWarningHeader("https://ngrok-free.dev.attacker.example"),
    false,
  );
});

test("Admin and Worker requests share the ngrok header and preserve other headers", async () => {
  process.env.VITE_API_BASE_URL = "https://staging.ngrok-free.dev/";
  const originalFetch = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (input, options) => {
    requests.push({ input: String(input), options });
    return {
      ok: true,
      status: 200,
      json: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
    };
  };

  try {
    await fetchDepartments("admin-token", { page: 1, pageSize: 20 });
    await requestWorkerOtp("+15550000000");
  } finally {
    globalThis.fetch = originalFetch;
    delete process.env.VITE_API_BASE_URL;
  }

  assert.equal(
    requests[0].input,
    "https://staging.ngrok-free.dev/api/admin/departments?page=1&page_size=20",
  );
  assert.equal(
    requests[1].input,
    "https://staging.ngrok-free.dev/api/worker/auth/request-otp",
  );
  assert.equal(
    requests[0].options.headers.get("ngrok-skip-browser-warning"),
    "true",
  );
  assert.equal(
    requests[0].options.headers.get("authorization"),
    "Bearer admin-token",
  );
  assert.equal(requests[0].options.headers.get("content-type"), "application/json");
  assert.equal(
    requests[1].options.headers.get("ngrok-skip-browser-warning"),
    "true",
  );
  assert.equal(requests[1].options.headers.get("accept"), "application/json");
  assert.equal(requests[1].options.headers.get("content-type"), "application/json");
});

test("ordinary production and local API origins do not get the ngrok header", async () => {
  const originalFetch = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (input, options) => {
    requests.push({ input: String(input), options });
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  try {
    await fetchApi(
      "/api/admin/me",
      { headers: { Accept: "application/json" } },
      "https://api.example.com",
    );
    await fetchApi(
      "/api/worker/me",
      { headers: { Accept: "application/json" } },
      "http://127.0.0.1:8000",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.deepEqual(
    requests.map(({ options }) => options.headers),
    [
      { Accept: "application/json" },
      { Accept: "application/json" },
    ],
  );
});

test("fetchApi includes cookies when requested and preserves fetch options", async () => {
  const originalFetch = globalThis.fetch;
  const controller = new AbortController();
  let captured;
  globalThis.fetch = async (input, options) => {
    captured = { input: String(input), options };
    return { ok: true, status: 200 };
  };

  const fetchOptions = {
    method: "POST",
    body: JSON.stringify({ value: "test" }),
    signal: controller.signal,
    credentials: "include",
    cache: "no-store",
    headers: {
      Accept: "application/json",
      "X-Caller-Header": "preserved",
    },
  };

  try {
    await fetchApi(
      "/api/worker/auth/refresh",
      fetchOptions,
      "https://api.example.com",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(captured.input, "https://api.example.com/api/worker/auth/refresh");
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.options.body, fetchOptions.body);
  assert.equal(captured.options.signal, controller.signal);
  assert.equal(captured.options.credentials, "include");
  assert.equal(captured.options.cache, "no-store");
  assert.deepEqual(captured.options.headers, fetchOptions.headers);
});

test("ngrok default header overrides caller value and preserves other options", async () => {
  const originalFetch = globalThis.fetch;
  let captured;
  globalThis.fetch = async (input, options) => {
    captured = { input: String(input), options };
    return { ok: true, status: 200 };
  };

  try {
    await fetchApi(
      "/api/admin/auth/refresh",
      {
        method: "POST",
        credentials: "include",
        headers: {
          Accept: "application/json",
          "X-Caller-Header": "preserved",
          "ngrok-skip-browser-warning": "caller-value",
        },
      },
      "https://staging.ngrok-free.dev",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.equal(
    captured.input,
    "https://staging.ngrok-free.dev/api/admin/auth/refresh",
  );
  assert.equal(captured.options.method, "POST");
  assert.equal(captured.options.credentials, "include");
  assert.equal(captured.options.headers.get("accept"), "application/json");
  assert.equal(captured.options.headers.get("x-caller-header"), "preserved");
  assert.equal(
    captured.options.headers.get("ngrok-skip-browser-warning"),
    "true",
  );
});

test("Vercel configuration provides SPA fallback without rewriting API routes", async () => {
  const config = JSON.parse(
    await readFile(new URL("../vercel.json", import.meta.url), "utf8"),
  );
  const rewrites = config.rewrites;

  assert.equal(rewrites.length, 1);
  assert.equal(rewrites[0].destination, "/index.html");

  const fallback = new RegExp(`^${rewrites[0].source}$`);
  assert.match("/worker/assignments", fallback);
  assert.match("/admin/complaints", fallback);
  assert.doesNotMatch("/api/worker/me", fallback);
  assert.doesNotMatch("/api/admin/auth/login", fallback);
});

test("Admin and Worker route namespaces remain independent", async () => {
  const routerSource = await readFile(
    new URL("./AppRouter.jsx", import.meta.url),
    "utf8",
  );
  const workerSource = await readFile(
    new URL("./worker/WorkerApplication.jsx", import.meta.url),
    "utf8",
  );

  assert.match(routerSource, /path:\s*"\/worker\/\*"/);
  assert.match(routerSource, /path:\s*"\*"/);
  assert.match(workerSource, /path="login"/);
  assert.match(workerSource, /path="verify-otp"/);
  assert.match(workerSource, /path="\*"/);
});
