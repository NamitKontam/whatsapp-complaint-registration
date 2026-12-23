import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";

import { buildApiUrl, normalizeApiBaseUrl } from "./apiBase.js";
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

test("Admin and Worker clients use the same configured backend origin", async () => {
  process.env.VITE_API_BASE_URL = "https://backend.example.com/";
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
    "https://backend.example.com/api/admin/departments?page=1&page_size=20",
  );
  assert.equal(
    requests[1].input,
    "https://backend.example.com/api/worker/auth/request-otp",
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
  assert.match(workerSource, /path="\/worker\/login"/);
  assert.match(workerSource, /path="\/worker\/verify-otp"/);
  assert.match(workerSource, /path="\/worker\/\*"/);
});
