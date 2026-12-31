import assert from "node:assert/strict";
import test from "node:test";

import {
  buildWorkerCreatePayload,
  buildWorkerUpdatePayload,
  getWorkerAssignmentAvailability,
  getWorkerAssignmentStatusLabel,
  getWorkerManagementErrorMessage,
} from "./workerManagement.js";

test("Worker creation keeps consent opt-in unless explicitly checked", () => {
  const payload = buildWorkerCreatePayload({
    name: "  Alex Worker ",
    phone_number: " +12025550123 ",
    department_id: "department-1",
  });

  assert.deepEqual(payload, {
    name: "Alex Worker",
    phone_number: "+12025550123",
    email: null,
    department_id: "department-1",
    whatsapp_notification_consent: false,
  });
  assert.equal(
    buildWorkerCreatePayload({
      name: "Alex",
      phone_number: "+12025550123",
      department_id: "department-1",
      whatsapp_notification_consent: true,
    }).whatsapp_notification_consent,
    true
  );
  assert.equal(
    buildWorkerCreatePayload({
      name: "Alex",
      phone_number: "+12025550123",
      email: "  Alex@Example.COM ",
      department_id: "department-1",
    }).email,
    "alex@example.com"
  );
});

test("Worker edits send only supported changed fields", () => {
  const worker = {
    name: "Alex",
    phone_number: "+12025550123",
    email: "alex@example.com",
    department_id: "department-1",
    whatsapp_notification_consent: true,
  };
  const values = {
    name: "Alex",
    phone_number: "+12025550124",
    email: "  New.Address@Example.COM ",
    department_id: "department-2",
    whatsapp_notification_consent: false,
  };

  assert.deepEqual(
    buildWorkerUpdatePayload(values, worker, false),
    {
      phone_number: "+12025550124",
      email: "new.address@example.com",
    }
  );
  assert.deepEqual(
    buildWorkerUpdatePayload(values, worker, true),
    {
      phone_number: "+12025550124",
      email: "new.address@example.com",
      department_id: "department-2",
    }
  );
  assert.deepEqual(
    buildWorkerUpdatePayload(
      {
        name: "Alex",
        phone_number: "+12025550123",
        email: "   ",
        department_id: "department-1",
      },
      worker,
      false
    ),
    { email: null }
  );
});

test("Worker management errors preserve safe backend conflict and validation details", () => {
  assert.equal(
    getWorkerManagementErrorMessage({
      status: 401,
      message: "UNAUTHORIZED",
    }),
    "Your session has expired. Sign in again to continue."
  );
  assert.equal(
    getWorkerManagementErrorMessage({
      status: 409,
      detail: "Worker has current assignments; reassign them before deactivation",
    }),
    "Worker has current assignments; reassign them before deactivation"
  );
  assert.equal(
    getWorkerManagementErrorMessage({
      status: 422,
      detail: [{ msg: "Phone number is invalid" }],
    }),
    "Phone number is invalid"
  );
  assert.match(
    getWorkerManagementErrorMessage({ status: 503 }),
    /temporarily unavailable/
  );
  assert.match(
    getWorkerManagementErrorMessage({
      status: 503,
      detail: "Worker invitation delivery is not configured",
    }),
    /approved WhatsApp invitation template/
  );
});

test("Worker rework reports a clear error when the portal URL is not configured", () => {
  assert.equal(
    getWorkerManagementErrorMessage({
      status: 503,
      detail: "Worker Portal URL is not configured",
    }),
    "Worker Portal URL is not configured. Contact your administrator before requesting rework."
  );
  assert.equal(
    getWorkerManagementErrorMessage({ status: 503, detail: "Other failure" }),
    "The Worker service is temporarily unavailable. Please try again."
  );
});

test("assignment choices require classified, active-work complaints", () => {
  assert.equal(
    getWorkerAssignmentAvailability({
      department_id: "department-1",
      category_id: "category-1",
      status: "SUBMITTED",
    }).canAssign,
    true
  );
  assert.equal(
    getWorkerAssignmentAvailability({
      department_id: "department-1",
      category_id: null,
      status: "SUBMITTED",
    }).canAssign,
    false
  );
  assert.equal(
    getWorkerAssignmentAvailability({
      department_id: "department-1",
      category_id: "category-1",
      status: "RESOLVED",
    }).canAssign,
    false
  );
  assert.equal(
    getWorkerAssignmentStatusLabel("WORK_COMPLETED"),
    "Work Completed"
  );
});
