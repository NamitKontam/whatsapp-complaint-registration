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
  uploadWorkerAssignmentAttachment,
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
  const [selectedAttachment, setSelectedAttachment] = useState(null);
  const [attachmentError, setAttachmentError] = useState("");
  const [attachmentSuccess, setAttachmentSuccess] = useState("");
  const [uploadingAttachment, setUploadingAttachment] = useState(false);
  const [requestNumber, setRequestNumber] = useState(0);
  const submissionLock = useRef(false);
  const attachmentSubmissionLock = useRef(false);
  const attachmentFileInput = useRef(null);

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
    if (!trimmed) {
      setIssueError("Enter a short description of the issue.");
      return;
    }
    if (trimmed.length > 500) {
      setIssueError("Issue descriptions must be 500 characters or fewer.");
      return;
    }
    setIssueError("");
    runAction("ISSUE_REPORTED", (id) =>
      reportWorkerAssignmentIssue(id, trimmed)
    );
  }

  function clearSelectedAttachment() {
    setSelectedAttachment(null);
    if (attachmentFileInput.current) {
      attachmentFileInput.current.value = "";
    }
  }

  function selectAttachment(event) {
    const file = event.currentTarget.files?.[0] || null;
    setAttachmentError("");
    setAttachmentSuccess("");
    if (!file) {
      setSelectedAttachment(null);
      return;
    }

    if (file.size === 0) {
      event.currentTarget.value = "";
      setSelectedAttachment(null);
      setAttachmentError("Choose a non-empty file.");
      return;
    }
    if (file.size > MAX_ATTACHMENT_SIZE_BYTES) {
      event.currentTarget.value = "";
      setSelectedAttachment(null);
      setAttachmentError("Files must be 10 MB or smaller.");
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
      event.currentTarget.value = "";
      setSelectedAttachment(null);
      setAttachmentError("Choose a PDF, JPEG, PNG, or WebP file.");
      return;
    }
    setSelectedAttachment(file);
  }

  async function submitAttachment(event) {
    event.preventDefault();
    if (
      !assignment ||
      !selectedAttachment ||
      !canUploadAttachments ||
      attachmentSubmissionLock.current
    ) {
      return;
    }

    attachmentSubmissionLock.current = true;
    setUploadingAttachment(true);
    setAttachmentError("");
    setAttachmentSuccess("");
    try {
      const response = await uploadWorkerAssignmentAttachment(
        assignment.id,
        selectedAttachment
      );
      setAttachmentSuccess(
        `${response?.original_filename || selectedAttachment.name} uploaded successfully.`
      );
      clearSelectedAttachment();
    } catch (uploadError) {
      if (uploadError.status === 401) {
        logout("Your Worker session expired. Sign in again.");
        navigate("/worker/login", { replace: true });
      } else {
        setAttachmentError(
          getWorkerApiErrorMessage(
            uploadError,
            "Unable to upload this attachment. Try again."
          )
        );
      }
    } finally {
      attachmentSubmissionLock.current = false;
      setUploadingAttachment(false);
    }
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
  const canUploadAttachments = ["ACCEPTED", "IN_PROGRESS"].includes(
    currentStatus
  );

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

            <section
              aria-labelledby="assignment-attachments-title"
              className="border-t border-line p-5 sm:p-7"
            >
              <h2
                id="assignment-attachments-title"
                className="text-sm font-bold text-ink"
              >
                Attachments
              </h2>
              <p className="mt-2 text-sm leading-6 text-muted">
                Upload one PDF, JPEG, PNG, or WebP file up to 10 MB.
              </p>
              {canUploadAttachments ? (
                <form onSubmit={submitAttachment} className="mt-4">
                  <label
                    htmlFor="worker-assignment-attachment"
                    className="block text-sm font-semibold text-ink"
                  >
                    Select a file
                  </label>
                  <input
                    ref={attachmentFileInput}
                    id="worker-assignment-attachment"
                    type="file"
                    accept=".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp"
                    disabled={uploadingAttachment || Boolean(busyAction)}
                    onChange={selectAttachment}
                    className="mt-2 block w-full rounded-lg border border-line bg-white p-2 text-sm text-body file:mr-3 file:rounded-md file:border-0 file:bg-wa-tint file:px-3 file:py-2 file:text-sm file:font-semibold file:text-wa-teal-dark disabled:opacity-55 dark:bg-[#182229]"
                  />
                  {selectedAttachment && (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-[#182229]">
                      <p className="min-w-0 break-all text-body">
                        <span className="font-medium">
                          {selectedAttachment.name}
                        </span>
                        <span className="ml-2 text-muted">
                          {formatAttachmentSize(selectedAttachment.size)}
                        </span>
                      </p>
                      <button
                        type="button"
                        disabled={uploadingAttachment}
                        onClick={clearSelectedAttachment}
                        className="min-h-10 rounded-lg px-3 text-sm font-semibold text-muted hover:bg-slate-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-55 dark:hover:bg-[#26343D]"
                      >
                        Remove
                      </button>
                    </div>
                  )}
                  {attachmentError && (
                    <p role="alert" className="mt-3 text-sm text-red-700">
                      {attachmentError}
                    </p>
                  )}
                  {attachmentSuccess && (
                    <p role="status" className="mt-3 text-sm text-emerald-800">
                      {attachmentSuccess}
                    </p>
                  )}
                  <button
                    type="submit"
                    disabled={
                      !selectedAttachment ||
                      uploadingAttachment ||
                      Boolean(busyAction)
                    }
                    className="mt-4 min-h-11 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-55"
                  >
                    {uploadingAttachment ? "Uploading..." : "Upload attachment"}
                  </button>
                </form>
              ) : (
                <p className="mt-3 text-sm text-muted">
                  Uploads are available when the assignment is Accepted or In
                  Progress.
                </p>
              )}
            </section>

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

                {showIssueForm && (
                  <form
                    onSubmit={submitIssue}
                    className="mt-4 rounded-xl border border-line bg-white p-4 dark:bg-[#111B21]"
                  >
                    <label className="block text-sm font-semibold text-ink">
                      What is the issue?
                      <textarea
                        aria-label="Issue description"
                        className="mt-2 min-h-28 w-full resize-y rounded-xl border border-line bg-white p-3 text-sm leading-6 text-ink outline-none focus:border-wa-teal focus:ring-2 focus:ring-wa-green/20 dark:bg-[#182229]"
                        maxLength={500}
                        value={issueDescription}
                        onInput={(event) => {
                          setIssueDescription(event.target.value);
                          setIssueError("");
                        }}
                      />
                    </label>
                    <div className="mt-1 flex items-center justify-between gap-3 text-xs">
                      {issueError ? (
                        <span className="text-red-700" role="alert">
                          {issueError}
                        </span>
                      ) : (
                        <span className="text-muted">
                          Keep it brief and avoid including sensitive personal
                          information.
                        </span>
                      )}
                      <span className="shrink-0 text-muted">
                        {issueDescription.length}/500
                      </span>
                    </div>
                    <div className="mt-3 flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setShowIssueForm(false);
                          setIssueError("");
                        }}
                        className="min-h-10 rounded-lg px-3 text-sm font-semibold text-muted hover:bg-slate-100"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={Boolean(busyAction)}
                        className="min-h-10 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark disabled:opacity-55"
                      >
                        {busyAction === "ISSUE_REPORTED"
                          ? "Submitting..."
                          : "Submit issue"}
                      </button>
                    </div>
                  </form>
                )}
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
              setShowCompleteConfirmation(false);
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
              This records that your work is complete and sends it for review.
              It does not mark the complaint as resolved.
            </p>
            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() => setShowCompleteConfirmation(false)}
                className="min-h-11 rounded-lg border border-line px-4 text-sm font-semibold text-body hover:bg-slate-50"
              >
                Keep working
              </button>
              <button
                type="button"
                disabled={Boolean(busyAction)}
                onClick={() =>
                  runAction(
                    "WORK_COMPLETED",
                    ACTIONS.WORK_COMPLETED.run
                  )
                }
                className="min-h-11 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark disabled:opacity-55"
              >
                {busyAction ? "Submitting..." : "Submit for review"}
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
