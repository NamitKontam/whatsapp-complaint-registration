import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let WorkerIssueReport;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/ComplaintWorkerAssignmentPanel.jsx"
  );
  WorkerIssueReport = module.WorkerIssueReport;
});

after(async () => {
  if (server) await server.close();
});

function renderIssueReport(overrides = {}) {
  return renderToStaticMarkup(
    createElement(WorkerIssueReport, {
      assignment: {
        is_current: true,
        status: "ISSUE_REPORTED",
        issue_reported_at: "2026-01-05T03:04:05Z",
        issue_description: "A replacement part is needed.",
        ...overrides,
      },
      saving: false,
      onRequestRework() {},
    })
  );
}

test("Admin assignment history exposes Worker issue details and rework action", () => {
  const markup = renderIssueReport();

  assert.match(markup, /Worker-reported issue/);
  assert.match(markup, /A replacement part is needed\./);
  assert.match(markup, /Reported/);
  assert.match(markup, /Request rework/);
});

test("historical issue reports remain visible without an actionable rework button", () => {
  const markup = renderIssueReport({ is_current: false });

  assert.match(markup, /A replacement part is needed\./);
  assert.doesNotMatch(markup, /Request rework/);
});
