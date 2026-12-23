import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let DepartmentManagementStateRow;
let Pagination;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/pages/DepartmentManagementPage.jsx"
  );
  DepartmentManagementStateRow = module.DepartmentManagementStateRow;
  Pagination = module.Pagination;
});

after(async () => {
  if (server) await server.close();
});

function renderState(state, overrides = {}) {
  return renderToStaticMarkup(
    createElement(DepartmentManagementStateRow, {
      state,
      colSpan: 5,
      emptyTitle: "No departments yet",
      emptyMessage: "Create a department to get started.",
      message: "Unable to load departments.",
      onRetry() {},
      ...overrides,
    })
  );
}

test("department table exposes an accessible loading state", () => {
  const markup = renderState("loading");

  assert.match(markup, /role="status"/);
  assert.match(markup, /Loading…/);
});

test("pagination renders the calculated first item, last item, and total", () => {
  const markup = renderToStaticMarkup(
    createElement(Pagination, {
      page: 3,
      pageCount: 3,
      total: 27,
      pageSize: 10,
      onPageChange() {},
      label: "Departments",
    })
  );

  assert.match(markup, /Showing 21–27 of 27/);
});

test("department table explains the empty state", () => {
  const markup = renderState("empty");

  assert.match(markup, /No departments yet/);
  assert.match(markup, /Create a department to get started/);
});

test("department table exposes errors and a retry action", () => {
  const markup = renderState("error", {
    message: "Departments unavailable",
  });

  assert.match(markup, /role="alert"/);
  assert.match(markup, /Departments unavailable/);
  assert.match(markup, /Try again/);
});
