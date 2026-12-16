export const COMPLAINTS_PAGE_SIZE = 10;

export function getComplaintTotalPages(total) {
  const validTotal =
    Number.isFinite(total) && Number.isInteger(total) && total >= 0 ? total : 0;
  return Math.max(1, Math.ceil(validTotal / COMPLAINTS_PAGE_SIZE));
}

export const INITIAL_COMPLAINT_FILTERS = {
  search: "",
  debouncedSearch: "",
  status: "",
  sortBy: "created_at",
  sortOrder: "desc",
  page: 1,
};

export function complaintFilterReducer(state, action) {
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
    case "set-status":
      return { ...state, status: action.value, page: 1 };
    case "set-sort-by":
      return { ...state, sortBy: action.value, page: 1 };
    case "set-sort-order":
      return { ...state, sortOrder: action.value, page: 1 };
    case "set-page": {
      if (
        !Number.isFinite(action.value) ||
        !Number.isInteger(action.value) ||
        action.value < 1
      ) {
        return state;
      }

      const maxPage =
        Number.isFinite(action.totalPages) &&
        Number.isInteger(action.totalPages) &&
        action.totalPages >= 1
          ? action.totalPages
          : Number.MAX_SAFE_INTEGER;

      return { ...state, page: Math.min(action.value, maxPage) };
    }
    default:
      throw new Error(`Unknown complaint filter action: ${action.type}`);
  }
}

export function buildComplaintsQuery(filters) {
  return {
    q: filters.debouncedSearch || "",
    status: filters.status,
    page: filters.page,
    pageSize: COMPLAINTS_PAGE_SIZE,
    sortBy: filters.sortBy,
    sortOrder: filters.sortOrder,
  };
}
