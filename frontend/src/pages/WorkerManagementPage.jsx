import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  Plus,
  Search,
} from "lucide-react";
import WorkerManagementDialog from "../components/WorkerManagementDialog";
import { useAuth } from "../context/AuthContext";
import {
  createWorker,
  fetchAllWorkerDepartments,
  fetchWorkers,
  updateWorker,
  updateWorkerStatus,
} from "../services/adminApi";
import {
  getWorkerManagementErrorMessage,
  WORKER_MANAGEMENT_PAGE_SIZE,
} from "../utils/workerManagement";

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]";
const BUTTON_CLASS =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50";

function formatConsentTimestamp(value) {
  return value ? new Date(value).toLocaleString() : null;
}

function WorkerConsentDetails({ worker }) {
  return (
    <div className="space-y-1">
      <span
        className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${
          worker.whatsapp_notification_consent
            ? "bg-green-100 text-green-800 dark:bg-green-950/50 dark:text-green-200"
            : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200"
        }`}
      >
        {worker.whatsapp_notification_consent ? "Granted" : "Not granted"}
      </span>
      {worker.whatsapp_notification_consent_at && (
        <p className="text-xs text-muted">
          Granted {formatConsentTimestamp(worker.whatsapp_notification_consent_at)}
        </p>
      )}
      {worker.whatsapp_notification_consent_revoked_at && (
        <p className="text-xs text-muted">
          Revoked{" "}
          {formatConsentTimestamp(
            worker.whatsapp_notification_consent_revoked_at
          )}
        </p>
      )}
      {worker.whatsapp_notification_consent_source && (
        <p className="text-xs text-muted">
          Source: {worker.whatsapp_notification_consent_source}
        </p>
      )}
    </div>
  );
}

function WorkerActions({ worker, onEdit, onConsent, onStatus }) {
  return (
    <div className="flex flex-wrap gap-2">
      <button
        type="button"
        onClick={() => onEdit(worker)}
        className="rounded-lg border border-line px-3 py-1.5 text-xs font-semibold text-body transition hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10"
      >
        Edit
      </button>
      <button
        type="button"
        onClick={() => onConsent(worker)}
        className="rounded-lg border border-line px-3 py-1.5 text-xs font-semibold text-body transition hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10"
      >
        {worker.whatsapp_notification_consent
          ? "Revoke consent"
          : "Grant consent"}
      </button>
      <button
        type="button"
        onClick={() => onStatus(worker)}
        className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal ${
          worker.is_active
            ? "border-red-200 text-red-700 hover:bg-red-50 dark:border-red-900 dark:text-red-200 dark:hover:bg-red-950/30"
            : "border-green-200 text-green-800 hover:bg-green-50 dark:border-green-900 dark:text-green-200 dark:hover:bg-green-950/30"
        }`}
      >
        {worker.is_active ? "Deactivate" : "Activate"}
      </button>
    </div>
  );
}

export default function WorkerManagementPage() {
  const { token, admin, logout } = useAuth();
  const isSuperAdmin = admin?.role === "SUPER_ADMIN";
  const [departments, setDepartments] = useState([]);
  const [departmentLoading, setDepartmentLoading] = useState(true);
  const [departmentError, setDepartmentError] = useState("");
  const [workers, setWorkers] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [activeFilter, setActiveFilter] = useState("");
  const [page, setPage] = useState(1);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [dialog, setDialog] = useState(null);
  const [successMessage, setSuccessMessage] = useState("");

  const departmentNames = useMemo(
    () => new Map(departments.map((department) => [department.id, department.name])),
    [departments]
  );
  const pageCount = Math.max(
    1,
    Math.ceil(total / WORKER_MANAGEMENT_PAGE_SIZE)
  );

  useEffect(() => {
    const timerId = setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 250);
    return () => clearTimeout(timerId);
  }, [searchInput]);

  useEffect(() => {
    let active = true;
    setDepartmentLoading(true);
    setDepartmentError("");
    setDepartments([]);
    fetchAllWorkerDepartments(token)
      .then((items) => {
        if (active) setDepartments(items);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setDepartmentError(
          getWorkerManagementErrorMessage(
            requestError,
            "Unable to load authorized departments."
          )
        );
      })
      .finally(() => {
        if (active) setDepartmentLoading(false);
      });

    return () => {
      active = false;
    };
  }, [logout, refreshVersion, token]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    setWorkers([]);
    setTotal(0);
    fetchWorkers(token, {
      page,
      pageSize: WORKER_MANAGEMENT_PAGE_SIZE,
      search: search || undefined,
      departmentId: departmentFilter || undefined,
      isActive: activeFilter === "" ? undefined : activeFilter === "active",
    })
      .then((response) => {
        if (!active) return;
        setWorkers(response.items);
        setTotal(response.total);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setError(
          getWorkerManagementErrorMessage(
            requestError,
            "Unable to load Workers."
          )
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [
    activeFilter,
    departmentFilter,
    logout,
    page,
    refreshVersion,
    search,
    token,
  ]);

  useEffect(() => {
    if (!loading && page > pageCount) setPage(pageCount);
  }, [loading, page, pageCount]);

  async function submitDialog(action, payload) {
    let result;
    if (action.type === "create") {
      result = await createWorker(token, payload);
    } else if (action.type === "edit") {
      result = await updateWorker(token, action.worker.id, payload);
    } else if (action.type === "consent") {
      result = await updateWorker(token, action.worker.id, payload);
    } else {
      result = await updateWorkerStatus(
        token,
        action.worker.id,
        payload.is_active
      );
    }
    return result;
  }

  function showSuccess(action, result) {
    if (action.type === "create") {
      setSuccessMessage(
        result?.whatsapp_notification_consent
          ? "Worker created. Invitation delivery status is not exposed by the API."
          : "Worker created."
      );
    } else if (action.type === "edit") {
      setSuccessMessage("Worker details updated.");
    } else if (action.type === "consent") {
      setSuccessMessage(
        action.grantConsent
          ? "Consent recorded. Invitation delivery status is not exposed by the API."
          : "WhatsApp notification consent revoked."
      );
    } else {
      setSuccessMessage(
        action.nextIsActive
          ? "Worker activated. Previously revoked sessions are not restored."
          : "Worker deactivated and existing sessions revoked."
      );
    }
    setRefreshVersion((version) => version + 1);
  }

  const retry = () => setRefreshVersion((version) => version + 1);

  return (
    <div className="min-w-0 w-full space-y-5">
      <section className="flex flex-col gap-4 rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-ink">Worker Management</h2>
          <p className="mt-1 text-sm text-muted">
            Manage Worker access, department, and recorded WhatsApp consent.
            Invitation delivery status is not exposed by the API.
          </p>
        </div>
        <button
          type="button"
          disabled={departmentLoading || departments.length === 0}
          onClick={() => {
            setSuccessMessage("");
            setDialog({ type: "create" });
          }}
          className={`${BUTTON_CLASS} w-full sm:w-auto`}
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          Create Worker
        </button>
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

      {departmentError && (
        <ErrorBanner message={departmentError} onRetry={retry} />
      )}

      <section className="grid gap-3 rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:grid-cols-2 xl:grid-cols-3">
        <label className="relative block">
          <span className="sr-only">Search Workers by name or phone</span>
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
            aria-hidden="true"
          />
          <input
            className={`${INPUT_CLASS} pl-9`}
            value={searchInput}
            onChange={(event) => setSearchInput(event.target.value)}
            placeholder="Search name or phone"
          />
        </label>
        <label>
          <span className="sr-only">Filter by department</span>
          <select
            className={INPUT_CLASS}
            value={departmentFilter}
            onChange={(event) => {
              setDepartmentFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All authorized departments</option>
            {departments.map((department) => (
              <option key={department.id} value={department.id}>
                {department.name}
                {!department.is_active ? " (Inactive)" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="sr-only">Filter by Worker status</span>
          <select
            className={INPUT_CLASS}
            value={activeFilter}
            onChange={(event) => {
              setActiveFilter(event.target.value);
              setPage(1);
            }}
          >
            <option value="">All statuses</option>
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </select>
        </label>
      </section>

      {error && <ErrorBanner message={error} onRetry={retry} />}

      <section
        aria-label="Workers"
        className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
      >
        {loading ? (
          <div role="status" className="flex items-center gap-2 p-6 text-sm text-muted">
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden="true" />
            Loading Workers...
          </div>
        ) : error && workers.length === 0 ? (
          <div className="p-6 text-sm text-muted">
            Worker records could not be loaded.
          </div>
        ) : workers.length === 0 ? (
          <div className="p-8 text-center">
            <p className="font-semibold text-ink">
              {search || departmentFilter || activeFilter
                ? "No Workers match these filters."
                : "No Workers yet."}
            </p>
            <p className="mt-1 text-sm text-muted">
              Create a Worker to start managing access and assignments.
            </p>
          </div>
        ) : (
          <>
            <div className="grid gap-3 p-4 md:hidden">
              {workers.map((worker) => (
                <article
                  key={worker.id}
                  className="space-y-3 rounded-lg border border-line p-4"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h3 className="truncate font-semibold text-ink">
                        {worker.name}
                      </h3>
                      <p className="mt-1 break-all text-sm text-muted">
                        {worker.phone_number}
                      </p>
                      {worker.email && (
                        <p className="mt-1 break-all text-sm text-muted">
                          {worker.email}
                        </p>
                      )}
                    </div>
                    <ActiveStatus isActive={worker.is_active} />
                  </div>
                  <p className="text-sm text-body">
                    Department:{" "}
                    {departmentNames.get(worker.department_id) ||
                      "Unavailable in authorized department list"}
                  </p>
                  <WorkerConsentDetails worker={worker} />
                  <WorkerActions
                    worker={worker}
                    onEdit={(record) => setDialog({ type: "edit", worker: record })}
                    onConsent={(record) =>
                      setDialog({
                        type: "consent",
                        worker: record,
                        grantConsent: !record.whatsapp_notification_consent,
                      })
                    }
                    onStatus={(record) =>
                      setDialog({
                        type: "status",
                        worker: record,
                        nextIsActive: !record.is_active,
                      })
                    }
                  />
                </article>
              ))}
            </div>
            <div className="hidden overflow-x-auto md:block">
              <table className="w-full min-w-[980px] divide-y divide-line text-left text-sm">
                <caption className="sr-only">Worker management list</caption>
                <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
                  <tr>
                    <th scope="col" className="px-4 py-3.5">Worker</th>
                    <th scope="col" className="px-4 py-3.5">Department</th>
                    <th scope="col" className="px-4 py-3.5">Status</th>
                    <th scope="col" className="px-4 py-3.5">WhatsApp consent</th>
                    <th scope="col" className="px-4 py-3.5">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {workers.map((worker) => (
                    <tr key={worker.id} className="align-top hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]">
                      <td className="px-4 py-4">
                        <p className="font-medium text-ink">{worker.name}</p>
                        <p className="mt-1 text-muted">{worker.phone_number}</p>
                        {worker.email && (
                          <p className="mt-1 break-all text-muted">{worker.email}</p>
                        )}
                      </td>
                      <td className="px-4 py-4 text-body">
                        {departmentNames.get(worker.department_id) ||
                          "Unavailable in authorized department list"}
                      </td>
                      <td className="px-4 py-4">
                        <ActiveStatus isActive={worker.is_active} />
                      </td>
                      <td className="px-4 py-4">
                        <WorkerConsentDetails worker={worker} />
                      </td>
                      <td className="px-4 py-4">
                        <WorkerActions
                          worker={worker}
                          onEdit={(record) => setDialog({ type: "edit", worker: record })}
                          onConsent={(record) =>
                            setDialog({
                              type: "consent",
                              worker: record,
                              grantConsent: !record.whatsapp_notification_consent,
                            })
                          }
                          onStatus={(record) =>
                            setDialog({
                              type: "status",
                              worker: record,
                              nextIsActive: !record.is_active,
                            })
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              pageCount={pageCount}
              total={total}
              disabled={loading}
              onPageChange={setPage}
            />
          </>
        )}
      </section>

      <WorkerManagementDialog
        dialog={dialog}
        departments={departments}
        isSuperAdmin={isSuperAdmin}
        onClose={() => setDialog(null)}
        onSubmit={submitDialog}
        onSaved={showSuccess}
        onUnauthorized={logout}
      />
    </div>
  );
}

function ActiveStatus({ isActive }) {
  return (
    <span
      className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${
        isActive
          ? "bg-green-100 text-green-800 dark:bg-green-950/50 dark:text-green-200"
          : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200"
      }`}
    >
      {isActive ? "Active" : "Inactive"}
    </span>
  );
}

function ErrorBanner({ message, onRetry }) {
  return (
    <div
      role="alert"
      className="flex flex-col gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200 sm:flex-row sm:items-center sm:justify-between"
    >
      <span className="flex items-center gap-2">
        <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
        {message}
      </span>
      <button
        type="button"
        onClick={onRetry}
        className="self-start rounded-lg border border-red-300 px-3 py-1.5 text-xs font-semibold hover:bg-red-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-700 sm:self-auto"
      >
        Retry
      </button>
    </div>
  );
}

function Pagination({ page, pageCount, total, disabled, onPageChange }) {
  return (
    <div className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between">
      <p>
        {total} Worker{total === 1 ? "" : "s"} · Page {page} of {pageCount}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          aria-label="Previous Worker page"
          disabled={disabled || page <= 1}
          onClick={() => onPageChange(page - 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-line px-3 py-2 text-sm font-medium text-body disabled:cursor-not-allowed disabled:opacity-50"
        >
          <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          Previous
        </button>
        <button
          type="button"
          aria-label="Next Worker page"
          disabled={disabled || page >= pageCount}
          onClick={() => onPageChange(page + 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-line px-3 py-2 text-sm font-medium text-body disabled:cursor-not-allowed disabled:opacity-50"
        >
          Next
          <ChevronRight className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
