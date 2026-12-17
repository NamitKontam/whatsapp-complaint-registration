import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server;
let ComplaintStatusControls;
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
