import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let ComplaintDistributionPanel;
let DistributionResultSummary;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/ComplaintDistributionPanel.jsx"
  );
  ComplaintDistributionPanel = module.default;
  DistributionResultSummary = module.DistributionResultSummary;
});

after(async () => {
  if (server) await server.close();
});

test("distribution requires an explicit confirmation before execution", () => {
  const markup = renderToStaticMarkup(
    createElement(ComplaintDistributionPanel, {
      departments: [{ id: "department-1", name: "Public Works" }],
      token: "admin-token",
      onRefresh() {},
    })
  );

  assert.match(markup, /Distribute complaints/);
  assert.doesNotMatch(markup, /Confirm automatic distribution/);
});

test("distribution result displays backend counts and no-Admin outcome", () => {
  const markup = renderToStaticMarkup(
    createElement(DistributionResultSummary, {
      result: {
        department_id: "department-1",
        assigned_count: 0,
        eligible_unassigned_complaints_processed: 3,
        eligible_admin_count: 0,
        assignments: [],
        unassigned_complaint_count: 3,
        unassigned_due_to_no_eligible_admin: true,
      },
    })
  );

  assert.match(markup, /No eligible Admins were available/);
  assert.match(markup, /Eligible complaints processed/);
  assert.match(markup, /Complaints left unassigned/);
  assert.match(markup, /3/);
});
