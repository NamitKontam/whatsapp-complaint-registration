import assert from "node:assert/strict";
import test from "node:test";
import {
  ADMIN_LIST_PAGE_SIZE,
  INITIAL_ADMIN_LIST_FILTERS,
  adminListFilterReducer,
  buildAdminListQuery,
  createLatestRequestGuard,
  getAdminListContentState,
} from "./adminManagementList.js";

test("admin filters reset pagination when committed or changed", () => {
  let state = { ...INITIAL_ADMIN_LIST_FILTERS, page: 4 };

  state = adminListFilterReducer(state, {
    type: "set-search",
    value: "  Mei ",
  });
  assert.equal(state.page, 4);

  state = adminListFilterReducer(state, {
    type: "commit-search",
    value: state.search,
  });
  assert.equal(state.page, 1);
  assert.equal(state.debouncedSearch, "Mei");

  state = { ...state, page: 3 };
  state = adminListFilterReducer(state, {
    type: "set-role",
    value: "SUPER_ADMIN",
  });
  assert.equal(state.page, 1);

  state = { ...state, page: 2 };
  state = adminListFilterReducer(state, {
    type: "set-status",
    value: "inactive",
  });
  assert.equal(state.page, 1);

  state = { ...state, page: 2 };
  state = adminListFilterReducer(state, {
    type: "set-sort-by",
    value: "name",
  });
  assert.equal(state.page, 1);

  state = { ...state, page: 2 };
  state = adminListFilterReducer(state, {
    type: "set-sort-order",
    value: "asc",
  });
  assert.equal(state.page, 1);
});

test("admin list query maps search, filters, sorting, and server pagination", () => {
  const query = buildAdminListQuery({
    ...INITIAL_ADMIN_LIST_FILTERS,
    page: 3,
    debouncedSearch: "Mei",
    role: "SUPER_ADMIN",
    status: "inactive",
    sortBy: "email",
    sortOrder: "asc",
  });

  assert.deepEqual(query, {
    page: 3,
    pageSize: ADMIN_LIST_PAGE_SIZE,
    search: "Mei",
    role: "SUPER_ADMIN",
    isActive: false,
    sortBy: "email",
    sortOrder: "asc",
  });

  assert.equal(
    buildAdminListQuery({
      ...INITIAL_ADMIN_LIST_FILTERS,
      status: "active",
    }).isActive,
    true
  );
});

test("admin list content state distinguishes initial loading, error, empty, and rows", () => {
  assert.equal(
    getAdminListContentState({
      hasLoaded: false,
      loading: true,
      error: null,
      items: [],
    }),
    "loading"
  );
  assert.equal(
    getAdminListContentState({
      hasLoaded: false,
      loading: false,
      error: "Request failed",
      items: [],
    }),
    "error"
  );
  assert.equal(
    getAdminListContentState({
      hasLoaded: true,
      loading: false,
      error: null,
      items: [],
    }),
    "empty"
  );
  assert.equal(
    getAdminListContentState({
      hasLoaded: true,
      loading: true,
      error: null,
      items: [{ id: "admin-1" }],
    }),
    "table"
  );
});

test("latest request guard invalidates older and cancelled requests", () => {
  const requests = createLatestRequestGuard();
  const first = requests.begin();
  const second = requests.begin();

  assert.equal(first.isCurrent(), false);
  assert.equal(second.isCurrent(), true);

  second.cancel();
  assert.equal(second.isCurrent(), false);
});
