import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Clock3,
  MapPin,
  RefreshCw,
} from "lucide-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useWorkerAuth } from "./WorkerAuthContext";
import {
  acceptWorkerAssignment,
  completeWorkerAssignment,
  fetchWorkerAssignment,
  getWorkerApiErrorMessage,
  reportWorkerAssignmentIssue,
  startWorkerAssignment,
} from "./workerApi";
import WorkerStatusBadge from "./WorkerStatusBadge";
import { formatWorkerDate, getAssignmentStatusLabel } from "./workerStatus";

const MAX_ATTACHMENT_SIZE_BYTES = 10 * 1024 * 1024;
const ACCEPTED_ATTACHMENT_MIME_TYPES = new Set([
  "application/pdf",
  "image/jpeg",
  "image/png",
  "image/webp",
]);
const ATTACHMENT_MIME_TYPE_BY_EXTENSION = {
  ".pdf": "application/pdf",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".png": "image/png",
  ".webp": "image/webp",
};

const ACTIONS = {
  ACCEPTED: {
    label: "Accept assignment",
    success: "Assignment accepted.",
    run: acceptWorkerAssignment,
  },
  IN_PROGRESS: {
    label: "Start work",
    success: "Work started.",
    run: startWorkerAssignment,
  },
  WORK_COMPLETED: {
    label: "Submit work for review",
    success: "Work was submitted for review. Complaint status has not changed.",
    run: completeWorkerAssignment,
  },
};

function LifecycleItem({ label, date }) {
  return (
    <li className="flex items-start justify-between gap-4 py-3">
      <span className="flex items-center gap-2 text-sm text-body">
        <Clock3 className="h-4 w-4 text-muted" aria-hidden="true" />
        {label}
      </span>
      <time className="text-right text-sm text-muted">
        {formatWorkerDate(date)}
      </time>
    </li>
  );
}

function AssignmentDetailSkeleton() {
  return (
    <div className="animate-pulse space-y-4 rounded-2xl border border-line bg-white p-6 dark:bg-[#111B21]">
      <div className="h-6 w-32 rounded-full bg-slate-200" />
      <div className="h-7 w-4/5 rounded bg-slate-200" />
      <div className="h-4 w-3/5 rounded bg-slate-100" />
      <div className="h-28 rounded-xl bg-slate-100" />
    </div>
  );
}

function formatAttachmentSize(size) {
  if (size >= 1024 * 1024) {
    return `${(size / (1024 * 1024)).toFixed(2)} MB`;
  }
  return `${(size / 1024).toFixed(1)} KB`;
}

export default function WorkerAssignmentDetailPage() {
  const { assignmentId } = useParams();
  const navigate = useNavigate();
  const { logout } = useWorkerAuth();
  const [assignment, setAssignment] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const [success, setSuccess] = useState("");
  const [showCompleteConfirmation, setShowCompleteConfirmation] =
    useState(false);
  const [showIssueForm, setShowIssueForm] = useState(false);
  const [issueDescription, setIssueDescription] = useState("");
  const [issueError, setIssueError] = useState("");
  const [completeComments, setCompleteComments] = useState("");
  const [completeError, setCompleteError] = useState("");
  const [actionAttachments, setActionAttachments] = useState([]);
  const [actionAttachmentError, setActionAttachmentError] = useState("");
  const [requestNumber, setRequestNumber] = useState(0);
  const submissionLock = useRef(false);

  const loadAssignment = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await fetchWorkerAssignment(assignmentId);
      setAssignment(response);
    } catch (requestError) {
      if (requestError.status === 401) {
        logout("Your Worker session expired. Sign in again.");
        navigate("/worker/login", { replace: true });
        return;
      }
      setError(
        getWorkerApiErrorMessage(
          requestError,
          "Unable to load this assignment. Try again."
        )
      );
    } finally {
      setLoading(false);
    }
  }, [assignmentId, logout, navigate, requestNumber]);

  useEffect(() => {
    loadAssignment();
  }, [loadAssignment]);

  async function runAction(actionKey, action) {
    if (submissionLock.current || !assignment) return;
    submissionLock.current = true;
    setBusyAction(actionKey);
    setError("");
    setSuccess("");
    try {
      const updated = await action(assignment.id);
      if (updated) setAssignment(updated);
      else await loadAssignment();
      setSuccess(ACTIONS[actionKey]?.success || "Issue reported.");
      setShowCompleteConfirmation(false);
      setShowIssueForm(false);
      setIssueDescription("");
      setIssueError("");
      setCompleteComments("");
      setCompleteError("");
      setActionAttachments([]);
      setActionAttachmentError("");
    } catch (actionError) {
      if (actionError.status === 401) {
        logout("Your Worker session expired. Sign in again.");
        navigate("/worker/login", { replace: true });
      } else {
        setError(
          getWorkerApiErrorMessage(
            actionError,
            "This action could not be completed. Refresh and try again."
          )
        );
      }
    } finally {
      submissionLock.current = false;
      setBusyAction("");
    }
  }

  function submitIssue(event) {
    event.preventDefault();
    const trimmed = issueDescription.trim();
    if (!trimmed && actionAttachments.length === 0) {
      setIssueError(
        "Enter an issue description or attach supporting evidence."
      );
      return;
    }
    if (trimmed.length > 500) {
      setIssueError("Issue descriptions must be 500 characters or fewer.");
      return;
    }
    setIssueError("");
    runAction("ISSUE_REPORTED", (id) =>
      reportWorkerAssignmentIssue(id, trimmed, actionAttachments)
    );
  }

  function selectActionAttachments(event) {
    const files = Array.from(event.currentTarget.files || []);
    setActionAttachmentError("");
    const validFiles = [];
    for (const file of files) {
      if (file.size === 0) {
        setActionAttachmentError("Choose non-empty files only.");
        return;
      }
      if (file.size > MAX_ATTACHMENT_SIZE_BYTES) {
        setActionAttachmentError("Files must be 10 MB or smaller.");
        return;
      }
      const extension = file.name.match(/\.[^.]+$/)?.[0].toLowerCase();
      const expectedMimeType = ATTACHMENT_MIME_TYPE_BY_EXTENSION[extension];
      const mimeType = String(file.type || "").trim().toLowerCase();
      if (
        !expectedMimeType ||
        (mimeType &&
          (!ACCEPTED_ATTACHMENT_MIME_TYPES.has(mimeType) ||
            mimeType !== expectedMimeType))
      ) {
        setActionAttachmentError(
          "Choose PDF, JPEG, PNG, or WebP files only."
        );
        return;
      }
      validFiles.push(file);
    }
    setActionAttachments(validFiles);
  }

  function submitComplete(event) {
    event.preventDefault();
    const trimmed = completeComments.trim();
    if (!trimmed && actionAttachments.length === 0) {
      setCompleteError(
        "Enter completion comments or attach supporting evidence."
      );
      return;
    }
    if (trimmed.length > 500) {
      setCompleteError("Completion comments must be 500 characters or fewer.");
      return;
    }
    setCompleteError("");
    runAction("WORK_COMPLETED", (id) =>
      completeWorkerAssignment(id, trimmed, actionAttachments)
    );
  }

  function cancelComplete() {
    if (submissionLock.current) return;
    setShowCompleteConfirmation(false);
    setCompleteComments("");
    setCompleteError("");
    setActionAttachments([]);
    setActionAttachmentError("");
  }

  function cancelIssue() {
    if (submissionLock.current) return;
    setShowIssueForm(false);
    setIssueDescription("");
    setIssueError("");
    setActionAttachments([]);
    setActionAttachmentError("");
  }

  function retry() {
    setRequestNumber((number) => number + 1);
  }

  const currentStatus = assignment?.status;
  const primaryAction =
    currentStatus === "ASSIGNED"
      ? "ACCEPTED"
      : currentStatus === "ACCEPTED"
        ? "IN_PROGRESS"
        : currentStatus === "NEEDS_REWORK"
          ? "IN_PROGRESS"
        : currentStatus === "IN_PROGRESS"
          ? "WORK_COMPLETED"
          : null;
  const canReportIssue =
    assignment?.is_current &&
    ["ASSIGNED", "ACCEPTED", "IN_PROGRESS"].includes(currentStatus);
  const reworkReason =
    typeof assignment?.rework_reason === "string"
      ? assignment.rework_reason.trim()
      : "";
  const hasReworkInstructions = reworkReason.length > 0;

  return (
    <section>
      <Link
        to="/worker/assignments"
        className="mb-5 inline-flex min-h-11 items-center gap-2 rounded-lg pr-3 text-sm font-semibold text-muted hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden="true" />
        Back to assignments
      </Link>

      {loading ? (
        <AssignmentDetailSkeleton />
      ) : error && !assignment ? (
        <div
          role="alert"
          className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-800"
        >
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
            <div className="flex-1">
              <p className="text-sm">{error}</p>
              <button
                type="button"
                onClick={retry}
                className="mt-3 inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold hover:bg-red-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-red-500"
              >
                <RefreshCw className="h-4 w-4" aria-hidden="true" />
                Retry
              </button>
            </div>
          </div>
        </div>
      ) : assignment ? (
        <>
          {error && (
            <p role="alert" className="mb-4 rounded-xl bg-red-50 p-3 text-sm text-red-800">
              {error}
            </p>
          )}
          {success && (
            <p
              role="status"
              className="mb-4 flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              {success}
            </p>
          )}

          <article className="overflow-hidden rounded-2xl border border-line bg-white shadow-sm dark:bg-[#111B21]">
            <div className="border-b border-line p-5 sm:p-7">
              <div className="flex flex-wrap items-center gap-2">
                <WorkerStatusBadge status={assignment.status} />
                {!assignment.is_current && (
                  <span className="rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-600">
                    Historical assignment
                  </span>
                )}
              </div>
              <h1 className="mt-4 text-xl font-bold leading-7 text-ink sm:text-2xl">
                Complaint details
              </h1>
              <p className="mt-2 break-all text-xs text-muted">
                Complaint {assignment.complaint_id} — Assignment {assignment.id}
              </p>
              <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-body sm:text-base">
                {assignment.complaint_description}
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <span className="rounded-lg bg-wa-tint px-3 py-1.5 text-sm font-semibold text-wa-teal-dark">
                  {assignment.complaint_category || "Uncategorized"}
                </span>
                <span className="rounded-lg bg-slate-100 px-3 py-1.5 text-sm font-medium text-body">
                  {assignment.department_name}
                </span>
              </div>
              {(assignment.location_name || assignment.location_address) && (
                <p className="mt-4 flex items-start gap-2 text-sm leading-6 text-body">
                  <MapPin className="mt-1 h-4 w-4 shrink-0 text-muted" aria-hidden="true" />
                  <span>
                    {assignment.location_name}
                    {assignment.location_name && assignment.location_address
                      ? " — "
                      : ""}
                    {assignment.location_address}
                  </span>
                </p>
              )}
            </div>

            {hasReworkInstructions && (
              <aside
                aria-labelledby="rework-instructions-title"
                className={`border-b p-5 sm:p-7 ${
                  currentStatus === "NEEDS_REWORK"
                    ? "border-orange-300 bg-orange-50 text-orange-950 dark:border-orange-800 dark:bg-orange-950/30 dark:text-orange-100"
                    : "border-amber-200 bg-amber-50/70 text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-100"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <h2
                    id="rework-instructions-title"
                    className="text-sm font-bold"
                  >
                    {currentStatus === "NEEDS_REWORK"
                      ? "Action required: rework instructions"
                      : "Rework instructions"}
                  </h2>
                  {assignment.rework_requested_at && (
                    <p className="text-xs">
                      Requested {formatWorkerDate(assignment.rework_requested_at)}
                    </p>
                  )}
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-6">
                  {reworkReason}
                </p>
              </aside>
            )}

            <div className="grid gap-0 border-b border-line sm:grid-cols-2 sm:divide-x sm:divide-line">
              <div className="p-5 sm:p-7">
                <h2 className="text-sm font-bold text-ink">Complaint status</h2>
                <p className="mt-2 text-sm text-body">
                  {getAssignmentStatusLabel(assignment.complaint_status)}
                </p>
                <p className="mt-2 text-xs leading-5 text-muted">
                  Assignment progress and complaint review are tracked
                  separately.
                </p>
              </div>
              <div className="border-t border-line p-5 sm:border-t-0 sm:p-7">
                <h2 className="text-sm font-bold text-ink">Assignment</h2>
                <p className="mt-2 text-sm text-body">
                  Assigned {formatWorkerDate(assignment.assigned_at)}
                </p>
                <p className="mt-1 text-xs text-muted">
                  Updated {formatWorkerDate(assignment.updated_at)}
                </p>
              </div>
            </div>

            <div className="p-5 sm:p-7">
              <h2 className="text-sm font-bold text-ink">Progress history</h2>
              <ul className="mt-2 divide-y divide-line">
                <LifecycleItem label="Assigned" date={assignment.assigned_at} />
                <LifecycleItem label="Accepted" date={assignment.accepted_at} />
                <LifecycleItem label="Work started" date={assignment.started_at} />
                <LifecycleItem
                  label="Work submitted"
                  date={assignment.completed_at}
                />
                <LifecycleItem
                  label="Issue reported"
                  date={assignment.issue_reported_at}
                />
              </ul>
            </div>

            {Array.isArray(assignment.action_events) &&
              assignment.action_events.length > 0 && (
                <div className="border-t border-line p-5 sm:p-7">
                  <h2 className="text-sm font-bold text-ink">Submission evidence</h2>
                  <div className="mt-3 space-y-3">
                    {assignment.action_events.map((event) => (
                      <div
                        key={event.id}
                        className="rounded-lg border border-line p-3"
                      >
                        <p className="text-sm font-semibold text-ink">
                          {event.action_type === "WORK_COMPLETED"
                            ? "Work submission"
                            : "Issue report"}
                        </p>
                        {event.comments && (
                          <p className="mt-2 whitespace-pre-wrap text-sm text-body">
                            {event.comments}
                          </p>
                        )}
                        {event.attachments?.length > 0 && (
                          <p className="mt-2 text-xs text-muted">
                            {event.attachments.length} attachment(s)
                          </p>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

            {assignment.issue_description && (
              <div className="border-t border-line bg-rose-50/70 p-5 sm:p-7">
                <h2 className="text-sm font-bold text-rose-900">
                  Reported issue
                </h2>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-rose-900">
                  {assignment.issue_description}
                </p>
              </div>
            )}

            {assignment.is_current && (primaryAction || canReportIssue) && (
              <div className="border-t border-line bg-slate-50 p-5 dark:bg-[#182229] sm:p-7">
                <h2 className="text-sm font-bold text-ink">Next step</h2>
                <div className="mt-3 flex flex-col gap-3 sm:flex-row">
                  {primaryAction && (
                    <button
                      type="button"
                      disabled={Boolean(busyAction)}
                      onClick={() => {
                        if (primaryAction === "WORK_COMPLETED") {
                          setShowCompleteConfirmation(true);
                        } else {
                          runAction(
                            primaryAction,
                            ACTIONS[primaryAction].run
                          );
                        }
                      }}
                      className="min-h-12 flex-1 rounded-xl bg-wa-teal px-5 text-sm font-semibold text-white hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:opacity-55"
                    >
                      {busyAction === primaryAction
                        ? "Updating..."
                        : currentStatus === "NEEDS_REWORK"
                          ? "Resume work"
                          : ACTIONS[primaryAction].label}
                    </button>
                  )}
                  {canReportIssue && (
                    <button
                      type="button"
                      disabled={Boolean(busyAction)}
                      onClick={() => setShowIssueForm((shown) => !shown)}
                      className="min-h-12 flex-1 rounded-xl border border-rose-300 bg-white px-5 text-sm font-semibold text-rose-800 hover:bg-rose-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-500 disabled:opacity-55 dark:bg-[#111B21]"
                    >
                      Report an issue
                    </button>
                  )}
                </div>

              </div>
            )}
          </article>
        </>
      ) : null}

      {showCompleteConfirmation && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 p-3 sm:items-center"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !busyAction) {
              cancelComplete();
            }
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="complete-confirmation-title"
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl dark:bg-[#111B21] sm:p-6"
          >
            <h2
              id="complete-confirmation-title"
              className="text-lg font-bold text-ink"
            >
              Submit work for review?
            </h2>
            <p className="mt-2 text-sm leading-6 text-muted">
              Describe the work completed and attach supporting photos or documents.
            </p>
            <form onSubmit={submitComplete} className="mt-4 space-y-4">
              <label className="block text-sm font-semibold text-ink">
                Completion comments
                <textarea
                  aria-label="Completion comments"
                  maxLength={500}
                  value={completeComments}
                  onInput={(event) => {
                    setCompleteComments(event.target.value);
                    setCompleteError("");
                  }}
                  className="mt-2 min-h-28 w-full resize-y rounded-xl border border-line bg-white p-3 text-sm leading-6 text-ink outline-none focus:border-wa-teal focus:ring-2 focus:ring-wa-green/20 dark:bg-[#182229]"
                />
              </label>
              <label className="block text-sm font-semibold text-ink">
                Supporting attachments
                <input
                  type="file"
                  multiple
                  accept=".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp"
                  onChange={selectActionAttachments}
                  className="mt-2 block w-full rounded-lg border border-line bg-white p-2 text-sm text-body file:mr-3 file:rounded-md file:border-0 file:bg-wa-tint file:px-3 file:py-2 file:text-sm file:font-semibold file:text-wa-teal-dark"
                />
              </label>
              {actionAttachments.length > 0 && (
                <p className="text-xs text-muted">
                  {actionAttachments.length} file(s) selected
                </p>
              )}
              {(completeError || actionAttachmentError) && (
                <p role="alert" className="text-sm text-red-700">
                  {completeError || actionAttachmentError}
                </p>
              )}
              <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={cancelComplete}
                  className="min-h-11 rounded-lg border border-line px-4 text-sm font-semibold text-body hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={Boolean(busyAction)}
                  className="min-h-11 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark disabled:opacity-55"
                >
                  {busyAction ? "Submitting..." : "Submit Work for Review"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
      {showIssueForm && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 p-3 sm:items-center"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !busyAction) {
              cancelIssue();
            }
          }}
        >
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="issue-confirmation-title"
            className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl dark:bg-[#111B21] sm:p-6"
          >
            <h2
              id="issue-confirmation-title"
              className="text-lg font-bold text-ink"
            >
              Report an Issue
            </h2>
            <p className="mt-2 text-sm leading-6 text-muted">
              Explain the problem and attach relevant photos or documents.
            </p>
            <form onSubmit={submitIssue} className="mt-4 space-y-4">
              <label className="block text-sm font-semibold text-ink">
                Issue description
                <textarea
                  aria-label="Issue description"
                  maxLength={500}
                  value={issueDescription}
                  onInput={(event) => {
                    setIssueDescription(event.target.value);
                    setIssueError("");
                  }}
                  className="mt-2 min-h-28 w-full resize-y rounded-xl border border-line bg-white p-3 text-sm leading-6 text-ink outline-none focus:border-wa-teal focus:ring-2 focus:ring-wa-green/20 dark:bg-[#182229]"
                />
              </label>
              <label className="block text-sm font-semibold text-ink">
                Supporting attachments
                <input
                  type="file"
                  multiple
                  accept=".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp"
                  onChange={selectActionAttachments}
                  className="mt-2 block w-full rounded-lg border border-line bg-white p-2 text-sm text-body file:mr-3 file:rounded-md file:border-0 file:bg-wa-tint file:px-3 file:py-2 file:text-sm file:font-semibold file:text-wa-teal-dark"
                />
              </label>
              {actionAttachments.length > 0 && (
                <p className="text-xs text-muted">
                  {actionAttachments.length} file(s) selected
                </p>
              )}
              {(issueError || actionAttachmentError) && (
                <p role="alert" className="text-sm text-red-700">
                  {issueError || actionAttachmentError}
                </p>
              )}
              <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={Boolean(busyAction)}
                  onClick={cancelIssue}
                  className="min-h-11 rounded-lg border border-line px-4 text-sm font-semibold text-body hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={Boolean(busyAction)}
                  className="min-h-11 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark disabled:opacity-55"
                >
                  {busyAction === "ISSUE_REPORTED"
                    ? "Submitting..."
                    : "Report Issue"}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </section>
  );
}
