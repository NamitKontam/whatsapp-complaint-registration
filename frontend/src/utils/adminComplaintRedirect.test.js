import assert from "node:assert/strict";
import test from "node:test";

import {
  getAdminLoginRedirect,
  getValidAdminComplaintPath,
} from "./adminComplaintRedirect.js";

test("complaint redirect accepts only a valid complaint detail path", () => {
  assert.equal(
    getValidAdminComplaintPath(
      "/complaints/550e8400-e29b-41d4-a716-446655440000"
    ),
    "/complaints/550e8400-e29b-41d4-a716-446655440000"
  );
});

test("complaint redirect rejects external and protocol-relative targets", () => {
  assert.equal(
    getValidAdminComplaintPath("https://evil.example/complaints/id"),
    null
  );
  assert.equal(
    getValidAdminComplaintPath("//evil.example/complaints/id"),
    null
  );
});

test("complaint redirect rejects malformed UUID and unexpected routes", () => {
  assert.equal(getValidAdminComplaintPath("/complaints/not-a-uuid"), null);
  assert.equal(
    getValidAdminComplaintPath("/complaints/550e8400-e29b-41d4-a716"),
    null
  );
  assert.equal(getValidAdminComplaintPath("/admin/complaints/complaint-1"), null);
  assert.equal(
    getValidAdminComplaintPath(
      "/complaints/550e8400-e29b-41d4-a716-446655440000?view=1"
    ),
    null
  );
  assert.equal(
    getValidAdminComplaintPath(
      "/complaints/550e8400-e29b-41d4-a716-446655440000#details"
    ),
    null
  );
});

test("login redirect uses a valid complaint path and keeps default behavior otherwise", () => {
  const complaintPath =
    "/complaints/550e8400-e29b-41d4-a716-446655440000";

  assert.equal(
    getAdminLoginRedirect(complaintPath, ""),
    complaintPath
  );
  assert.equal(
    getAdminLoginRedirect(
      "/",
      "?next=/complaints/550e8400-e29b-41d4-a716-446655440000"
    ),
    complaintPath
  );
  assert.equal(getAdminLoginRedirect("/", ""), null);
  assert.equal(
    getAdminLoginRedirect("/", "?next=https://evil.example"),
    null
  );
  assert.equal(
    getAdminLoginRedirect("/", "?next=//evil.example/complaints/id"),
    null
  );
});

test("login redirect rejects encoded external URLs and encoded path separators", () => {
  assert.equal(
    getAdminLoginRedirect("/", "?next=https%3A%2F%2Fevil.example"),
    null
  );
  assert.equal(
    getAdminLoginRedirect("/", "?next=%2F%2Fevil.example%2Fcomplaints%2Fid"),
    null
  );
  assert.equal(
    getAdminLoginRedirect(
      "/",
      "?next=%2Fcomplaints%5C550e8400-e29b-41d4-a716-446655440000"
    ),
    null
  );
  assert.equal(
    getAdminLoginRedirect(
      "/",
      "?next=%252Fcomplaints%252F550e8400-e29b-41d4-a716-446655440000"
    ),
    null
  );
});
