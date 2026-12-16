import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let LoginNotice;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const loginModule = await server.ssrLoadModule("/src/pages/LoginPage.jsx");
  LoginNotice = loginModule.LoginNotice;
});

after(async () => {
  if (server) await server.close();
});

test("login screen displays the password-change success notice accessibly", () => {
  const markup = renderToStaticMarkup(
    createElement(LoginNotice, {
      message:
        "Password changed successfully. Please sign in with your new password.",
    })
  );
  assert.match(markup, /role="status"/);
  assert.match(markup, /aria-live="polite"/);
  assert.match(markup, /Password changed successfully/);
});
