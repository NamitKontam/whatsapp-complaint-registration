export const ADMIN_LIST_PAGE_SIZE = 20;

export const INITIAL_ADMIN_LIST_FILTERS = {
  search: "",
  debouncedSearch: "",
  role: "",
  status: "",
  sortBy: "created_at",
  sortOrder: "desc",
  page: 1,
};

export function adminListFilterReducer(state, action) {
  switch (action.type) {
    case "set-search":
      return { ...state, search: action.value };
    case "commit-search": {
      const debouncedSearch = action.value.trim();
      if (state.debouncedSearch === debouncedSearch && state.page === 1) {
        return state;
      }
      return { ...state, debouncedSearch, page: 1 };
    }
    case "set-role":
      return { ...state, role: action.value, page: 1 };
    case "set-status":
      return { ...state, status: action.value, page: 1 };
    case "set-sort-by":
      return { ...state, sortBy: action.value, page: 1 };
    case "set-sort-order":
      return { ...state, sortOrder: action.value, page: 1 };
    case "set-page":
      return { ...state, page: Math.max(1, action.value) };
    default:
      throw new Error(`Unknown admin list action: ${action.type}`);
  }
}

export function buildAdminListQuery(filters) {
  return {
    page: filters.page,
    pageSize: ADMIN_LIST_PAGE_SIZE,
    search: filters.debouncedSearch || undefined,
    role: filters.role || undefined,
    isActive:
      filters.status === "active"
        ? true
        : filters.status === "inactive"
          ? false
          : undefined,
    sortBy: filters.sortBy,
    sortOrder: filters.sortOrder,
  };
}

export function getAdminListContentState({
  hasLoaded,
  loading,
  error,
  items,
}) {
  if (!hasLoaded && loading) return "loading";
  if (!hasLoaded && error) return "error";
  if (items.length === 0) return "empty";
  return "table";
}

export function createLatestRequestGuard() {
  let latestRequestId = 0;

  return {
    begin() {
      const requestId = ++latestRequestId;
      let active = true;

      return {
        isCurrent: () => active && requestId === latestRequestId,
        cancel: () => {
          active = false;
        },
      };
    },
  };
}
