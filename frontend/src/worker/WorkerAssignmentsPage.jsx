import { useCallback, useEffect, useState } from "react";
import { AlertCircle, ChevronLeft, ChevronRight, MapPin, RefreshCw } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { useWorkerAuth } from "./WorkerAuthContext";
import {
  fetchWorkerAssignments,
  getWorkerApiErrorMessage,
} from "./workerApi";
import WorkerStatusBadge from "./WorkerStatusBadge";
import { formatWorkerDate, getAssignmentStatusLabel } from "./workerStatus";

const PAGE_SIZE = 20;
const STATUS_FILTERS = [
  ["", "All statuses"],
  ["ASSIGNED", "Assigned"],
  ["ACCEPTED", "Accepted"],
  ["IN_PROGRESS", "In Progress"],
  ["WORK_COMPLETED", "Work Completed"],
  ["ISSUE_REPORTED", "Issue Reported"],
  ["NEEDS_REWORK", "Needs Rework"],
];
const SCOPE_FILTERS = [
  ["current", "Current"],
  ["history", "History"],
  ["all", "All"],
];

function AssignmentCard({ assignment }) {
  return (
    <Link
      to={`/worker/assignments/${encodeURIComponent(assignment.id)}`}
      className="block rounded-2xl border border-line bg-white p-4 shadow-sm transition hover:border-wa-teal/40 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#111B21] sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="mb-2 flex flex-wrap items-center gap-2">
            <WorkerStatusBadge status={assignment.status} />
            {!assignment.is_current && (
              <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600">
                Historical
              </span>
            )}
          </div>
          <h2 className="line-clamp-2 text-base font-semibold leading-6 text-ink">
            {assignment.complaint_description}
          </h2>
        </div>
        <span className="shrink-0 text-xs text-muted">
          {formatWorkerDate(assignment.assigned_at)}
        </span>
      </div>

      <div className="mt-4 flex flex-wrap gap-x-4 gap-y-2 text-sm text-body">
        <span>
          {assignment.complaint_category || "Uncategorized"}
        </span>
        <span>{assignment.department_name}</span>
      </div>
      <p className="mt-2 break-all text-xs text-muted">
        Assignment {assignment.id} — Complaint {assignment.complaint_id}
      </p>
      {assignment.location_name && (
        <p className="mt-3 flex items-start gap-2 text-sm text-muted">
          <MapPin className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {assignment.location_name}
            {assignment.location_address
              ? ` — ${assignment.location_address}`
              : ""}
          </span>
        </p>
      )}
      <p className="mt-3 text-xs text-muted">
        Complaint status:{" "}
        <span className="font-medium text-body">
          {getAssignmentStatusLabel(assignment.complaint_status)}
        </span>
      </p>
    </Link>
  );
}

function AssignmentSkeleton() {
  return (
    <div
      aria-label="Loading assignments"
      className="animate-pulse rounded-2xl border border-line bg-white p-5 dark:bg-[#111B21]"
    >
      <div className="h-6 w-28 rounded-full bg-slate-200" />
      <div className="mt-4 h-5 w-4/5 rounded bg-slate-200" />
      <div className="mt-3 h-4 w-2/5 rounded bg-slate-100" />
    </div>
  );
}

export default function WorkerAssignmentsPage() {
  const navigate = useNavigate();
  const { logout } = useWorkerAuth();
  const [scope, setScope] = useState("current");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [requestNumber, setRequestNumber] = useState(0);

  const loadAssignments = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await fetchWorkerAssignments({
        page,
        pageSize: PAGE_SIZE,
        status: status || undefined,
        isCurrent:
          scope === "current" ? true : scope === "history" ? false : undefined,
      });
      setResult(response);
    } catch (requestError) {
      if (requestError.status === 401) {
        logout("Your Worker session expired. Sign in again.");
        navigate("/worker/login", { replace: true });
        return;
      }
      setError(
        getWorkerApiErrorMessage(
          requestError,
          "Unable to load your assignments. Try again."
        )
      );
    } finally {
      setLoading(false);
    }
  }, [logout, navigate, page, requestNumber, scope, status]);

  useEffect(() => {
    loadAssignments();
  }, [loadAssignments]);

  const totalPages = result
    ? Math.max(1, Math.ceil(result.total / result.page_size))
    : 1;

  function retry() {
    setRequestNumber((number) => number + 1);
  }

  function changeScope(nextScope) {
    setScope(nextScope);
    setPage(1);
  }

  function changeStatus(event) {
    setStatus(event.target.value);
    setPage(1);
  }

  return (
    <section>
      <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-sm font-semibold text-wa-teal">Your work</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-ink sm:text-3xl">
            My assignments
          </h1>
          <p className="mt-2 text-sm text-muted">
            Review your active work and assignment history.
          </p>
        </div>
        <label className="block text-sm font-medium text-body">
          Filter by status
          <select
            aria-label="Filter by status"
            className="mt-1.5 min-h-11 w-full rounded-lg border border-line bg-white px-3 text-sm text-ink focus:border-wa-teal focus:outline-none focus:ring-2 focus:ring-wa-green/25 sm:w-52 dark:bg-[#111B21]"
            value={status}
            onChange={changeStatus}
          >
            {STATUS_FILTERS.map(([value, label]) => (
              <option key={value || "all"} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="mb-5 flex gap-2 overflow-x-auto rounded-xl bg-slate-100 p-1 dark:bg-[#182229]">
        {SCOPE_FILTERS.map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={scope === value}
            onClick={() => changeScope(value)}
            className={`min-h-10 shrink-0 rounded-lg px-4 text-sm font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal ${
              scope === value
                ? "bg-white text-wa-teal-dark shadow-sm dark:bg-[#26343D]"
                : "text-muted hover:text-ink"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800"
        >
          <span className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            {error}
          </span>
          <button
            type="button"
            onClick={retry}
            className="inline-flex min-h-10 items-center gap-2 rounded-lg px-3 font-semibold hover:bg-red-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
            Retry
          </button>
        </div>
      )}

      {loading ? (
        <div className="grid gap-3">
          <AssignmentSkeleton />
          <AssignmentSkeleton />
        </div>
      ) : !error && result?.items?.length ? (
        <>
          <div className="mb-3 text-sm text-muted" role="status">
            {result.total} {result.total === 1 ? "assignment" : "assignments"}
            {scope !== "all" ? ` — ${scope}` : ""}
          </div>
          <div className="grid gap-3">
            {result.items.map((assignment) => (
              <AssignmentCard key={assignment.id} assignment={assignment} />
            ))}
          </div>
          <nav
            aria-label="Assignment pages"
            className="mt-6 flex items-center justify-between gap-3"
          >
            <button
              type="button"
              onClick={() => setPage((number) => Math.max(1, number - 1))}
              disabled={page <= 1}
              className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-line bg-white px-3 text-sm font-semibold text-body hover:bg-wa-tint disabled:opacity-45 dark:bg-[#111B21]"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              Previous
            </button>
            <span className="text-sm text-muted">
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              onClick={() =>
                setPage((number) => Math.min(totalPages, number + 1))
              }
              disabled={page >= totalPages}
              className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-line bg-white px-3 text-sm font-semibold text-body hover:bg-wa-tint disabled:opacity-45 dark:bg-[#111B21]"
            >
              Next
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </nav>
        </>
      ) : !error ? (
        <div className="rounded-2xl border border-dashed border-line bg-white px-5 py-12 text-center dark:bg-[#111B21]">
          <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-wa-tint text-wa-teal-dark">
            <RefreshCw className="h-5 w-5" aria-hidden="true" />
          </span>
          <h2 className="mt-4 text-base font-semibold text-ink">
            No assignments found
          </h2>
          <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted">
            Try changing the status or assignment type filters. New work will
            appear here when it is assigned to you.
          </p>
        </div>
      ) : null}
    </section>
  );
}
