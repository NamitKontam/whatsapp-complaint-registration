import { useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  LoaderCircle,
  UserRoundPlus,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import {
  assignWorkerToComplaint,
  downloadComplaintWorkerAssignmentAttachment,
  fetchComplaintWorkerAssignmentAttachments,
  fetchComplaintWorkerAssignments,
  fetchWorkers,
  requestWorkerAssignmentRework,
} from "../services/adminApi";
import {
  getWorkerAssignmentAvailability,
  getWorkerAssignmentStatusLabel,
  getWorkerManagementErrorMessage,
} from "../utils/workerManagement";

const WORKER_PAGE_SIZE = 100;

function formatTimestamp(value) {
  return value ? new Date(value).toLocaleString() : "—";
}

function formatFileSize(fileSizeBytes) {
  if (fileSizeBytes < 1024) return `${fileSizeBytes} B`;
  const units = ["KB", "MB", "GB"];
  let size = fileSizeBytes;
  let unitIndex = -1;
  do {
    size /= 1024;
    unitIndex += 1;
  } while (size >= 1024 && unitIndex < units.length - 1);
  return `${size.toFixed(size < 10 ? 1 : 0)} ${units[unitIndex]}`;
}

export function DepartmentAdminWorkerAssignmentPanel({
  complaint,
  readOnly = false,
}) {
  const { token, logout } = useAuth();
  const availability = getWorkerAssignmentAvailability(complaint);
  const assignmentLock = useRef(false);
  const activeViewRef = useRef(null);
  const [history, setHistory] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [workers, setWorkers] = useState([]);
  const [workerTotal, setWorkerTotal] = useState(0);
  const [workerPage, setWorkerPage] = useState(1);
  const [workerVersion, setWorkerVersion] = useState(0);
  const [workersLoading, setWorkersLoading] = useState(false);
  const [workersError, setWorkersError] = useState("");
  const [selectedWorkerId, setSelectedWorkerId] = useState("");
  const [pendingReassignment, setPendingReassignment] = useState(null);
  const [saving, setSaving] = useState(false);
  const [success, setSuccess] = useState("");
  const [actionError, setActionError] = useState("");
  const [historyVersion, setHistoryVersion] = useState(0);
  const currentAssignment = history.find((assignment) => assignment.is_current);
  const workerPageCount = Math.max(
    1,
    Math.ceil(workerTotal / WORKER_PAGE_SIZE)
  );

  useEffect(() => {
    const view = { complaintId: complaint.id, token };
    activeViewRef.current = view;
    setSaving(false);
    setActionError("");
    setSuccess("");
    setPendingReassignment(null);
    return () => {
      if (activeViewRef.current === view) activeViewRef.current = null;
    };
  }, [complaint.id, token]);

  useEffect(() => {
    let active = true;
    setHistoryLoading(true);
    setHistoryError("");
    setHistory([]);
    fetchComplaintWorkerAssignments(token, complaint.id)
      .then((response) => {
        if (active) setHistory(response.items);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setHistoryError(
          getWorkerManagementErrorMessage(
            requestError,
            "Unable to load Worker assignment history."
          )
        );
      })
      .finally(() => {
        if (active) setHistoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, [complaint.id, historyVersion, logout, token]);

  useEffect(() => {
    let active = true;
    setSelectedWorkerId("");
    setPendingReassignment(null);
    setWorkers([]);
    setWorkerTotal(0);
    if (readOnly || !availability.canAssign) {
      setWorkersLoading(false);
      setWorkersError("");
      return undefined;
    }

    setWorkersLoading(true);
    setWorkersError("");
    fetchWorkers(token, {
      page: workerPage,
      pageSize: WORKER_PAGE_SIZE,
      departmentId: complaint.department_id,
      isActive: true,
    })
      .then((response) => {
        if (!active) return;
        setWorkers(response.items);
        setWorkerTotal(response.total);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setWorkersError(
          getWorkerManagementErrorMessage(
            requestError,
            "Unable to load eligible Workers."
          )
        );
      })
      .finally(() => {
        if (active) setWorkersLoading(false);
      });

    return () => {
      active = false;
    };
  }, [
    availability.canAssign,
    complaint.department_id,
    complaint.id,
    logout,
    readOnly,
    token,
    workerPage,
    workerVersion,
  ]);

  useEffect(() => {
    if (workerPage > workerPageCount) setWorkerPage(workerPageCount);
  }, [workerPage, workerPageCount]);

  async function submitAssignment(workerId) {
    if (!workerId || assignmentLock.current) return;
    const view = activeViewRef.current;
    if (!view) return;
    assignmentLock.current = true;
    setSaving(true);
    setActionError("");
    setSuccess("");
    try {
      await assignWorkerToComplaint(token, complaint.id, workerId);
      if (activeViewRef.current !== view) return;
      setSelectedWorkerId("");
      setPendingReassignment(null);
      setSuccess(
        currentAssignment
          ? "Worker reassigned. Previous assignment history is preserved."
          : "Worker assigned."
      );
      setHistoryVersion((version) => version + 1);
      setWorkerPage(1);
    } catch (requestError) {
      if (activeViewRef.current !== view) return;
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        logout();
      }
      setActionError(
        getWorkerManagementErrorMessage(
          requestError,
          "Unable to assign this Worker."
        )
      );
    } finally {
      assignmentLock.current = false;
      if (activeViewRef.current === view) setSaving(false);
    }
  }

  async function requestRework(assignmentId) {
    if (assignmentLock.current) return;
    const view = activeViewRef.current;
    if (!view) return;
    assignmentLock.current = true;
    setSaving(true);
    setActionError("");
    setSuccess("");
    try {
      await requestWorkerAssignmentRework(
        token,
        complaint.id,
        assignmentId
      );
      if (activeViewRef.current !== view) return;
      setSuccess("Rework requested for the Worker.");
      setHistoryVersion((version) => version + 1);
    } catch (requestError) {
      if (activeViewRef.current !== view) return;
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        logout();
      }
      setActionError(
        getWorkerManagementErrorMessage(
          requestError,
          "Unable to request Worker rework."
        )
      );
    } finally {
      assignmentLock.current = false;
      if (activeViewRef.current === view) setSaving(false);
    }
  }

  function requestAssignment(event) {
    event.preventDefault();
    if (
      !availability.canAssign ||
      historyLoading ||
      historyError ||
      !selectedWorkerId ||
      assignmentLock.current
    ) {
      return;
    }
    if (currentAssignment && selectedWorkerId !== currentAssignment.worker_id) {
      const selectedWorker = workers.find(
        (worker) => worker.id === selectedWorkerId
      );
      setPendingReassignment(selectedWorker);
      return;
    }
    void submitAssignment(selectedWorkerId);
  }

  return (
    <section
      aria-labelledby="complaint-worker-assignments-title"
      className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h3
            id="complaint-worker-assignments-title"
            className="text-base font-semibold text-ink"
          >
            Worker assignment
          </h3>
          <p className="mt-1 text-sm text-muted">
            Assignment does not change the complaint status.
          </p>
        </div>
        {currentAssignment && (
          <span className="inline-flex w-fit rounded-full bg-wa-tint px-3 py-1 text-xs font-semibold text-wa-teal-dark dark:bg-white/10 dark:text-wa-green">
            Current: {currentAssignment.worker_name}
          </span>
        )}
      </div>

      {!readOnly && availability.canAssign && (
        <form
          className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end"
          onSubmit={requestAssignment}
        >
          <label className="min-w-0 flex-1">
            <span className="mb-1.5 block text-sm font-medium text-body">
              Active Worker in {complaint.department_name}
            </span>
            <select
              className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 disabled:opacity-60 dark:bg-[#182229]"
              value={selectedWorkerId}
              onChange={(event) => {
                setSelectedWorkerId(event.target.value);
                setPendingReassignment(null);
                setActionError("");
              }}
              disabled={
                historyLoading ||
                Boolean(historyError) ||
                workersLoading ||
                workers.length === 0 ||
                saving
              }
              required
            >
              <option value="">
                {workersLoading
                  ? "Loading eligible Workers..."
                  : workers.length
                    ? "Select a Worker"
                    : "No active Workers available"}
              </option>
              {workers.map((worker) => (
                <option
                  key={worker.id}
                  value={worker.id}
                  disabled={worker.id === currentAssignment?.worker_id}
                >
                  {worker.name} · {worker.phone_number}
                  {worker.id === currentAssignment?.worker_id
                    ? " (currently assigned)"
                    : ""}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={
              historyLoading ||
              Boolean(historyError) ||
              workersLoading ||
              !selectedWorkerId ||
              saving
            }
            className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
          >
            {saving ? (
              <LoaderCircle
                className="h-4 w-4 animate-spin"
                aria-hidden="true"
              />
            ) : (
              <UserRoundPlus className="h-4 w-4" aria-hidden="true" />
            )}
            {currentAssignment ? "Reassign Worker" : "Assign Worker"}
          </button>
        </form>
      )}
      {!readOnly && !availability.canAssign && (
        <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
          {availability.message}
        </p>
      )}

      {availability.canAssign && workerTotal > WORKER_PAGE_SIZE && (
        <div className="mt-3 flex items-center justify-between gap-3 text-xs text-muted">
          <span>
            Eligible Worker page {workerPage} of {workerPageCount}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              aria-label="Previous eligible Workers"
              disabled={workerPage <= 1 || workersLoading}
              onClick={() => setWorkerPage((page) => page - 1)}
              className="rounded border border-line p-1.5 disabled:opacity-50"
            >
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </button>
            <button
              type="button"
              aria-label="Next eligible Workers"
              disabled={workerPage >= workerPageCount || workersLoading}
              onClick={() => setWorkerPage((page) => page + 1)}
              className="rounded border border-line p-1.5 disabled:opacity-50"
            >
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>
      )}

      {workersError && (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-red-700 dark:text-red-300">
            {workersError}
          </p>
          <button
            type="button"
            onClick={() => setWorkerVersion((version) => version + 1)}
            className="rounded border border-line px-2.5 py-1 text-xs font-semibold text-body"
          >
            Retry eligible Workers
          </button>
        </div>
      )}
      {actionError && (
        <p role="alert" className="mt-3 text-sm text-red-700 dark:text-red-300">
          {actionError}
        </p>
      )}
      {success && (
        <p role="status" className="mt-3 text-sm text-green-800 dark:text-green-200">
          {success}
        </p>
      )}
      {pendingReassignment && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100"
        >
          <p>
            Reassign this complaint from {currentAssignment.worker_name} to{" "}
            {pendingReassignment.name}? The previous assignment will remain in
            history.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void submitAssignment(pendingReassignment.id)}
              disabled={saving}
              className="rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {saving ? "Reassigning..." : "Confirm reassignment"}
            </button>
            <button
              type="button"
              onClick={() => setPendingReassignment(null)}
              disabled={saving}
              className="rounded-lg border border-line px-3 py-2 text-sm font-medium text-body disabled:opacity-50"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      <div className="mt-5 border-t border-line pt-4">
        <h4 className="font-medium text-ink">Assignment history</h4>
        {historyLoading ? (
          <p role="status" className="mt-3 text-sm text-muted">
            Loading assignment history...
          </p>
        ) : historyError ? (
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              {historyError}
            </p>
            <button
              type="button"
              onClick={() => setHistoryVersion((version) => version + 1)}
              className="rounded border border-line px-2.5 py-1 text-xs font-semibold text-body"
            >
              Retry
            </button>
          </div>
        ) : history.length === 0 ? (
          <p className="mt-3 text-sm text-muted">
            No Worker assignments recorded.
          </p>
        ) : (
          <ol className="mt-3 space-y-3">
            {history.map((assignment) => (
              <li
                key={assignment.id}
                className="rounded-lg border border-line p-3"
              >
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <p className="font-medium text-ink">
                      {assignment.worker_name}
                      {assignment.is_current && (
                        <span className="ml-2 text-xs font-semibold text-wa-teal dark:text-wa-green">
                          Current
                        </span>
                      )}
                    </p>
                    <p className="mt-1 text-sm text-muted">
                      {assignment.worker_phone_number}
                    </p>
                    <p className="mt-1 text-xs text-muted">
                      Assigned by {assignment.assigned_by_admin_name} ·{" "}
                      {formatTimestamp(assignment.assigned_at)}
                    </p>
                  </div>
                  <span className="w-fit rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                    {getWorkerAssignmentStatusLabel(assignment.status)}
                  </span>
                </div>
                <dl className="mt-3 grid grid-cols-1 gap-2 text-xs text-muted sm:grid-cols-3">
                  <AssignmentTimestamp label="Accepted" value={assignment.accepted_at} />
                  <AssignmentTimestamp label="Started" value={assignment.started_at} />
                  <AssignmentTimestamp label="Completed" value={assignment.completed_at} />
                </dl>
                <WorkerIssueReport
                  assignment={assignment}
                  saving={saving}
                  readOnly={readOnly}
                  onRequestRework={() => requestRework(assignment.id)}
                />
                <WorkerAssignmentAttachments
                  complaintId={complaint.id}
                  assignment={assignment}
                  token={token}
                  logout={logout}
                />
              </li>
            ))}
          </ol>
        )}
      </div>
    </section>
  );
}

export function WorkerIssueReport({
  assignment,
  saving,
  readOnly = false,
  onRequestRework,
}) {
  if (!assignment.issue_description) return null;

  return (
    <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm text-rose-950 dark:border-rose-900/60 dark:bg-rose-950/20 dark:text-rose-100">
      <h5 className="font-semibold">Worker-reported issue</h5>
      {assignment.issue_reported_at && (
        <p className="mt-1 text-xs">
          Reported {formatTimestamp(assignment.issue_reported_at)}
        </p>
      )}
      <p className="mt-2 whitespace-pre-wrap">{assignment.issue_description}</p>
      {!readOnly &&
        assignment.is_current &&
        assignment.status === "ISSUE_REPORTED" && (
          <button
            type="button"
            onClick={onRequestRework}
            disabled={saving}
            className="mt-3 rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            {saving ? "Requesting rework..." : "Request rework"}
          </button>
        )}
    </div>
  );
}

function AssignmentTimestamp({ label, value }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className="mt-0.5 text-body">{formatTimestamp(value)}</dd>
    </div>
  );
}

export function WorkerAssignmentAttachments({
  complaintId,
  assignment,
  token,
  logout,
}) {
  const [requestVersion, setRequestVersion] = useState(0);
  const [attachmentState, setAttachmentState] = useState({
    status: "loading",
    items: [],
    error: "",
  });
  const [downloadingId, setDownloadingId] = useState("");
  const [downloadError, setDownloadError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setAttachmentState({ status: "loading", items: [], error: "" });
    setDownloadError("");

    fetchComplaintWorkerAssignmentAttachments(
      token,
      complaintId,
      assignment.id,
      { signal: controller.signal }
    )
      .then((items) => {
        if (!Array.isArray(items)) {
          throw new Error("Invalid Worker attachment response");
        }
        if (active) {
          setAttachmentState({ status: "loaded", items, error: "" });
        }
      })
      .catch((requestError) => {
        if (!active || controller.signal.aborted) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setAttachmentState({
          status: "error",
          items: [],
          error: getWorkerManagementErrorMessage(
            requestError,
            "Unable to load assignment attachments."
          ),
        });
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [assignment.id, complaintId, logout, requestVersion, token]);

  async function downloadAttachment(attachment) {
    setDownloadingId(attachment.id);
    setDownloadError("");
    try {
      const blob = await downloadComplaintWorkerAssignmentAttachment(
        token,
        complaintId,
        assignment.id,
        attachment.id
      );
      const objectUrl = URL.createObjectURL(blob);
      let link;
      try {
        link = document.createElement("a");
        link.href = objectUrl;
        link.download = attachment.original_filename;
        link.style.display = "none";
        document.body.appendChild(link);
        link.click();
      } finally {
        if (link) link.remove();
        window.setTimeout(() => URL.revokeObjectURL(objectUrl), 0);
      }
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        logout();
      }
      setDownloadError(
        getWorkerManagementErrorMessage(
          requestError,
          "Unable to download this attachment."
        )
      );
    } finally {
      setDownloadingId("");
    }
  }

  return (
    <section
      aria-label={`Attachments for ${assignment.worker_name}`}
      data-assignment-id={assignment.id}
      className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-900/40"
    >
      <h5 className="text-sm font-semibold text-ink">Attachments</h5>
      {attachmentState.status === "loading" ? (
        <p role="status" className="mt-2 text-sm text-muted">
          Loading attachments...
        </p>
      ) : attachmentState.status === "error" ? (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-red-700 dark:text-red-300">
            {attachmentState.error}
          </p>
          <button
            type="button"
            onClick={() => setRequestVersion((version) => version + 1)}
            className="rounded border border-line px-2.5 py-1 text-xs font-semibold text-body"
          >
            Retry attachments
          </button>
        </div>
      ) : attachmentState.items.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No attachments uploaded.</p>
      ) : (
        <ul className="mt-2 space-y-2">
          {attachmentState.items.map((attachment) => (
            <li
              key={attachment.id}
              className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <p className="break-all text-sm font-medium text-ink">
                  {attachment.original_filename}
                </p>
                <p className="mt-0.5 text-xs text-muted">
                  {formatFileSize(attachment.file_size_bytes)} · Uploaded{" "}
                  <time dateTime={attachment.created_at}>
                    {formatTimestamp(attachment.created_at)}
                  </time>
                </p>
              </div>
              <button
                type="button"
                aria-label={`Download ${attachment.original_filename}`}
                disabled={Boolean(downloadingId)}
                onClick={() => void downloadAttachment(attachment)}
                className="inline-flex w-fit items-center gap-2 rounded border border-line px-3 py-1.5 text-xs font-semibold text-body disabled:cursor-not-allowed disabled:opacity-50"
              >
                {downloadingId === attachment.id ? (
                  <LoaderCircle
                    className="h-3.5 w-3.5 animate-spin"
                    aria-hidden="true"
                  />
                ) : (
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {downloadingId === attachment.id
                  ? "Downloading..."
                  : "Download"}
              </button>
            </li>
          ))}
        </ul>
      )}
      {downloadError && (
        <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-300">
          {downloadError}
        </p>
      )}
    </section>
  );
}

export default function ComplaintWorkerAssignmentPanel(props) {
  const { admin } = useAuth();
  if (!["ADMIN", "SUPER_ADMIN"].includes(admin?.role)) return null;
  return (
    <DepartmentAdminWorkerAssignmentPanel
      {...props}
      readOnly={admin.role === "SUPER_ADMIN"}
    />
  );
}
