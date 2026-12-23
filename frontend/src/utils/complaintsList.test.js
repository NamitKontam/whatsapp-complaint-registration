import assert from "node:assert/strict";
import test from "node:test";
import {
  buildComplaintsQuery,
  COMPLAINTS_PAGE_SIZE,
  complaintFilterReducer,
  getComplaintTotalPages,
  INITIAL_COMPLAINT_FILTERS,
} from "./complaintsList.js";

test("committed search, status, and sorting changes reset pagination", () => {
  let state = { ...INITIAL_COMPLAINT_FILTERS, page: 4 };

  state = complaintFilterReducer(state, {
    type: "set-search",
    value: "CMP-1",
  });
  assert.equal(state.page, 4);

  state = complaintFilterReducer(state, {
    type: "commit-search",
    value: state.search,
  });
  assert.equal(state.debouncedSearch, "CMP-1");
  assert.equal(state.page, 1);

  state = { ...state, page: 3 };
  state = complaintFilterReducer(state, {
    type: "set-status",
    value: "RESOLVED",
  });
  assert.equal(state.page, 1);

  state = { ...state, page: 2 };
  state = complaintFilterReducer(state, {
    type: "set-sort-by",
    value: "complaint_number",
  });
  assert.equal(state.page, 1);

  state = { ...state, page: 2 };
  state = complaintFilterReducer(state, {
    type: "set-sort-order",
    value: "asc",
  });
  assert.equal(state.page, 1);
});

test("complaints query maps committed filters to server-side parameters", () => {
  assert.deepEqual(
    buildComplaintsQuery({
      ...INITIAL_COMPLAINT_FILTERS,
      page: 3,
      debouncedSearch: "streetlight",
      status: "UNDER_REVIEW",
      sortBy: "complaint_number",
      sortOrder: "asc",
    }),
    {
      q: "streetlight",
      status: "UNDER_REVIEW",
      page: 3,
      pageSize: COMPLAINTS_PAGE_SIZE,
      sortBy: "complaint_number",
      sortOrder: "asc",
    }
  );
});

test("set-page advances and goes back one page", () => {
  const pageTwo = complaintFilterReducer(INITIAL_COMPLAINT_FILTERS, {
    type: "set-page",
    value: 2,
    totalPages: 4,
  });
  assert.equal(pageTwo.page, 2);

  const pageOne = complaintFilterReducer(pageTwo, {
    type: "set-page",
    value: 1,
    totalPages: 4,
  });
  assert.equal(pageOne.page, 1);
});

test("set-page preserves the current page for invalid values", () => {
  const state = { ...INITIAL_COMPLAINT_FILTERS, page: 3 };

  for (const value of [undefined, Number.NaN, Number.POSITIVE_INFINITY, 0, -1, 1.5]) {
    const result = complaintFilterReducer(state, {
      type: "set-page",
      value,
      totalPages: 4,
    });
    assert.equal(result, state);
    assert.equal(result.page, 3);
  }
});

test("set-page clamps valid pages to the available page count", () => {
  const result = complaintFilterReducer(INITIAL_COMPLAINT_FILTERS, {
    type: "set-page",
    value: 5,
    totalPages: 4,
  });
  assert.equal(result.page, 4);
});

test("empty or invalid totals retain a single valid page", () => {
  assert.equal(getComplaintTotalPages(0), 1);
  assert.equal(getComplaintTotalPages(Number.NaN), 1);

  const result = complaintFilterReducer(
    { ...INITIAL_COMPLAINT_FILTERS, page: 3 },
    {
      type: "set-page",
      value: 3,
      totalPages: getComplaintTotalPages(0),
    }
  );
  assert.equal(result.page, 1);
});
