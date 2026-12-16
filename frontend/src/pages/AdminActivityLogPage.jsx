import { useEffect, useReducer, useRef, useState } from "react";
import { AlertCircle, Inbox, RotateCw } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { fetchAdminActivity } from "../services/adminApi";
import { createLatestRequestGuard } from "../utils/adminManagementList";

export const ADMIN_ACTIVITY_PAGE_SIZE = 20;

export const INITIAL_ADMIN_ACTIVITY_FILTERS = {
  action: "",
  actorAdminId: "",
  targetAdminId: "",
  startDate: "",
  endDate: "",
  sortOrder: "desc",
};

export const INITIAL_ADMIN_ACTIVITY_QUERY_STATE = {
  draftFilters: { ...INITIAL_ADMIN_ACTIVITY_FILTERS },
  committedFilters: { ...INITIAL_ADMIN_ACTIVITY_FILTERS },
  page: 1,
  filterValidationError: "",
};

const ACTIVITY_ACTIONS = [
  "ADMIN_CREATED",
  "PROFILE_UPDATED",
  "ROLE_CHANGED",
  "ACTIVATED",
  "DEACTIVATED",
];
const UUID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const LOCAL_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

const ACTION_LABELS = {
  ADMIN_CREATED: "Admin created",
  PROFILE_UPDATED: "Profile updated",
  ROLE_CHANGED: "Role changed",
  ACTIVATED: "Admin activated",
  DEACTIVATED: "Admin deactivated",
};

const DETAIL_FIELDS = [
  { key: "name", label: "Name" },
  { key: "email", label: "Email" },
  { key: "role", label: "Role" },
  { key: "is_active", label: "Account status" },
];

export function getAdminActivityActionLabel(action) {
  return ACTION_LABELS[action] || "Unknown activity";
}

export function getAdminActivitySourceLabel(source) {
  if (source === "API") return "API";
  if (source === "BOOTSTRAP") return "Bootstrap";
  return "Unknown source";
}

export function getAdminActivityActor(item) {
  if (item.actor_admin_id == null && item.source === "BOOTSTRAP") {
    return { name: "Bootstrap", id: null };
  }
  return {
    name:
      typeof item.actor_admin_name === "string" &&
      item.actor_admin_name.trim()
        ? item.actor_admin_name.trim()
        : "Unknown admin",
    id: item.actor_admin_id,
  };
}

export function getAdminActivityTarget(item) {
  return {
    name:
      typeof item.target_admin_name === "string" &&
      item.target_admin_name.trim()
        ? item.target_admin_name.trim()
        : "Unknown admin",
    id: item.target_admin_id,
  };
}

function formatDetailValue(field, value) {
  if (field === "role") {
    if (value === "SUPER_ADMIN") return "Superadmin";
    if (value === "ADMIN") return "Admin";
    return "Unknown role";
  }
  if (field === "is_active") {
    if (value === true) return "Active";
    if (value === false) return "Inactive";
    return "Unknown";
  }
  return typeof value === "string" ? value : "—";
}

export function getAdminActivityChanges(item) {
  const beforeValues = item.before_values || {};
  const afterValues = item.after_values || {};

  return DETAIL_FIELDS.flatMap((field) => {
    const before = beforeValues[field.key];
    const after = afterValues[field.key];
    if (before == null && after == null) return [];

    return [{
      key: field.key,
      label: field.label,
      before: before == null ? "—" : formatDetailValue(field.key, before),
      after: after == null ? "—" : formatDetailValue(field.key, after),
    }];
  });
}

export function formatAdminActivityTimestamp(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

export function localDateBoundToIso(value, boundary) {
  if (!value || !LOCAL_DATE_PATTERN.test(value)) return null;

  const [year, month, day] = value.split("-").map(Number);
  const date = new Date(0);
  date.setFullYear(year, month - 1, day);
  date.setHours(
    boundary === "end" ? 23 : 0,
    boundary === "end" ? 59 : 0,
    boundary === "end" ? 59 : 0,
    boundary === "end" ? 999 : 0
  );
  if (
    date.getFullYear() !== year ||
    date.getMonth() !== month - 1 ||
    date.getDate() !== day
  ) {
    return null;
  }
  const isoValue = date.toISOString();
  return boundary === "end"
    ? isoValue.replace(/\.999Z$/, ".999999Z")
    : isoValue;
}

export function validateAdminActivityFilters(filters) {
  if (filters.action && !ACTIVITY_ACTIONS.includes(filters.action)) {
    return "Choose a supported activity action.";
  }

  for (const [label, value] of [
    ["Actor", filters.actorAdminId],
    ["Target", filters.targetAdminId],
  ]) {
    const trimmedValue = value.trim();
    if (trimmedValue && !UUID_PATTERN.test(trimmedValue)) {
      return `${label} Admin ID must be a valid UUID.`;
    }
  }

  if (filters.startDate && !localDateBoundToIso(filters.startDate, "start")) {
    return "Enter a valid start date.";
  }
  if (filters.endDate && !localDateBoundToIso(filters.endDate, "end")) {
    return "Enter a valid end date.";
  }
  if (
    filters.startDate &&
    filters.endDate &&
    filters.startDate > filters.endDate
  ) {
    return "Start date must be on or before end date.";
  }
  if (filters.sortOrder !== "asc" && filters.sortOrder !== "desc") {
    return "Choose a supported sort order.";
  }
  return "";
}

function areActivityFiltersEqual(left, right) {
  return Object.keys(INITIAL_ADMIN_ACTIVITY_FILTERS).every(
    (key) => left[key] === right[key]
  );
}

export function adminActivityQueryReducer(state, action) {
  switch (action.type) {
    case "update-filter":
      return {
        ...state,
        draftFilters: {
          ...state.draftFilters,
          [action.key]: action.value,
        },
        filterValidationError: "",
      };
    case "apply-filters": {
      const filterValidationError = validateAdminActivityFilters(
        state.draftFilters
      );
      if (filterValidationError) {
        return { ...state, filterValidationError };
      }

      const nextFilters = {
        ...state.draftFilters,
        actorAdminId: state.draftFilters.actorAdminId.trim(),
        targetAdminId: state.draftFilters.targetAdminId.trim(),
      };
      return {
        ...state,
        committedFilters: areActivityFiltersEqual(
          state.committedFilters,
          nextFilters
        )
          ? state.committedFilters
          : nextFilters,
        page: 1,
        filterValidationError: "",
      };
    }
    case "clear-filters":
      return {
        ...state,
        draftFilters: { ...INITIAL_ADMIN_ACTIVITY_FILTERS },
        committedFilters: areActivityFiltersEqual(
          state.committedFilters,
          INITIAL_ADMIN_ACTIVITY_FILTERS
        )
          ? state.committedFilters
          : { ...INITIAL_ADMIN_ACTIVITY_FILTERS },
        page: 1,
        filterValidationError: "",
      };
    case "set-page":
      return { ...state, page: Math.max(1, action.page) };
    case "set-validation-error":
      return { ...state, filterValidationError: action.message };
    default:
      throw new Error(`Unknown activity query action: ${action.type}`);
  }
}

export function buildAdminActivityQuery(filters, page = 1) {
  const query = {
    page,
    pageSize: ADMIN_ACTIVITY_PAGE_SIZE,
    sortOrder: filters.sortOrder,
  };
  if (filters.action) query.action = filters.action;
  const actorAdminId = filters.actorAdminId.trim();
  if (actorAdminId) query.actorAdminId = actorAdminId;
  const targetAdminId = filters.targetAdminId.trim();
  if (targetAdminId) query.targetAdminId = targetAdminId;
  if (filters.startDate) {
    query.startDate = localDateBoundToIso(filters.startDate, "start");
  }
  if (filters.endDate) {
    query.endDate = localDateBoundToIso(filters.endDate, "end");
  }
  return query;
}

export function getAdminActivityTotalPages(total, pageSize) {
  return Math.max(1, Math.ceil(total / pageSize));
}

export function getAdminActivityPagination(activity) {
  const pageSize = activity.page_size || ADMIN_ACTIVITY_PAGE_SIZE;
  const currentPage = activity.page || 1;
  const totalPages = getAdminActivityTotalPages(activity.total, pageSize);
  return {
    currentPage,
    totalPages,
    canGoPrevious: currentPage > 1,
    canGoNext: currentPage < totalPages,
  };
}

export async function loadAdminActivity({
  token,
  filters = INITIAL_ADMIN_ACTIVITY_FILTERS,
  page = 1,
  isCurrent = () => true,
  fetchActivity = fetchAdminActivity,
}) {
  const validationError = validateAdminActivityFilters(filters);
  if (validationError) {
    return { status: "invalid", message: validationError };
  }

  try {
    const activity = await fetchActivity(
      token,
      buildAdminActivityQuery(filters, page)
    );
    return isCurrent() ? { status: "success", activity } : { status: "stale" };
  } catch (error) {
    return isCurrent() ? { status: "error", error } : { status: "stale" };
  }
}

export function getAdminActivityErrorMessage(error) {
  if (error?.status === 401) {
    return "Your session has expired. Please sign in again.";
  }
  if (error?.status === 403) {
    return "You do not have permission to view admin activity.";
  }
  if (error?.status === 422) {
    if (typeof error.detail === "string" && error.detail) return error.detail;
    if (Array.isArray(error.detail)) {
      const messages = error.detail
        .map((detail) =>
          typeof detail?.msg === "string" ? detail.msg.trim() : ""
        )
        .filter(Boolean);
      if (messages.length > 0) return messages.join("; ");
    }
    return "The activity filters were rejected. Check the values and try again.";
  }
  if (typeof error?.detail === "string" && error.detail) return error.detail;
  return error?.message || "Unable to load admin activity. Please try again.";
}

function AdminIdentity({ identity }) {
  return (
    <div className="min-w-0">
      <span className="block break-words font-medium text-ink">
        {identity.name}
      </span>
      {identity.id && (
        <span className="block break-all text-xs text-muted">
          {identity.id}
        </span>
      )}
    </div>
  );
}

function ActivityDetails({ item }) {
  const changes = getAdminActivityChanges(item);
  if (changes.length === 0) return <span className="text-muted">—</span>;

  return (
    <ul className="space-y-1.5">
      {changes.map((change) => (
        <li key={change.key} className="break-words">
          <span className="font-medium text-ink">{change.label}:</span>{" "}
          <span className="text-muted">{change.before}</span>
          <span className="px-1 text-muted" aria-hidden="true">→</span>
          <span className="text-body">{change.after}</span>
        </li>
      ))}
    </ul>
  );
}

export function AdminActivityLogContent({
  items,
  total,
  loading,
  error,
  onRetry,
}) {
  if (loading) {
    return (
      <section
        role="status"
        aria-live="polite"
        aria-label="Loading admin activity"
        className="overflow-hidden rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
      >
        <div className="animate-pulse space-y-4">
          {Array.from({ length: 5 }, (_, index) => (
            <div
              key={index}
              className="h-5 rounded bg-gray-200 dark:bg-white/10"
            />
          ))}
        </div>
        <span className="sr-only">Loading activity records.</span>
      </section>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex flex-col gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200 sm:flex-row sm:items-center"
      >
        <AlertCircle className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>{getAdminActivityErrorMessage(error)}</span>
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex items-center gap-2 rounded-lg px-2 py-1 font-semibold underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal sm:ml-auto"
        >
          <RotateCw className="h-4 w-4" aria-hidden="true" />
          Retry
        </button>
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <section className="flex flex-col items-center gap-2 rounded-xl border border-line bg-white px-4 py-12 text-center shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <Inbox className="h-8 w-8 text-muted" aria-hidden="true" />
        <h3 className="text-sm font-semibold text-ink">
          No admin activity found
        </h3>
        <p className="text-sm text-muted">
          Activity records will appear here when an admin management action is
          recorded.
        </p>
      </section>
    );
  }

  return (
    <section className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
      <div className="border-b border-line px-5 py-4">
        <h3 className="font-semibold text-ink">Activity records</h3>
        <p className="mt-0.5 text-xs text-muted">
          Showing {items.length} of {total} record{total === 1 ? "" : "s"}
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[1100px] table-fixed divide-y divide-line text-left text-sm">
          <caption className="sr-only">Admin activity log</caption>
          <colgroup>
            <col style={{ width: "18%" }} />
            <col style={{ width: "14%" }} />
            <col style={{ width: "17%" }} />
            <col style={{ width: "17%" }} />
            <col style={{ width: "10%" }} />
            <col style={{ width: "24%" }} />
          </colgroup>
          <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
            <tr>
              <th scope="col" className="px-4 py-3.5">Timestamp</th>
              <th scope="col" className="px-4 py-3.5">Action</th>
              <th scope="col" className="px-4 py-3.5">Actor</th>
              <th scope="col" className="px-4 py-3.5">Target</th>
              <th scope="col" className="px-4 py-3.5">Source</th>
              <th scope="col" className="px-4 py-3.5">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
            {items.map((item) => {
              const actor = getAdminActivityActor(item);
              const target = getAdminActivityTarget(item);
              return (
                <tr
                  key={item.id}
                  className="align-top transition duration-150 hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
                >
                  <td className="whitespace-nowrap px-4 py-3.5 text-muted">
                    {formatAdminActivityTimestamp(item.created_at)}
                  </td>
                  <td className="px-4 py-3.5 font-medium text-ink">
                    {getAdminActivityActionLabel(item.action)}
                  </td>
                  <td className="px-4 py-3.5">
                    <AdminIdentity identity={actor} />
                  </td>
                  <td className="px-4 py-3.5">
                    <AdminIdentity identity={target} />
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <span className="inline-flex rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                      {getAdminActivitySourceLabel(item.source)}
                    </span>
                  </td>
                  <td className="px-4 py-3.5">
                    <ActivityDetails item={item} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function AdminActivityLogPage() {
  const { token, logout } = useAuth();
  const [activity, setActivity] = useState({
    items: [],
    total: 0,
    page: 1,
    page_size: ADMIN_ACTIVITY_PAGE_SIZE,
  });
  const [queryState, dispatchQuery] = useReducer(
    adminActivityQueryReducer,
    INITIAL_ADMIN_ACTIVITY_QUERY_STATE
  );
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retryCount, setRetryCount] = useState(0);
  const requestGuardRef = useRef(null);
  const {
    draftFilters,
    committedFilters,
    page,
    filterValidationError,
  } = queryState;

  if (requestGuardRef.current === null) {
    requestGuardRef.current = createLatestRequestGuard();
  }

  useEffect(() => {
    const request = requestGuardRef.current.begin();
    setLoading(true);
    setError(null);

    loadAdminActivity({
      token,
      filters: committedFilters,
      page,
      isCurrent: request.isCurrent,
    })
      .then((result) => {
        if (!request.isCurrent() || result.status === "stale") return;
        if (result.status === "invalid") {
          dispatchQuery({
            type: "set-validation-error",
            message: result.message,
          });
          return;
        }
        if (result.status === "success") {
          setActivity(result.activity);
          dispatchQuery({
            type: "set-page",
            page: result.activity.page,
          });
          return;
        }
        if (
          result.error.status === 401 ||
          result.error.message === "UNAUTHORIZED"
        ) {
          logout();
          return;
        }
        setError(result.error);
      })
      .finally(() => {
        if (request.isCurrent()) setLoading(false);
      });

    return request.cancel;
  }, [token, committedFilters, page, retryCount, logout]);

  function updateDraftFilter(key, value) {
    dispatchQuery({ type: "update-filter", key, value });
  }

  function applyFilters(event) {
    event.preventDefault();
    dispatchQuery({ type: "apply-filters" });
  }

  function clearFilters() {
    dispatchQuery({ type: "clear-filters" });
  }

  const {
    currentPage,
    totalPages,
    canGoPrevious,
    canGoNext,
  } = getAdminActivityPagination(activity);

  return (
    <div className="min-w-0 w-full space-y-5">
      <section className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <h2 className="text-xl font-semibold text-ink">Admin activity</h2>
        <p className="mt-1 text-sm text-muted">
          Read-only history of administrator account management activity.
        </p>
      </section>

      <section className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <form
          onSubmit={applyFilters}
          aria-label="Activity log filters"
          aria-describedby={
            filterValidationError ? "activity-filter-error" : undefined
          }
          className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3"
        >
          <label className="block text-sm font-medium text-body">
            Action
            <select
              value={draftFilters.action}
              onChange={(event) =>
                updateDraftFilter("action", event.target.value)
              }
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            >
              <option value="">All activities</option>
              <option value="ADMIN_CREATED">Admin created</option>
              <option value="PROFILE_UPDATED">Profile updated</option>
              <option value="ROLE_CHANGED">Role changed</option>
              <option value="ACTIVATED">Admin activated</option>
              <option value="DEACTIVATED">Admin deactivated</option>
            </select>
          </label>

          <label className="block text-sm font-medium text-body">
            Actor Admin ID
            <input
              type="text"
              value={draftFilters.actorAdminId}
              onChange={(event) =>
                updateDraftFilter("actorAdminId", event.target.value)
              }
              placeholder="UUID"
              autoComplete="off"
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            />
          </label>

          <label className="block text-sm font-medium text-body">
            Target Admin ID
            <input
              type="text"
              value={draftFilters.targetAdminId}
              onChange={(event) =>
                updateDraftFilter("targetAdminId", event.target.value)
              }
              placeholder="UUID"
              autoComplete="off"
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            />
          </label>

          <label className="block text-sm font-medium text-body">
            Start date
            <input
              type="date"
              value={draftFilters.startDate}
              onChange={(event) =>
                updateDraftFilter("startDate", event.target.value)
              }
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            />
          </label>

          <label className="block text-sm font-medium text-body">
            End date
            <input
              type="date"
              value={draftFilters.endDate}
              onChange={(event) =>
                updateDraftFilter("endDate", event.target.value)
              }
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            />
          </label>

          <label className="block text-sm font-medium text-body">
            Sort order
            <select
              value={draftFilters.sortOrder}
              onChange={(event) =>
                updateDraftFilter("sortOrder", event.target.value)
              }
              className="mt-1 w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            >
              <option value="desc">Newest first</option>
              <option value="asc">Oldest first</option>
            </select>
          </label>

          {filterValidationError && (
            <p
              id="activity-filter-error"
              role="alert"
              className="text-sm text-red-700 dark:text-red-300 sm:col-span-2 xl:col-span-3"
            >
              {filterValidationError}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-2 sm:col-span-2 xl:col-span-3">
            <button
              type="submit"
              className="rounded-lg bg-wa-teal px-4 py-2 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal focus-visible:ring-offset-2"
            >
              Apply filters
            </button>
            <button
              type="button"
              onClick={clearFilters}
              className="rounded-lg border border-line bg-white px-4 py-2 text-sm font-semibold text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Clear filters
            </button>
            <span className="text-sm text-muted sm:ml-auto">
              Showing {committedFilters.sortOrder === "desc" ? "newest" : "oldest"}{" "}
              first
            </span>
          </div>
        </form>
      </section>

      <AdminActivityLogContent
        items={activity.items}
        total={activity.total}
        loading={loading}
        error={error}
        onRetry={() => setRetryCount((count) => count + 1)}
      />

      {!loading && !error && (
        <nav
          aria-label="Activity log pagination"
          className="flex flex-col gap-3 rounded-xl border border-line bg-white px-5 py-4 text-sm text-body shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between"
        >
          <p>
            {activity.total} matching record{activity.total === 1 ? "" : "s"} ·
            {" "}Page {currentPage} of {totalPages}
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() =>
                dispatchQuery({ type: "set-page", page: currentPage - 1 })
              }
              disabled={loading || !canGoPrevious}
              className="rounded-lg border border-line bg-white px-3 py-1.5 font-medium transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Previous
            </button>
            <button
              type="button"
              onClick={() =>
                dispatchQuery({ type: "set-page", page: currentPage + 1 })
              }
              disabled={loading || !canGoNext}
              className="rounded-lg border border-line bg-white px-3 py-1.5 font-medium transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
