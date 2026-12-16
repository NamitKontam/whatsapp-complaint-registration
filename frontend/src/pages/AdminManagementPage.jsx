import { useEffect, useMemo, useReducer, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  Pencil,
  Plus,
  Search,
  Shield,
  UserRoundCheck,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { fetchAdminAccounts } from "../services/adminApi";
import AdminAccountFormDialog from "../components/AdminAccountFormDialog";
import AdminManagementActionDialog from "../components/AdminManagementActionDialog";
import {
  ADMIN_LIST_PAGE_SIZE,
  INITIAL_ADMIN_LIST_FILTERS,
  adminListFilterReducer,
  buildAdminListQuery,
  createLatestRequestGuard,
  getAdminListContentState,
} from "../utils/adminManagementList";
import { getAdminRoleLabel } from "../utils/adminRoleLabel";

const ROLE_BADGE_STYLES = {
  ADMIN:
    "bg-slate-100 text-slate-700 ring-slate-600/15 dark:bg-slate-800 dark:text-slate-200",
  SUPER_ADMIN:
    "bg-[#DDF3E8] text-wa-teal-dark ring-wa-teal/20 dark:bg-wa-teal-dark/40 dark:text-wa-green",
};

const STATUS_BADGE_STYLES = {
  active:
    "bg-green-100 text-green-800 ring-green-600/20 dark:bg-green-900/40 dark:text-green-300",
  inactive:
    "bg-slate-100 text-slate-700 ring-slate-600/15 dark:bg-slate-800 dark:text-slate-300",
};

export default function AdminManagementPage() {
  const { token, admin, logout } = useAuth();
  const [filters, dispatch] = useReducer(
    adminListFilterReducer,
    INITIAL_ADMIN_LIST_FILTERS
  );
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [retryCount, setRetryCount] = useState(0);
  const [createDialogOpen, setCreateDialogOpen] = useState(false);
  const [dialogMode, setDialogMode] = useState(null);
  const [editingAdminId, setEditingAdminId] = useState(null);
  const [pendingAction, setPendingAction] = useState(null);
  const [successMessage, setSuccessMessage] = useState("");
  const requestGuardRef = useRef(null);

  if (requestGuardRef.current === null) {
    requestGuardRef.current = createLatestRequestGuard();
  }

  const query = useMemo(
    () => buildAdminListQuery(filters),
    [
      filters.page,
      filters.debouncedSearch,
      filters.role,
      filters.status,
      filters.sortBy,
      filters.sortOrder,
    ]
  );
  const contentState = getAdminListContentState({
    hasLoaded,
    loading,
    error,
    items,
  });
  const totalPages = Math.max(1, Math.ceil(total / ADMIN_LIST_PAGE_SIZE));

  useEffect(() => {
    const timerId = setTimeout(() => {
      dispatch({ type: "commit-search", value: filters.search });
    }, 300);
    return () => clearTimeout(timerId);
  }, [filters.search]);

  useEffect(() => {
    const request = requestGuardRef.current.begin();
    setLoading(true);
    setError(null);

    fetchAdminAccounts(token, query)
      .then((response) => {
        if (!request.isCurrent()) return;
        setItems(response.items);
        setTotal(response.total);
        setHasLoaded(true);
      })
      .catch((requestError) => {
        if (!request.isCurrent()) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
          return;
        }
        if (requestError.status === 403) {
          setItems([]);
          setTotal(0);
          setHasLoaded(false);
        }
        setError({
          status: requestError.status,
          message:
            requestError.status === 403
              ? "You do not have permission to view administrator accounts."
              : requestError.message,
        });
      })
      .finally(() => {
        if (request.isCurrent()) setLoading(false);
      });

    return request.cancel;
  }, [token, query, retryCount, logout]);

  useEffect(() => {
    if (hasLoaded && filters.page > totalPages) {
      dispatch({ type: "set-page", page: totalPages });
    }
  }, [filters.page, hasLoaded, totalPages]);

  const firstResult = total === 0 ? 0 : (filters.page - 1) * ADMIN_LIST_PAGE_SIZE + 1;
  const lastResult = Math.min(filters.page * ADMIN_LIST_PAGE_SIZE, total);

  return (
    <div className="min-w-0 w-full space-y-5">
      <section className="flex flex-col gap-4 rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-ink">
            Administrator accounts
          </h2>
          <p className="mt-1 text-sm text-muted">
            {getAdminRoleLabel("SUPER_ADMIN")}s can review administrator
            accounts and their current access status.
          </p>
        </div>
        <div className="flex flex-col items-start gap-1 sm:items-end">
          <button
            type="button"
            onClick={() => {
              setSuccessMessage("");
              setDialogMode("create");
              setCreateDialogOpen(true);
            }}
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition duration-150 hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-60 sm:w-auto"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            Create Admin
          </button>
        </div>
      </section>

      {successMessage && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-900 dark:border-green-900 dark:bg-green-950/30 dark:text-green-100"
        >
          <span>{successMessage}</span>
          <button
            type="button"
            onClick={() => setSuccessMessage("")}
            className="shrink-0 rounded px-2 py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
            aria-label="Dismiss success message"
          >
            Dismiss
          </button>
        </div>
      )}

      <section
        aria-label="Admin account filters"
        className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:grid-cols-2 xl:grid-cols-5"
      >
        <label className="relative sm:col-span-2 xl:col-span-1">
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Search admins
          </span>
          <Search className="pointer-events-none absolute bottom-2.5 left-3 h-4 w-4 text-muted" />
          <input
            type="search"
            value={filters.search}
            onChange={(event) =>
              dispatch({ type: "set-search", value: event.target.value })
            }
            placeholder="Name or email"
            className="w-full rounded-lg border border-line bg-white py-2 pl-9 pr-3 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          />
        </label>

        <label>
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Role
          </span>
          <select
            value={filters.role}
            onChange={(event) =>
              dispatch({ type: "set-role", value: event.target.value })
            }
            className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          >
            <option value="">All roles</option>
            <option value="ADMIN">Admin</option>
            <option value="SUPER_ADMIN">
              {getAdminRoleLabel("SUPER_ADMIN")}
            </option>
          </select>
        </label>

        <label>
          <span className="mb-1.5 block text-xs font-medium text-muted">
            Account status
          </span>
          <select
            value={filters.status}
            onChange={(event) =>
              dispatch({ type: "set-status", value: event.target.value })
            }
            className="w-full rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          >
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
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
            <option value="name">Name</option>
            <option value="email">Email</option>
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

      {error && hasLoaded && (
        <div
          role="alert"
          className={`flex items-start gap-2 rounded-xl border p-4 text-sm ${
            error.status === 403
              ? "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100"
              : "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200"
          }`}
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{error.status === 403 ? "Access denied. " : ""}{error.message}</span>
          <button
            type="button"
            onClick={() => setRetryCount((count) => count + 1)}
            className="ml-auto shrink-0 rounded px-2 py-1 font-semibold underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
          >
            Retry
          </button>
        </div>
      )}

      <section className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <div className="flex flex-col gap-1 border-b border-line px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-semibold text-ink">Admin accounts</h3>
            <p className="mt-0.5 text-xs text-muted">
              {total} administrator{total === 1 ? "" : "s"} found
            </p>
          </div>
          {loading && hasLoaded && (
            <div
              role="status"
              aria-live="polite"
              className="inline-flex items-center gap-2 text-xs font-medium text-wa-teal dark:text-wa-green"
            >
              <LoaderCircle
                className="h-4 w-4 animate-spin"
                aria-hidden="true"
              />
              Updating results…
            </div>
          )}
        </div>

        <div className="overflow-x-auto">
          {contentState === "loading" && (
            <p role="status" aria-live="polite" className="sr-only">
              Loading administrator accounts.
            </p>
          )}
          <table className="w-full min-w-[980px] table-fixed divide-y divide-line text-left text-sm">
            <caption className="sr-only">Administrator account list</caption>
            <colgroup>
              <col style={{ width: "16%" }} />
              <col style={{ width: "24%" }} />
              <col style={{ width: "12%" }} />
              <col style={{ width: "14%" }} />
              <col style={{ width: "14%" }} />
              <col style={{ width: "20%" }} />
            </colgroup>
            <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
              <tr>
                <th scope="col" className="px-4 py-3.5">Name</th>
                <th scope="col" className="px-4 py-3.5">Email</th>
                <th scope="col" className="px-4 py-3.5">Role</th>
                <th scope="col" className="px-4 py-3.5">Account status</th>
                <th scope="col" className="px-4 py-3.5">Created</th>
                <th scope="col" className="px-4 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
              {contentState === "loading" ? (
                Array.from({ length: 5 }, (_, index) => (
                  <tr key={index} className="animate-pulse">
                    <td colSpan={6} className="px-4 py-3.5">
                      <div className="h-4 w-full rounded bg-gray-200 dark:bg-white/10" />
                    </td>
                  </tr>
                ))
              ) : contentState === "error" ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center">
                    <div className="flex flex-col items-center gap-2 text-muted">
                      <AlertCircle className="h-8 w-8 text-red-500" aria-hidden="true" />
                      <p role="alert" className="text-sm font-medium text-ink">
                        {error?.status === 403
                          ? "Access denied. You cannot view admin accounts."
                          : error?.message || "Unable to load admin accounts."}
                      </p>
                      <button
                        type="button"
                        onClick={() => setRetryCount((count) => count + 1)}
                        className="rounded-lg px-3 py-1.5 text-sm font-semibold text-wa-teal underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:text-wa-green"
                      >
                        Try again
                      </button>
                    </div>
                  </td>
                </tr>
              ) : contentState === "empty" ? (
                <tr>
                  <td colSpan={6} className="px-4 py-12 text-center">
                    <div className="flex flex-col items-center gap-2 text-muted">
                      <Inbox className="h-8 w-8" aria-hidden="true" />
                      <p className="text-sm font-medium text-ink">
                        No administrator accounts found
                      </p>
                      <p className="text-xs">
                        Try changing the search or filters.
                      </p>
                    </div>
                  </td>
                </tr>
              ) : (
                items.map((item) => (
                  <AdminAccountRow
                    key={item.id}
                    account={item}
                    currentAdminId={admin?.id}
                    onEdit={() => {
                      setSuccessMessage("");
                      setEditingAdminId(item.id);
                      setDialogMode("edit");
                      setCreateDialogOpen(true);
                    }}
                    onChangeRole={(nextRole) => {
                      setSuccessMessage("");
                      setPendingAction({ type: "role", account: item, nextRole });
                    }}
                    onChangeActivation={(nextIsActive) => {
                      setSuccessMessage("");
                      setPendingAction({
                        type: "activation",
                        account: item,
                        nextIsActive,
                      });
                    }}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between sm:px-5">
          <span>
            Showing {firstResult}–{lastResult} of {total}
          </span>
          <div className="flex items-center justify-between gap-2 sm:justify-end">
            <button
              type="button"
              disabled={filters.page <= 1 || loading}
              onClick={() =>
                dispatch({ type: "set-page", page: filters.page - 1 })
              }
              className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              Previous
            </button>
            <span className="whitespace-nowrap text-xs font-medium text-ink">
              Page {filters.page} of {totalPages}
            </span>
            <button
              type="button"
              disabled={filters.page >= totalPages || loading}
              onClick={() =>
                dispatch({ type: "set-page", page: filters.page + 1 })
              }
              className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      </section>

      <AdminAccountFormDialog
        open={createDialogOpen}
        mode={dialogMode || "create"}
        adminId={editingAdminId}
        token={token}
        onClose={() => {
          setCreateDialogOpen(false);
          setDialogMode(null);
          setEditingAdminId(null);
        }}
        onUnauthorized={logout}
        onSuccess={() => {
          setCreateDialogOpen(false);
          setSuccessMessage(
            dialogMode === "edit"
              ? "Admin profile updated successfully."
              : "Admin account created successfully."
          );
          setDialogMode(null);
          setEditingAdminId(null);
          setRetryCount((count) => count + 1);
        }}
      />
      <AdminManagementActionDialog
        open={Boolean(pendingAction)}
        action={pendingAction}
        token={token}
        onClose={() => setPendingAction(null)}
        onUnauthorized={logout}
        onSuccess={(action) => {
          setPendingAction(null);
          setSuccessMessage(
            action.type === "role"
              ? `${action.account.name}'s role was changed to ${
                  getAdminRoleLabel(action.nextRole)
                }.`
              : `${action.account.name}'s account was ${
                  action.nextIsActive ? "activated" : "deactivated"
                }.`
          );
          setRetryCount((count) => count + 1);
        }}
      />
    </div>
  );
}

function AdminAccountRow({
  account,
  currentAdminId,
  onEdit,
  onChangeRole,
  onChangeActivation,
}) {
  const roleLabel = getAdminRoleLabel(account.role);
  const status = account.is_active ? "active" : "inactive";

  return (
    <tr className="transition duration-150 hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]">
      <td className="whitespace-nowrap px-4 py-3.5 font-medium text-ink">
        {account.name}
      </td>
      <td className="px-4 py-3.5 text-body">
        <span className="block truncate" title={account.email}>
          {account.email}
        </span>
      </td>
      <td className="whitespace-nowrap px-4 py-3.5">
        <span
          className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
            ROLE_BADGE_STYLES[account.role] ||
            "bg-slate-100 text-slate-700 ring-slate-600/15"
          }`}
        >
          {roleLabel}
        </span>
      </td>
      <td className="whitespace-nowrap px-4 py-3.5">
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${STATUS_BADGE_STYLES[status]}`}
        >
          <span
            aria-hidden="true"
            className={`h-1.5 w-1.5 rounded-full ${
              account.is_active ? "bg-green-600" : "bg-slate-500"
            }`}
          />
          {account.is_active ? "Active" : "Inactive"}
        </span>
      </td>
      <td className="whitespace-nowrap px-4 py-3.5 text-muted">
        {formatCreatedDate(account.created_at)}
      </td>
      <td className="whitespace-nowrap px-4 py-3.5 text-right">
        <div className="inline-flex items-center gap-1">
          <button
            type="button"
            onClick={() =>
              onChangeRole(
                account.role === "SUPER_ADMIN" ? "ADMIN" : "SUPER_ADMIN"
              )
            }
            disabled={isAdminManagementActionDisabled(
              account,
              currentAdminId,
              "role"
            )}
            title={
              account.role === "SUPER_ADMIN"
                ? "Demote to Admin"
                : `Promote to ${getAdminRoleLabel("SUPER_ADMIN")}`
            }
            aria-label={`${
              account.role === "SUPER_ADMIN"
                ? "Demote"
                : "Promote"
            } ${account.name} ${
              account.role === "SUPER_ADMIN"
                ? `to ${getAdminRoleLabel("ADMIN")}`
                : `to ${getAdminRoleLabel("SUPER_ADMIN")}`
            }`}
            className="rounded-lg p-1.5 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-white/10 dark:hover:text-wa-green"
          >
            <Shield className="h-5 w-5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => onChangeActivation(!account.is_active)}
            disabled={isAdminManagementActionDisabled(
              account,
              currentAdminId,
              "activation"
            )}
            title={account.is_active ? "Deactivate admin" : "Activate admin"}
            aria-label={`${account.is_active ? "Deactivate" : "Activate"} ${
              account.name
            }`}
            className="rounded-lg p-1.5 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-40 dark:hover:bg-white/10 dark:hover:text-wa-green"
          >
            <UserRoundCheck className="h-5 w-5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={onEdit}
            title="Edit admin profile"
            aria-label={`Edit ${account.name}'s profile`}
            className="rounded-lg p-1.5 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10 dark:hover:text-wa-green"
          >
            <Pencil className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>
      </td>
    </tr>
  );
}

export function isAdminManagementActionDisabled(
  account,
  currentAdminId,
  actionType
) {
  if (account.id !== currentAdminId) return false;
  return actionType === "role"
    ? account.role === "SUPER_ADMIN"
    : account.is_active;
}

function formatCreatedDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleDateString();
}
