import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement, Fragment } from "react";
import { JSDOM } from "jsdom";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let createRoot;
let WorkerIssueReport;
let WorkerAssignmentAttachments;
let dom;
let originalFetch;
let originalGlobals;
let originalCreateObjectURL;
let originalRevokeObjectURL;
let originalAnchorClick;

before(async () => {
  originalFetch = globalThis.fetch;
  originalGlobals = new Map(
    ["window", "document", "navigator", "localStorage", "HTMLElement"].map(
      (key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]
    )
  );
  dom = new JSDOM("<!doctype html><html><body></body></html>", {
    url: "http://localhost",
  });
  globalThis.window = dom.window;
  globalThis.document = dom.window.document;
  globalThis.HTMLElement = dom.window.HTMLElement;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: dom.window.navigator,
  });
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: dom.window.localStorage,
  });
  originalCreateObjectURL = URL.createObjectURL;
  originalRevokeObjectURL = URL.revokeObjectURL;
  originalAnchorClick = dom.window.HTMLAnchorElement.prototype.click;
  ({ createRoot } = await import("react-dom/client"));
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const module = await server.ssrLoadModule(
    "/src/components/ComplaintWorkerAssignmentPanel.jsx"
  );
  WorkerIssueReport = module.WorkerIssueReport;
  WorkerAssignmentAttachments = module.WorkerAssignmentAttachments;
});

after(async () => {
  if (server) await server.close();
  globalThis.fetch = originalFetch;
  URL.createObjectURL = originalCreateObjectURL;
  URL.revokeObjectURL = originalRevokeObjectURL;
  dom.window.HTMLAnchorElement.prototype.click = originalAnchorClick;
  for (const [key, descriptor] of originalGlobals) {
    if (descriptor) {
      Object.defineProperty(globalThis, key, descriptor);
    } else {
      delete globalThis[key];
    }
  }
  delete globalThis.IS_REACT_ACT_ENVIRONMENT;
  dom.window.close();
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

function attachment(id, overrides = {}) {
  return {
    id,
    assignment_id: "assignment-a",
    original_filename: "inspection report.pdf",
    mime_type: "application/pdf",
    file_size_bytes: 1572864,
    uploader_worker_id: "worker-a",
    created_at: "2026-12-20T10:30:00Z",
    ...overrides,
  };
}

function response(body, status = 200, contentType = "application/json") {
  const bodyContent =
    contentType === "application/json" ? JSON.stringify(body) : body;
  return new Response(bodyContent, {
    status,
    headers: { "Content-Type": contentType },
  });
}

async function withFetch(fetchImpl, callback) {
  globalThis.fetch = fetchImpl;
  dom.window.localStorage.setItem("admin_token", "admin-test-token");
  try {
    return await callback();
  } finally {
    globalThis.fetch = originalFetch;
  }
}

async function mountAttachments(props) {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(createElement(WorkerAssignmentAttachments, props));
  });
  return {
    container,
    async rerender(nextProps = props) {
      await act(async () => {
        root.render(createElement(WorkerAssignmentAttachments, nextProps));
      });
    },
    async unmount() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

async function flushReact() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function attachmentProps(overrides = {}) {
  return {
    complaintId: "complaint-1",
    assignment: {
      id: "assignment-a",
      worker_name: "Field Worker",
    },
    token: "admin-test-token",
    logout() {},
    ...overrides,
  };
}

test("assignment attachments show filename, readable size, and upload date", async () => {
  let fetchCount = 0;
  await withFetch(async () => {
    fetchCount += 1;
    return response([attachment("attachment-a")]);
  }, async () => {
    const props = attachmentProps();
    const mounted = await mountAttachments(props);
    try {
      await flushReact();
      assert.match(mounted.container.textContent, /inspection report\.pdf/);
      assert.match(mounted.container.textContent, /1\.5 MB/);
      assert.match(mounted.container.textContent, /Uploaded/);
      assert.equal(
        mounted.container.querySelector("time").getAttribute("dateTime"),
        "2026-12-20T10:30:00Z"
      );
      await mounted.rerender();
      await flushReact();
      assert.equal(fetchCount, 1);
    } finally {
      await mounted.unmount();
    }
  });
});

test("assignment attachments show an empty state and loading then error states", async () => {
  await withFetch(async () => response([]), async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      assert.match(mounted.container.textContent, /No attachments uploaded/);
    } finally {
      await mounted.unmount();
    }
  });

  let rejectResponse;
  await withFetch(
    () =>
      new Promise((resolve) => {
        rejectResponse = resolve;
      }),
    async () => {
      const mounted = await mountAttachments(attachmentProps());
      try {
        assert.match(mounted.container.textContent, /Loading attachments/);
        await act(async () => {
          rejectResponse(
            response(
              { detail: "Storage unavailable" },
              503
            )
          );
          await Promise.resolve();
          await Promise.resolve();
        });
        await flushReact();
        assert.match(
          mounted.container.querySelector('[role="alert"]').textContent,
          /temporarily unavailable/
        );
        assert.ok(
          Array.from(mounted.container.querySelectorAll("button")).some(
            (button) => button.textContent.includes("Retry attachments")
          )
        );
      } finally {
        await mounted.unmount();
      }
    }
  );
});

test("assignment attachment download uses authenticated Blob and original filename", async () => {
  const fetchCalls = [];
  const createdUrls = [];
  const revokedUrls = [];
  const clickedLinks = [];
  URL.createObjectURL = (blob) => {
    assert.ok(blob instanceof Blob);
    createdUrls.push("blob:worker-attachment");
    return "blob:worker-attachment";
  };
  URL.revokeObjectURL = (objectUrl) => revokedUrls.push(objectUrl);
  dom.window.HTMLAnchorElement.prototype.click = function click() {
    clickedLinks.push({ href: this.href, filename: this.download });
  };

  await withFetch(async (input, options = {}) => {
    const url = new URL(input, "http://localhost");
    fetchCalls.push({ path: url.pathname, headers: options.headers });
    if (url.pathname.endsWith("/attachments")) {
      return response([attachment("attachment-a")]);
    }
    return response(
      new Blob(["pdf bytes"], { type: "application/pdf" }),
      200,
      "application/pdf"
    );
  }, async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      const button = mounted.container.querySelector(
        'button[aria-label="Download inspection report.pdf"]'
      );
      assert.ok(button);
      await act(async () => {
        button.click();
        await Promise.resolve();
        await Promise.resolve();
      });
      await flushReact();
      await new Promise((resolve) => dom.window.setTimeout(resolve, 5));

      assert.equal(fetchCalls.length, 2);
      assert.match(fetchCalls[1].path, /attachment-a\/download$/);
      assert.equal(
        fetchCalls[1].headers.Authorization,
        "Bearer admin-test-token"
      );
      assert.deepEqual(createdUrls, ["blob:worker-attachment"]);
      assert.deepEqual(revokedUrls, ["blob:worker-attachment"]);
      assert.deepEqual(clickedLinks, [
        {
          href: "blob:worker-attachment",
          filename: "inspection report.pdf",
        },
      ]);
    } finally {
      await mounted.unmount();
    }
  });
});

test("failed assignment attachment downloads display an error without creating a URL", async () => {
  let createUrlCalls = 0;
  URL.createObjectURL = () => {
    createUrlCalls += 1;
    return "blob:unexpected";
  };

  await withFetch(async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/attachments")) {
      return response([attachment("attachment-a")]);
    }
    return response({ detail: "Storage unavailable" }, 503);
  }, async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      await act(async () => {
        mounted.container
          .querySelector(
            'button[aria-label="Download inspection report.pdf"]'
          )
          .click();
        await Promise.resolve();
        await Promise.resolve();
      });
      await flushReact();
      assert.match(
        mounted.container.querySelector('[role="alert"]').textContent,
        /temporarily unavailable/
      );
      assert.equal(createUrlCalls, 0);
    } finally {
      await mounted.unmount();
    }
  });
});

test("multiple assignments load their own attachment lists independently", async () => {
  const listRequests = [];
  await withFetch(async (input) => {
    const path = new URL(input, "http://localhost").pathname;
    const assignmentId = path.includes("/assignment-a/")
      ? "assignment-a"
      : "assignment-b";
    listRequests.push(assignmentId);
    return response([
      attachment(`attachment-${assignmentId}`, {
        assignment_id: assignmentId,
        original_filename: `${assignmentId}.pdf`,
      }),
    ]);
  }, async () => {
    const container = document.createElement("div");
    document.body.append(container);
    const root = createRoot(container);
    await act(async () => {
      root.render(
        createElement(
          Fragment,
          null,
          createElement(WorkerAssignmentAttachments, {
            ...attachmentProps(),
            assignment: { id: "assignment-a", worker_name: "Worker A" },
          }),
          createElement(WorkerAssignmentAttachments, {
            ...attachmentProps(),
            assignment: { id: "assignment-b", worker_name: "Worker B" },
          })
        )
      );
    });
    try {
      await flushReact();
      const first = container.querySelector(
        '[data-assignment-id="assignment-a"]'
      );
      const second = container.querySelector(
        '[data-assignment-id="assignment-b"]'
      );
      assert.match(first.textContent, /assignment-a\.pdf/);
      assert.doesNotMatch(first.textContent, /assignment-b\.pdf/);
      assert.match(second.textContent, /assignment-b\.pdf/);
      assert.doesNotMatch(second.textContent, /assignment-a\.pdf/);
      assert.deepEqual(listRequests.sort(), ["assignment-a", "assignment-b"]);
    } finally {
      await act(async () => root.unmount());
      container.remove();
    }
  });
});
