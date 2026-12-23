import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let ComplaintStatusControls;
let ComplaintStatusHistorySection;
let ComplaintRoutingInformation;
let getAvailableComplaintStatuses;
let getSelectedComplaintStatus;
let getComplaintStatusLabel;
let isCurrentStatusUpdateRequest;

before(async () => {
  server = await createServer({
    configFile: "vite.config.js",
    server: { middlewareMode: true, hmr: false },
    appType: "custom",
  });
  const [complaintDetail, complaintStatus] = await Promise.all([
    server.ssrLoadModule("/src/pages/ComplaintDetailPage.jsx"),
    server.ssrLoadModule("/src/utils/complaintStatus.js"),
  ]);
  ComplaintStatusControls = complaintDetail.ComplaintStatusControls;
  ComplaintStatusHistorySection =
    complaintDetail.ComplaintStatusHistorySection;
  ComplaintRoutingInformation =
    complaintDetail.ComplaintRoutingInformation;
  getAvailableComplaintStatuses =
    complaintStatus.getAvailableComplaintStatuses;
  getSelectedComplaintStatus =
    complaintStatus.getSelectedComplaintStatus;
  getComplaintStatusLabel = complaintStatus.getComplaintStatusLabel;
  isCurrentStatusUpdateRequest =
    complaintStatus.isCurrentStatusUpdateRequest;
});

after(async () => {
  if (server) {
    await server.close();
  }
});

const statusCases = [
  ["SUBMITTED", ["SUBMITTED", "UNDER_REVIEW"], "Submitted"],
  [
    "UNDER_REVIEW",
    ["UNDER_REVIEW", "RESOLVED", "REJECTED"],
    "Under Review",
  ],
  ["RESOLVED", ["RESOLVED"], "Resolved"],
  ["REJECTED", ["REJECTED"], "Rejected"],
];

function renderStatusControls(status, selectedStatus = status, saving = false) {
  return renderToStaticMarkup(
    createElement(ComplaintStatusControls, {
      status,
      selectedStatus,
      saving,
      onStatusChange() {},
      onRequestUpdate() {},
    })
  );
}

function renderStatusHistory(items, loading = false, error = "") {
  return renderToStaticMarkup(
    createElement(ComplaintStatusHistorySection, {
      items,
      loading,
      error,
    })
  );
}

test("available status choices include only the current and legal next statuses", () => {
  for (const [status, expectedOptions] of statusCases) {
    assert.deepEqual(
      getAvailableComplaintStatuses(status),
      expectedOptions,
      `available options for ${status}`
    );
  }
  assert.deepEqual(getAvailableComplaintStatuses("UNKNOWN"), []);
});

test("status history renders ordered transitions, admin names, dates, and remarks", () => {
  const markup = renderStatusHistory([
    {
      id: "history-one",
      old_status: "SUBMITTED",
      new_status: "UNDER_REVIEW",
      changed_by_admin_name: "First Admin",
      created_at: "2026-12-10T10:00:00Z",
      remarks: "Initial review",
    },
    {
      id: "history-two",
      old_status: "UNDER_REVIEW",
      new_status: "RESOLVED",
      changed_by_admin_name: "Super Admin",
      created_at: "2026-12-10T11:00:00Z",
      remarks: null,
    },
  ]);

  assert.match(markup, /Complaint Status History/);
  assert.match(markup, /SUBMITTED/);
  assert.match(markup, /UNDER REVIEW/);
  assert.match(markup, /RESOLVED/);
  assert.ok(markup.indexOf("First Admin") < markup.indexOf("Super Admin"));
  assert.match(markup, /dateTime="2026-12-10T10:00:00Z"/);
  assert.match(markup, /Remarks: Initial review/);
  assert.doesNotMatch(markup, /Remarks: null/);
});

test("status history renders loading, error, and empty states", () => {
  assert.match(
    renderStatusHistory([], true),
    /role="status"[^>]*>Loading status history/
  );
  assert.match(
    renderStatusHistory([], false, "History unavailable"),
    /role="alert"[^>]*>History unavailable/
  );
  assert.match(
    renderStatusHistory([]),
    /No status changes recorded yet/
  );
});

test("complaint detail renders each routing state", async (t) => {
  const cases = [
    {
      name: "unclassified",
      complaint: {},
      expected: ["Unclassified", "Not classified", "Unassigned"],
    },
    {
      name: "classified and unassigned",
      complaint: {
        department_name: "Public Works",
        category_name: "Road damage",
      },
      expected: ["Public Works", "Road damage", "Unassigned"],
    },
    {
      name: "department present but category missing",
      complaint: {
        department_id: "department-1",
        department_name: "Public Works",
      },
      expected: ["Public Works", "Not classified", "Unassigned"],
    },
    {
      name: "assigned",
      complaint: {
        department_name: "Public Works",
        category_name: "Road damage",
        assigned_admin_name: "Taylor Admin",
      },
      expected: ["Public Works", "Road damage", "Taylor Admin"],
    },
  ];

  for (const { name, complaint, expected } of cases) {
    await t.test(name, () => {
      const markup = renderToStaticMarkup(
        createElement(ComplaintRoutingInformation, { complaint })
      );

      assert.match(markup, /Complaint routing/);
      for (const value of expected) assert.ok(markup.includes(value));
    });
  }
});

test("editable status controls label the current status and disable update until changed", () => {
  for (const [status, expectedOptions, label] of statusCases.slice(0, 2)) {
    const markup = renderStatusControls(status);
    const options = [...markup.matchAll(/<option value="([^"]+)"/g)].map(
      (match) => match[1]
    );

    assert.deepEqual(options, expectedOptions);
    assert.match(markup, new RegExp(`>${label}</option>`));
    assert.match(markup, /<button[^>]*disabled=""/);
    assert.match(markup, /aria-label="Complaint status"/);
  }
});

test("legal next statuses enable the update button", () => {
  for (const [status, nextStatus] of [
    ["SUBMITTED", "UNDER_REVIEW"],
    ["UNDER_REVIEW", "RESOLVED"],
    ["UNDER_REVIEW", "REJECTED"],
  ]) {
    const markup = renderStatusControls(status, nextStatus);

    assert.match(markup, /<button[^>]*>Update Status<\/button>/);
    assert.match(markup, new RegExp(`<option value="${nextStatus}" selected`));
  }
});

test("saving disables status updates", () => {
  const markup = renderStatusControls("SUBMITTED", "UNDER_REVIEW", true);

  assert.match(markup, /<button[^>]*disabled=""/);
});

test("terminal statuses are read-only and do not render mutation controls", () => {
  for (const [status, , label] of statusCases.slice(2)) {
    const markup = renderStatusControls(status);

    assert.match(markup, new RegExp(`>${label}</p>`));
    assert.doesNotMatch(markup, /<select/);
    assert.doesNotMatch(markup, /Update Status/);
  }
});

test("unsupported statuses are displayed read-only without mutation controls", () => {
  const markup = renderStatusControls("UNEXPECTED_STATUS");

  assert.match(markup, />UNEXPECTED_STATUS<\/p>/);
  assert.doesNotMatch(markup, /<select|Update Status/);
});

test("selection from another complaint is discarded when switching complaints", () => {
  const selection = {
    complaintId: "complaint-one",
    status: "UNDER_REVIEW",
  };

  assert.equal(
    getSelectedComplaintStatus(
      selection,
      "complaint-one",
      "SUBMITTED"
    ),
    "UNDER_REVIEW"
  );
  assert.equal(
    getSelectedComplaintStatus(
      selection,
      "complaint-two",
      "SUBMITTED"
    ),
    "SUBMITTED"
  );
});

test("status labels safely fall back for unknown and inherited object keys", () => {
  for (const status of ["UNKNOWN", "constructor", "toString", "__proto__"]) {
    assert.equal(getComplaintStatusLabel(status), status);
  }
  assert.equal(getComplaintStatusLabel("UNDER_REVIEW"), "Under Review");
});

test("a stale asynchronous status response cannot update the newly active complaint", async () => {
  let resolveUpdate;
  const updateRequest = new Promise((resolve) => {
    resolveUpdate = resolve;
  });
  const complaintAView = {};
  const complaintBView = {};
  const request = { view: complaintAView };
  const state = {
    complaint: "complaint-A",
    status: "SUBMITTED",
    selectedStatus: "UNDER_REVIEW",
    confirmOpen: true,
    toast: "",
    saving: true,
  };
  let activeView = complaintAView;
  let activeRequest = request;

  const completion = updateRequest.then((updated) => {
    if (!isCurrentStatusUpdateRequest(request, activeRequest, activeView)) {
      return;
    }
    state.status = updated.status;
    state.selectedStatus = updated.status;
    state.confirmOpen = false;
    state.toast = `Status updated to ${getComplaintStatusLabel(updated.status)}`;
    state.saving = false;
  });

  state.complaint = "complaint-B";
  state.status = "SUBMITTED";
  state.selectedStatus = "SUBMITTED";
  state.confirmOpen = false;
  state.saving = false;
  activeView = complaintBView;
  resolveUpdate({ status: "UNDER_REVIEW" });
  await completion;

  assert.deepEqual(state, {
    complaint: "complaint-B",
    status: "SUBMITTED",
    selectedStatus: "SUBMITTED",
    confirmOpen: false,
    toast: "",
    saving: false,
  });
});
