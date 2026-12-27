import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let WorkerManagementDialog;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/WorkerManagementDialog.jsx"
  );
  WorkerManagementDialog = module.default;
});

after(async () => {
  if (server) await server.close();
});

function renderDialog(dialog, isSuperAdmin = false) {
  return renderToStaticMarkup(
    createElement(WorkerManagementDialog, {
      dialog,
      departments: [
        {
          id: "department-1",
          name: "Public Works",
          is_active: true,
        },
      ],
      isSuperAdmin,
      onClose() {},
      onSubmit() {},
      onSaved() {},
      onUnauthorized() {},
    })
  );
}

test("Worker creation dialog leaves consent unchecked and requires a department", () => {
  const markup = renderDialog({ type: "create" });

  assert.match(markup, /Create Worker/);
  assert.match(markup, /worker-email/);
  assert.match(markup, /\(optional\)/);
  assert.match(markup, /explicitly consented to WhatsApp notifications/);
  assert.match(markup, /<option value="department-1">Public Works<\/option>/);
  assert.doesNotMatch(markup, /type="checkbox" checked/);
  assert.doesNotMatch(markup, /invitation (?:was )?delivered/i);
});

test("Department Admin edit form does not expose Worker department changes", () => {
  const markup = renderDialog(
    {
      type: "edit",
      worker: {
        id: "worker-1",
        name: "Alex",
        phone_number: "+12025550123",
        email: "alex@example.com",
        department_id: "department-1",
      },
    },
    false
  );

  assert.match(markup, /Edit Worker/);
  assert.match(markup, /value="alex@example\.com"/);
  assert.match(markup, /Email/);
  assert.doesNotMatch(markup, /id="worker-department"/);
  assert.doesNotMatch(markup, /Changing the phone number/);
});

test("deactivation confirmation explains session revocation and reactivation", () => {
  const markup = renderDialog({
    type: "status",
    worker: { name: "Alex" },
    nextIsActive: false,
  });

  assert.match(markup, /Deactivate Worker/);
  assert.match(markup, /revokes existing sessions/);
  assert.match(markup, /will not restore those sessions/);
});
