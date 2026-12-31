import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { act, createElement, Fragment } from "react";
import { JSDOM } from "jsdom";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let createRoot;
let WorkerIssueReport;
let WorkerReworkAction;
let RequestReworkDialog;
let WorkerActionEvents;
let WorkerAssignmentAttachments;
let WorkerAssignmentHistoryTimeline;
let buildAssignmentHistoryTimeline;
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
  WorkerReworkAction = module.WorkerReworkAction;
  RequestReworkDialog = module.RequestReworkDialog;
  WorkerActionEvents = module.WorkerActionEvents;
  WorkerAssignmentAttachments = module.WorkerAssignmentAttachments;
  WorkerAssignmentHistoryTimeline = module.WorkerAssignmentHistoryTimeline;
  buildAssignmentHistoryTimeline = module.buildAssignmentHistoryTimeline;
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

test("Admin assignment history exposes Worker issue details", () => {
  const markup = renderIssueReport();

  assert.match(markup, /Worker-reported issue/);
  assert.match(markup, /A replacement part is needed\./);
  assert.match(markup, /Reported/);
});

test("historical issue reports remain visible", () => {
  const markup = renderIssueReport({ is_current: false });

  assert.match(markup, /A replacement part is needed\./);
});

test("completion and issue action events display attachments in separate sections", () => {
  const markup = renderToStaticMarkup(
    createElement(WorkerActionEvents, {
      complaintId: "complaint-1",
      assignment: {
        id: "assignment-a",
        worker_name: "Worker A",
        action_events: [
          {
            id: "event-complete",
            action_type: "WORK_COMPLETED",
            comments: "Repaired the streetlight.",
            occurred_at: "2026-12-29T10:00:00Z",
            attachments: [
              {
                id: "attachment-complete",
                original_filename: "completion.jpg",
                file_size_bytes: 1024,
              },
            ],
          },
          {
            id: "event-issue",
            action_type: "ISSUE_REPORTED",
            comments: "Replacement part is required.",
            occurred_at: "2026-12-29T11:00:00Z",
            attachments: [
              {
                id: "attachment-issue",
                original_filename: "issue.pdf",
                file_size_bytes: 2048,
              },
            ],
          },
        ],
      },
      token: "admin-test-token",
      logout() {},
    })
  );

  assert.match(markup, /Completion attachments/);
  assert.match(markup, /completion\.jpg/);
  assert.match(markup, /Issue attachments/);
  assert.match(markup, /issue\.pdf/);
  assert.ok(
    markup.indexOf("completion.jpg") <
      markup.indexOf("Issue attachments")
  );
});

test("assignment history timeline combines milestones and action events chronologically", () => {
  const assignment = {
    id: "assignment-a",
    worker_name: "Worker A",
    accepted_at: "2026-12-29T09:00:00Z",
    started_at: "2026-12-29T11:00:00Z",
    completed_at: "2026-12-29T13:00:00Z",
    rework_reason: "  Please replace the damaged panel.  ",
    rework_requested_at: "2026-12-29T12:00:00Z",
    action_events: [
      {
        id: "event-issue",
        action_type: "ISSUE_REPORTED",
        comments: "Replacement part is required.",
        occurred_at: "2026-12-29T10:00:00Z",
        attachments: [],
      },
    ],
  };
  const timeline = buildAssignmentHistoryTimeline(assignment);

  assert.deepEqual(
    timeline.map((entry) =>
      entry.kind === "milestone" || entry.kind === "rework"
        ? entry.label
        : entry.event.action_type
    ),
    [
      "Accepted",
      "ISSUE_REPORTED",
      "Started",
      "Admin requested rework",
      "Completed",
    ]
  );
  const reworkEntries = timeline.filter((entry) => entry.kind === "rework");
  assert.equal(reworkEntries.length, 1);
  assert.equal(
    reworkEntries[0].description,
    "Please replace the damaged panel."
  );
  assert.equal(reworkEntries[0].timestamp, "2026-12-29T12:00:00Z");
});

test("timeline keeps Admin rework reason when its timestamp is missing", () => {
  const timeline = buildAssignmentHistoryTimeline({
    rework_reason: "  Check the final measurement.  ",
    rework_requested_at: null,
    action_events: [],
  });

  assert.equal(timeline.length, 1);
  assert.equal(timeline[0].kind, "rework");
  assert.equal(timeline[0].description, "Check the final measurement.");
  assert.equal(timeline[0].timestamp, null);
});

test("timeline omits Admin rework for blank or missing reasons", () => {
  for (const reworkReason of ["", "   ", null, undefined]) {
    const timeline = buildAssignmentHistoryTimeline({
      rework_reason: reworkReason,
      rework_requested_at: "2026-12-29T12:00:00Z",
      action_events: [],
    });

    assert.equal(timeline.some((entry) => entry.kind === "rework"), false);
  }
});

test("multiple Worker action events produce only one Admin rework entry", () => {
  const timeline = buildAssignmentHistoryTimeline({
    rework_reason: "Correct the final section.",
    rework_requested_at: "2026-12-29T11:30:00Z",
    action_events: [
      {
        id: "issue-a",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T10:00:00Z",
      },
      {
        id: "completed-a",
        action_type: "WORK_COMPLETED",
        occurred_at: "2026-12-29T11:00:00Z",
      },
      {
        id: "issue-b",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T12:00:00Z",
      },
    ],
  });

  assert.deepEqual(
    timeline.map((entry) =>
      entry.kind === "rework" ? entry.label : entry.event.action_type
    ),
    ["ISSUE_REPORTED", "WORK_COMPLETED", "Admin requested rework", "ISSUE_REPORTED"]
  );
  assert.equal(timeline.filter((entry) => entry.kind === "rework").length, 1);
});

test("Admin rework timeline entry renders distinctly with its reason and timestamp", () => {
  const markup = renderToStaticMarkup(
    createElement(WorkerAssignmentHistoryTimeline, {
      complaintId: "complaint-1",
      assignment: {
        id: "assignment-a",
        worker_name: "Worker A",
        rework_reason: "  Replace the damaged connector.  ",
        rework_requested_at: "2026-12-29T12:00:00Z",
        action_events: [],
      },
      token: "admin-test-token",
      logout() {},
    })
  );

  assert.equal((markup.match(/Admin requested rework/g) || []).length, 1);
  assert.match(markup, /Replace the damaged connector\./);
  assert.match(markup, /Requested/);
});

test("timeline suppresses duplicate milestones represented by action events", () => {
  const timeline = buildAssignmentHistoryTimeline({
    accepted_at: "2026-12-29T09:00:00Z",
    started_at: "2026-12-29T10:00:00Z",
    completed_at: "2026-12-29T13:00:00Z",
    action_events: [
      { id: "a", action_type: "ACCEPTED", occurred_at: "2026-12-29T09:00:00Z" },
      { id: "i", action_type: "IN_PROGRESS", occurred_at: "2026-12-29T10:00:00Z" },
      { id: "c", action_type: "WORK_COMPLETED", occurred_at: "2026-12-29T13:00:00Z" },
    ],
  });

  assert.equal(
    timeline.some((entry) => entry.kind === "milestone"),
    false
  );
});

test("timeline suppresses legacy issue fallback and keeps multiple issue reports", () => {
  const timeline = buildAssignmentHistoryTimeline({
    issue_description: "Assignment-level duplicate.",
    issue_reported_at: "2026-12-29T09:30:00Z",
    action_events: [
      {
        id: "issue-1",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T10:00:00Z",
      },
      {
        id: "issue-2",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T11:00:00Z",
      },
    ],
  });

  const issues = timeline.filter(
    (entry) =>
      entry.kind === "action" &&
      entry.event.action_type === "ISSUE_REPORTED"
  );
  assert.equal(issues.length, 2);
  assert.equal(
    timeline.some((entry) => entry.kind === "legacy_issue"),
    false
  );
});

test("timeline renders legacy issue fallback when no issue action event exists", () => {
  const timeline = buildAssignmentHistoryTimeline({
    issue_description: "Legacy access problem.",
    issue_reported_at: "2026-12-29T09:30:00Z",
    action_events: [],
  });

  assert.equal(timeline.length, 1);
  assert.equal(timeline[0].kind, "legacy_issue");
});

test("timeline preserves original order for equal timestamps", () => {
  const timeline = buildAssignmentHistoryTimeline({
    action_events: [
      {
        id: "first",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T10:00:00Z",
      },
      {
        id: "second",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-12-29T10:00:00Z",
      },
    ],
  });

  assert.deepEqual(
    timeline.map((entry) => entry.event.id),
    ["first", "second"]
  );
});

test("timeline places missing and invalid timestamps after valid timestamps", () => {
  const timeline = buildAssignmentHistoryTimeline({
    action_events: [
      {
        id: "missing",
        action_type: "ISSUE_REPORTED",
        occurred_at: null,
      },
      {
        id: "valid",
        action_type: "WORK_COMPLETED",
        occurred_at: "2026-12-29T10:00:00Z",
      },
      {
        id: "invalid",
        action_type: "ISSUE_REPORTED",
        occurred_at: "not-a-timestamp",
      },
    ],
  });

  assert.deepEqual(
    timeline.map((entry) => entry.event.id),
    ["valid", "missing", "invalid"]
  );
});

test("timeline issue and completion attachments stay in their event cards", () => {
  const markup = renderToStaticMarkup(
    createElement(WorkerAssignmentHistoryTimeline, {
      complaintId: "complaint-1",
      assignment: {
        id: "assignment-a",
        worker_name: "Worker A",
        action_events: [
          {
            id: "event-complete",
            action_type: "WORK_COMPLETED",
            comments: "Repaired the streetlight.",
            occurred_at: "2026-12-29T10:00:00Z",
            attachments: [
              {
                id: "attachment-complete",
                original_filename: "completion.jpg",
                file_size_bytes: 1024,
              },
            ],
          },
          {
            id: "event-issue",
            action_type: "ISSUE_REPORTED",
            comments: "Replacement part is required.",
            occurred_at: "2026-12-29T11:00:00Z",
            attachments: [
              {
                id: "attachment-issue",
                original_filename: "issue.pdf",
                file_size_bytes: 2048,
              },
            ],
          },
        ],
      },
      token: "admin-test-token",
      logout() {},
    })
  );

  assert.match(markup, /Repaired the streetlight\./);
  assert.match(markup, /Completion attachments/);
  assert.match(markup, /completion\.jpg/);
  assert.match(markup, /Replacement part is required\./);
  assert.match(markup, /Issue attachments/);
  assert.match(markup, /issue\.pdf/);
  assert.ok(markup.indexOf("completion.jpg") < markup.indexOf("Issue attachments"));
});

test("Worker issue fallback is hidden when an issue action event exists", () => {
  const markup = renderIssueReport({
    action_events: [
      {
        id: "issue-event",
        action_type: "ISSUE_REPORTED",
        occurred_at: "2026-01-05T03:04:05Z",
      },
    ],
  });

  assert.doesNotMatch(markup, /Worker-reported issue/);
});

test("action events without attachments show an explicit empty state", () => {
  const markup = renderToStaticMarkup(
    createElement(WorkerActionEvents, {
      complaintId: "complaint-1",
      assignment: {
        id: "assignment-a",
        worker_name: "Worker A",
        action_events: [
          {
            id: "event-complete",
            action_type: "WORK_COMPLETED",
            comments: "Work is complete.",
            occurred_at: "2026-12-29T10:00:00Z",
            attachments: [],
          },
        ],
      },
      token: "admin-test-token",
      logout() {},
    })
  );

  assert.match(markup, /No attachments uploaded/);
});

test("Request Rework appears for completed and issue-reported current assignments only", () => {
  for (const status of ["WORK_COMPLETED", "ISSUE_REPORTED"]) {
    const markup = renderToStaticMarkup(
      createElement(WorkerReworkAction, {
        assignment: { is_current: true, status, id: "assignment-a" },
        saving: false,
        onRequestRework() {},
      })
    );
    assert.match(markup, /Request Rework/);
  }

  for (const status of [
    "ASSIGNED",
    "ACCEPTED",
    "IN_PROGRESS",
    "NEEDS_REWORK",
  ]) {
    const markup = renderToStaticMarkup(
      createElement(WorkerReworkAction, {
        assignment: { is_current: true, status, id: "assignment-a" },
        saving: false,
        onRequestRework() {},
      })
    );
    assert.doesNotMatch(markup, /Request Rework/);
  }

  const historical = renderToStaticMarkup(
    createElement(WorkerReworkAction, {
      assignment: {
        is_current: false,
        status: "WORK_COMPLETED",
        id: "assignment-a",
      },
      saving: false,
      onRequestRework() {},
    })
  );
  assert.doesNotMatch(historical, /Request Rework/);
});

test("Request Rework dialog validates reason and defaults to the current Worker", async () => {
  const submissions = [];
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      createElement(RequestReworkDialog, {
        assignment: {
          id: "assignment-a",
          worker_id: "worker-a",
          worker_name: "Worker A",
          worker_phone_number: "+100000000",
          department_id: "department-a",
        },
        workers: [
          {
            id: "worker-a",
            name: "Worker A",
            phone_number: "+100000000",
            email: "worker-a@example.com",
            department_id: "department-a",
            is_active: true,
          },
          {
            id: "worker-b",
            name: "Worker B",
            phone_number: "+100000001",
            email: "worker-b@example.com",
            department_id: "department-a",
            is_active: true,
          },
          {
            id: "worker-c",
            name: "Inactive Worker",
            phone_number: "+100000002",
            department_id: "department-a",
            is_active: false,
          },
          {
            id: "worker-d",
            name: "Cross Department Worker",
            phone_number: "+100000003",
            department_id: "department-b",
            is_active: true,
          },
        ],
        saving: false,
        onCancel() {},
        onSubmit(reason, workerId) {
          submissions.push({ reason, workerId });
        },
      })
    );
  });

  try {
    await flushReact();
    const dialog = document.body.querySelector('[role="dialog"]');
    assert.ok(dialog);
    const textarea = dialog.querySelector('textarea[aria-label="Rework reason"]');
    assert.equal(textarea.maxLength, 500);
    const select = dialog.querySelector("select");
    assert.equal(select.value, "worker-a");
    assert.equal(
      Array.from(select.options).some((option) =>
        option.textContent.includes("Inactive Worker")
      ),
      false
    );
    assert.equal(
      Array.from(select.options).some((option) =>
        option.textContent.includes("Cross Department Worker")
      ),
      false
    );
    assert.equal(
      Array.from(select.options).find((option) => option.value === "worker-a")
        .disabled,
      false
    );
    assert.equal(
      Array.from(select.options).find((option) => option.value === "worker-b")
        .disabled,
      false
    );

    const textareaSetter = Object.getOwnPropertyDescriptor(
      dom.window.HTMLTextAreaElement.prototype,
      "value"
    ).set;
    await act(async () => {
      textareaSetter.call(textarea, "   ");
      textarea.dispatchEvent(
        new dom.window.Event("input", { bubbles: true })
      );
    });
    await act(async () => {
      dialog.querySelector('button[type="submit"]').click();
    });
    assert.match(dialog.textContent, /Enter a rework reason/);
    assert.equal(submissions.length, 0);

    await act(async () => {
      textareaSetter.call(textarea, "  Recheck the installation  ");
      textarea.dispatchEvent(
        new dom.window.Event("input", { bubbles: true })
      );
      select.value = "worker-b";
      select.dispatchEvent(
        new dom.window.Event("change", { bubbles: true })
      );
    });
    await act(async () => {
      dialog.querySelector('button[type="submit"]').click();
    });
    assert.deepEqual(submissions, [
      { reason: "Recheck the installation", workerId: "worker-b" },
    ]);
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});

test("rework dialog keeps email-less Workers visible but disabled", async () => {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  const submissions = [];
  await act(async () => {
    root.render(
      createElement(RequestReworkDialog, {
        assignment: {
          id: "assignment-a",
          worker_id: "worker-null-email",
          department_id: "department-a",
        },
        workers: [
          {
            id: "worker-null-email",
            name: "Null Email",
            phone_number: "+100000010",
            email: null,
            department_id: "department-a",
            is_active: true,
          },
          {
            id: "worker-undefined-email",
            name: "Undefined Email",
            phone_number: "+100000011",
            department_id: "department-a",
            is_active: true,
          },
          {
            id: "worker-blank-email",
            name: "Blank Email",
            phone_number: "+100000012",
            email: "   ",
            department_id: "department-a",
            is_active: true,
          },
          {
            id: "worker-valid-email",
            name: "Valid Email",
            phone_number: "+100000013",
            email: "valid@example.com",
            department_id: "department-a",
            is_active: true,
          },
        ],
        saving: false,
        onCancel() {},
        onSubmit(reason, workerId) {
          submissions.push({ reason, workerId });
        },
      })
    );
  });

  try {
    await flushReact();
    const dialog = document.body.querySelector('[role="dialog"]');
    const select = dialog.querySelector("select");
    for (const id of [
      "worker-null-email",
      "worker-undefined-email",
      "worker-blank-email",
    ]) {
      const option = Array.from(select.options).find((item) => item.value === id);
      assert.ok(option);
      assert.equal(option.disabled, true);
      assert.match(option.textContent, /Email required for rework notification/);
    }
    const validOption = Array.from(select.options).find(
      (item) => item.value === "worker-valid-email"
    );
    assert.ok(validOption);
    assert.equal(validOption.disabled, false);
    assert.equal(select.value, "");

    await act(async () => {
      select.value = "worker-valid-email";
      select.dispatchEvent(
        new dom.window.Event("change", { bubbles: true })
      );
    });
    assert.equal(select.value, "worker-valid-email");

    const textarea = dialog.querySelector('textarea[aria-label="Rework reason"]');
    const textareaSetter = Object.getOwnPropertyDescriptor(
      dom.window.HTMLTextAreaElement.prototype,
      "value"
    ).set;
    await act(async () => {
      textareaSetter.call(textarea, "Please correct the installation");
      textarea.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
    });
    await act(async () => {
      dialog.querySelector('button[type="submit"]').click();
    });
    assert.deepEqual(submissions, [
      {
        reason: "Please correct the installation",
        workerId: "worker-valid-email",
      },
    ]);
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
});

test("rework dialog explains when no department Worker has an email", async () => {
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  await act(async () => {
    root.render(
      createElement(RequestReworkDialog, {
        assignment: {
          id: "assignment-a",
          worker_id: "worker-a",
          department_id: "department-a",
        },
        workers: [
          {
            id: "worker-a",
            name: "Worker A",
            email: null,
            department_id: "department-a",
            is_active: true,
          },
        ],
        saving: false,
        onCancel() {},
        onSubmit() {},
      })
    );
  });

  try {
    await flushReact();
    const dialog = document.body.querySelector('[role="dialog"]');
    assert.match(
      dialog.textContent,
      /Rework requires an active Worker in this department with an email address/
    );
    assert.equal(dialog.querySelector('option[value="worker-a"]').disabled, true);
  } finally {
    await act(async () => root.unmount());
    container.remove();
  }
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

test("legacy unassociated attachments remain visible in a labeled section", async () => {
  await withFetch(async () => response([
    {
      ...attachment("legacy-a"),
      action_event_id: null,
    },
  ]), async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      assert.match(
        mounted.container.textContent,
        /Legacy\/unassociated attachments/
      );
      assert.match(mounted.container.textContent, /inspection report\.pdf/);
    } finally {
      await mounted.unmount();
    }
  });
});

test("assignment-level attachment list hides action-event attachments", async () => {
  await withFetch(async () => response([
    {
      ...attachment("event-a"),
      action_event_id: "event-completion",
    },
  ]), async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      assert.doesNotMatch(
        mounted.container.textContent,
        /Legacy\/unassociated attachments/
      );
      assert.doesNotMatch(
        mounted.container.textContent,
        /inspection report\.pdf/
      );
    } finally {
      await mounted.unmount();
    }
  });
});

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

test("assignment attachment list has no generic empty state for event-only evidence", async () => {
  await withFetch(async () => response([]), async () => {
    const mounted = await mountAttachments(attachmentProps());
    try {
      await flushReact();
      assert.equal(mounted.container.textContent, "");
    } finally {
      await mounted.unmount();
    }
  });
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
