import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createServer } from "vite";

let server;
let activateComplaintRowOnKeyDown;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const complaintsPage = await server.ssrLoadModule(
    "/src/pages/ComplaintsPage.jsx"
  );
  activateComplaintRowOnKeyDown =
    complaintsPage.activateComplaintRowOnKeyDown;
});

after(async () => {
  if (server) {
    await server.close();
  }
});

test("complaint rows activate with Enter and prevent link navigation", () => {
  let activated = false;
  let prevented = false;

  activateComplaintRowOnKeyDown(
    {
      key: "Enter",
      preventDefault() {
        prevented = true;
      },
    },
    () => {
      activated = true;
    }
  );

  assert.equal(activated, true);
  assert.equal(prevented, true);
});

test("complaint rows ignore unrelated keyboard input", () => {
  let activated = false;
  let prevented = false;

  activateComplaintRowOnKeyDown(
    {
      key: "Escape",
      preventDefault() {
        prevented = true;
      },
    },
    () => {
      activated = true;
    }
  );

  assert.equal(activated, false);
  assert.equal(prevented, false);
});
