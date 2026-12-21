import { useEffect, useReducer, useState } from "react";
import { Search, Inbox, Phone } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import {
  fetchAllActiveDepartments,
  fetchComplaints,
} from "../services/adminApi";
import ComplaintStatusBadge from "../components/ComplaintStatusBadge";
import ComplaintRoutingDialog from "../components/ComplaintRoutingDialog";
import ComplaintRoutingAction from "../components/ComplaintRoutingAction";
import SuperAdminComplaintDistributionControls from "../components/SuperAdminComplaintDistributionControls";
import {
  formatWhatsAppPhoneNumber,
  isWhatsAppPhoneNumber,
} from "../utils/phoneDisplay";
import {
  canManageComplaintRouting,
} from "../utils/complaintRouting";
import {
  buildComplaintsQuery,
  complaintFilterReducer,
  getComplaintTotalPages,
  INITIAL_COMPLAINT_FILTERS,
} from "../utils/complaintsList";

function getInitials(name) {
  if (!name) return "?";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function resolveComplaintCustomerDisplay(item) {
  const customerName =
    typeof item.customer_name === "string" ? item.customer_name.trim() : "";
  const isPhoneNumber = isWhatsAppPhoneNumber(customerName);

  return {
    label: customerName,
    hasName: Boolean(customerName) && !isPhoneNumber,
  };
}

export function activateComplaintRowOnKeyDown(event, onActivate) {
  if (event.key !== "Enter") return;
  event.preventDefault();
  onActivate();
}

export default function ComplaintsPage({ onSelectComplaint }) {
  const { token, admin, logout } = useAuth();
  const canManageRouting = canManageComplaintRouting(admin?.role);
  const [filters, dispatch] = useReducer(
    complaintFilterReducer,
    INITIAL_COMPLAINT_FILTERS
  );

  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [departments, setDepartments] = useState([]);
  const [departmentsLoading, setDepartmentsLoading] = useState(false);
  const [departmentsError, setDepartmentsError] = useState("");
  const [departmentsRetryCount, setDepartmentsRetryCount] = useState(0);
  const [routingComplaintId, setRoutingComplaintId] = useState(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [successMessage, setSuccessMessage] = useState("");
  const totalCount =
    Number.isFinite(data.total) && Number.isInteger(data.total) && data.total >= 0
      ? data.total
      : 0;
  const totalPages = getComplaintTotalPages(totalCount);
  const currentPage =
    Number.isFinite(filters.page) &&
    Number.isInteger(filters.page) &&
    filters.page >= 1
      ? Math.min(filters.page, totalPages)
      : 1;

  useEffect(() => {
    if (!canManageRouting) {
      setDepartments([]);
      return undefined;
    }

    let active = true;
    setDepartmentsLoading(true);
    setDepartmentsError("");
    fetchAllActiveDepartments(token)
      .then((loadedDepartments) => {
        if (active) setDepartments(loadedDepartments);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setDepartmentsError(
          requestError.message || "Unable to load active departments."
        );
      })
      .finally(() => {
        if (active) setDepartmentsLoading(false);
      });

    return () => {
      active = false;
    };
  }, [canManageRouting, departmentsRetryCount, logout, token]);

  useEffect(() => {
    const timerId = setTimeout(() => {
      dispatch({ type: "commit-search", value: filters.search });
    }, 300);
    return () => clearTimeout(timerId);
  }, [filters.search]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    fetchComplaints(
      token,
      buildComplaintsQuery({ ...filters, page: currentPage })
    )
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (!active) return;
        if (err.message === "UNAUTHORIZED") {
          logout();
        } else {
          setError(err.message);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    token,
    filters.debouncedSearch,
    filters.status,
    currentPage,
    filters.sortBy,
    filters.sortOrder,
    refreshVersion,
    logout,
  ]);

  useEffect(() => {
    if (filters.page !== currentPage) {
      dispatch({
        type: "set-page",
        value: currentPage,
        totalPages,
      });
    }
  }, [filters.page, currentPage, totalPages]);

  const routingComplaint = data.items.find(
    (item) => item.id === routingComplaintId
  );

  return (
    <div className="space-y-4">
      {canManageRouting && (
        <SuperAdminComplaintDistributionControls
          role={admin?.role}
          departments={departments}
          departmentsLoading={departmentsLoading}
          departmentsError={departmentsError}
          token={token}
          onRefresh={() => setRefreshVersion((version) => version + 1)}
          onUnauthorized={logout}
        />
      )}

      {canManageRouting && departmentsLoading && (
        <p role="status" className="text-sm text-muted">
          Loading active departments...
        </p>
      )}
      {canManageRouting && departmentsError && (
        <div
          role="alert"
          className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700"
        >
          <p>{departmentsError}</p>
          <button
            type="button"
            className="mt-2 font-semibold underline"
            onClick={() =>
              setDepartmentsRetryCount((count) => count + 1)
            }
          >
            Retry loading departments
          </button>
        </div>
      )}
      {successMessage && (
        <p
          role="status"
          className="rounded-xl border border-green-200 bg-green-50 p-3 text-sm text-green-800"
        >
          {successMessage}
        </p>
      )}

      <section
        aria-label="Complaint filters"
        className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:grid-cols-2 xl:grid-cols-4"
      >
        <label className="relative sm:col-span-2 xl:col-span-1">
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Search complaints
          </span>
          <Search className="pointer-events-none absolute bottom-2.5 left-3 h-4 w-4 text-muted" />
          <input
            type="search"
            value={filters.search}
            onChange={(event) =>
              dispatch({ type: "set-search", value: event.target.value })
            }
            placeholder="Complaint #, name, or phone"
            className="w-full rounded-lg border border-line bg-white py-2 pl-9 pr-3 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          />
        </label>

        <label>
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Status
          </span>
          <select
            value={filters.status}
            onChange={(event) =>
              dispatch({ type: "set-status", value: event.target.value })
            }
            className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          >
            <option value="">All statuses</option>
            <option value="SUBMITTED">Submitted</option>
            <option value="UNDER_REVIEW">Under Review</option>
            <option value="RESOLVED">Resolved</option>
            <option value="REJECTED">Rejected</option>
          </select>
        </label>

        <label>
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Sort by
          </span>
          <select
            value={filters.sortBy}
            onChange={(event) =>
              dispatch({ type: "set-sort-by", value: event.target.value })
            }
            className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          >
            <option value="created_at">Created date</option>
            <option value="complaint_number">Complaint number</option>
          </select>
        </label>

        <label>
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Sort order
          </span>
          <select
            value={filters.sortOrder}
            onChange={(event) =>
              dispatch({ type: "set-sort-order", value: event.target.value })
            }
            className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          >
            <option value="desc">Descending</option>
            <option value="asc">Ascending</option>
          </select>
        </label>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700"
        >
          {error}
        </div>
      )}

      {/* Table Card */}
      <div className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1120px] table-fixed divide-y divide-line text-left text-sm">
            <caption className="sr-only">Complaints</caption>
            <colgroup>
              <col style={{ width: "15%" }} />
              <col style={{ width: "25%" }} />
              <col style={{ width: "23%" }} />
              <col style={{ width: "12%" }} />
              <col style={{ width: "15%" }} />
              <col style={{ width: "10%" }} />
            </colgroup>
            <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
              <tr>
                <th scope="col" className="px-4 py-3.5">Complaint #</th>
                <th scope="col" className="px-4 py-3.5">Customer</th>
                <th scope="col" className="px-4 py-3.5">Routing</th>
                <th scope="col" className="px-4 py-3.5">Status</th>
                <th scope="col" className="px-4 py-3.5">Created At</th>
                <th scope="col" className="px-4 py-3.5">
                  {canManageRouting ? "Actions" : ""}
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
              {loading ? (
                Array.from({ length: 5 }).map((_, idx) => (
                  <tr key={idx} className="animate-pulse">
                    <td className="px-4 py-3.5" colSpan={6}>
                      <div className="h-4 w-full rounded bg-gray-200 dark:bg-white/10" />
                    </td>
                  </tr>
                ))
              ) : data.items.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center">
                    <div className="flex flex-col items-center gap-2 text-muted">
                      <Inbox className="h-8 w-8" />
                      <p className="text-sm font-medium">No complaints found</p>
                    </div>
                  </td>
                </tr>
              ) : (
                data.items.map((item) => {
                  const { label: customerLabel, hasName } =
                    resolveComplaintCustomerDisplay(item);
                  const phoneLabel = formatWhatsAppPhoneNumber(
                    item.whatsapp_number
                  );

                  return (
                    <tr
                      key={item.id}
                      role="link"
                      tabIndex={0}
                      aria-label={`View complaint ${item.complaint_number}`}
                      onClick={() => onSelectComplaint(item.id)}
                      onKeyDown={(event) =>
                        activateComplaintRowOnKeyDown(event, () =>
                          onSelectComplaint(item.id)
                        )
                      }
                      className="cursor-pointer transition duration-150 hover:bg-[#E7F8EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-wa-teal dark:hover:bg-[#1F2C33]"
                    >
                      <td className="whitespace-nowrap px-4 py-3.5 font-semibold text-wa-teal dark:text-wa-green">
                        {item.complaint_number}
                      </td>
                      <td className="px-4 py-3.5 text-body">
                        <div className="flex min-w-0 items-center gap-2.5">
                          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-wa-teal text-xs font-semibold text-white">
                            {!hasName ? (
                              <Phone className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              getInitials(customerLabel)
                            )}
                          </span>
                          <div className="min-w-0">
                            <span
                              className="block truncate font-medium text-ink"
                              title={customerLabel}
                            >
                              {customerLabel}
                            </span>
                            {hasName && (
                              <span
                                className="block truncate text-xs text-muted"
                                title={phoneLabel}
                              >
                                {phoneLabel}
                              </span>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-xs">
                        {item.department_name ? (
                          <div className="space-y-1">
                            <p className="font-medium text-ink">
                              {item.department_name}
                            </p>
                            <p className="text-muted">
                              {item.category_name || "Category unavailable"}
                            </p>
                            <p className="text-muted">
                              {item.assigned_admin_name
                                ? `Assigned: ${item.assigned_admin_name}`
                                : "Unassigned"}
                            </p>
                          </div>
                        ) : (
                          <span className="inline-flex rounded-full bg-orange-100 px-2.5 py-1 font-semibold text-orange-800">
                            Unclassified
                          </span>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5">
                        <ComplaintStatusBadge status={item.status} />
                      </td>
                      <td className="whitespace-nowrap px-4 py-3.5 text-muted">
                        {new Date(item.created_at).toLocaleString()}
                      </td>
                      <td className="px-4 py-3.5">
                        {canManageRouting && (
                          <ComplaintRoutingAction
                            role={admin?.role}
                            complaint={item}
                            onOpen={() => setRoutingComplaintId(item.id)}
                          />
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        <div className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between sm:px-5">
          <span>
            Total: {totalCount} complaint{totalCount === 1 ? "" : "s"}
          </span>
          <div className="flex items-center justify-between gap-2 sm:justify-end">
            <button
              type="button"
              disabled={currentPage <= 1}
              onClick={() =>
                dispatch({
                  type: "set-page",
                  value: currentPage - 1,
                  totalPages,
                })
              }
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Previous
            </button>
            <span className="text-xs font-medium text-ink">
              Page {currentPage} of {totalPages}
            </span>
            <button
              type="button"
              disabled={currentPage >= totalPages}
              onClick={() =>
                dispatch({
                  type: "set-page",
                  value: currentPage + 1,
                  totalPages,
                })
              }
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {routingComplaint && canManageRouting && (
        <ComplaintRoutingDialog
          key={routingComplaint.id}
          complaint={routingComplaint}
          departments={departments}
          token={token}
          onClose={() => setRoutingComplaintId(null)}
          onRefresh={() => setRefreshVersion((version) => version + 1)}
          onSuccess={setSuccessMessage}
          onUnauthorized={logout}
        />
      )}
    </div>
  );
}
