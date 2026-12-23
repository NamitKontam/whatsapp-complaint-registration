import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let ComplaintRoutingAction;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  ComplaintRoutingAction = (
    await server.ssrLoadModule("/src/components/ComplaintRoutingAction.jsx")
  ).default;
});

after(async () => {
  if (server) await server.close();
});

const complaint = {
  complaint_number: "CMP-1",
  status: "SUBMITTED",
};

test("routing action is hidden for regular Admins", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintRoutingAction, {
      role: "ADMIN",
      complaint,
      onOpen() {},
    })
  );

  assert.equal(markup, "");
});

test("Super Admin routing action is shown and lifecycle-gated", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintRoutingAction, {
      role: "SUPER_ADMIN",
      complaint: { ...complaint, status: "RESOLVED" },
      onOpen() {},
    })
  );

  assert.match(markup, /Manage routing/);
  assert.match(markup, /disabled=""/);
});
