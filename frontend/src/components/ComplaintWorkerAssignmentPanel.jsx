import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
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
  const [reworkAssignment, setReworkAssignment] = useState(null);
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
    setReworkAssignment(null);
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
        const eligibleWorkers = response.items.filter(
          (worker) =>
            worker.is_active === true &&
            worker.department_id === complaint.department_id
        );
        setWorkers(eligibleWorkers);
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

  async function requestRework(assignmentId, reworkReason, workerId) {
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
        assignmentId,
        reworkReason,
        workerId
      );
      if (activeViewRef.current !== view) return;
      setSuccess("Rework requested for the Worker.");
      setReworkAssignment(null);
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
                <WorkerAssignmentHistoryTimeline
                  complaintId={complaint.id}
                  assignment={assignment}
                  token={token}
                  logout={logout}
                />
                <WorkerReworkAction
                  assignment={assignment}
                  saving={saving}
                  readOnly={readOnly}
                  onRequestRework={() => setReworkAssignment(assignment)}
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

      {reworkAssignment && (
        <RequestReworkDialog
          assignment={reworkAssignment}
          workers={workers}
          saving={saving}
          error={actionError}
          onCancel={() => setReworkAssignment(null)}
          onSubmit={(reworkReason, workerId) =>
            void requestRework(
              reworkAssignment.id,
              reworkReason,
              workerId
            )
          }
        />
      )}
    </section>
  );
}

function getValidTimestamp(value) {
  if (!value) return null;
  const timestamp = new Date(value).getTime();
  return Number.isFinite(timestamp) ? timestamp : null;
}

export function buildAssignmentHistoryTimeline(assignment) {
  const actionEvents = Array.isArray(assignment.action_events)
    ? assignment.action_events
    : [];
  const actionTypes = new Set(
    actionEvents
      .map((event) => event?.action_type)
      .filter(Boolean)
  );
  const entries = [];
  let originalIndex = 0;

  const milestones = [
    ["Accepted", assignment.accepted_at, "ACCEPTED"],
    ["Started", assignment.started_at, "IN_PROGRESS"],
    ["Completed", assignment.completed_at, "WORK_COMPLETED"],
  ];

  for (const [label, timestamp, actionType] of milestones) {
    if (timestamp && !actionTypes.has(actionType)) {
      entries.push({
        kind: "milestone",
        key: `milestone-${actionType}`,
        label,
        timestamp,
        originalIndex: originalIndex++,
      });
    }
  }

  actionEvents.forEach((event, eventIndex) => {
    entries.push({
      kind: "action",
      key: event.id || `action-${eventIndex}`,
      event,
      timestamp: event.occurred_at,
      originalIndex: originalIndex++,
    });
  });

  const reworkReason =
    typeof assignment.rework_reason === "string"
      ? assignment.rework_reason.trim()
      : "";
  if (reworkReason) {
    entries.push({
      kind: "rework",
      key: "admin-rework",
      label: "Admin requested rework",
      description: reworkReason,
      timestamp: assignment.rework_requested_at,
      originalIndex: originalIndex++,
    });
  }

  if (
    assignment.issue_description &&
    !actionTypes.has("ISSUE_REPORTED")
  ) {
    entries.push({
      kind: "legacy_issue",
      key: "legacy-issue",
      timestamp: assignment.issue_reported_at,
      originalIndex: originalIndex++,
    });
  }

  return [...entries].sort((left, right) => {
    const leftTimestamp = getValidTimestamp(left.timestamp);
    const rightTimestamp = getValidTimestamp(right.timestamp);

    if (leftTimestamp !== null && rightTimestamp !== null) {
      if (leftTimestamp !== rightTimestamp) {
        return leftTimestamp - rightTimestamp;
      }
      return left.originalIndex - right.originalIndex;
    }
    if (leftTimestamp !== null) return -1;
    if (rightTimestamp !== null) return 1;
    return left.originalIndex - right.originalIndex;
  });
}

export function WorkerAssignmentHistoryTimeline({
  complaintId,
  assignment,
  token,
  logout,
}) {
  const [downloadingId, setDownloadingId] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const entries = buildAssignmentHistoryTimeline(assignment);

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

  if (entries.length === 0) return null;

  return (
    <div className="mt-3 space-y-3">
      {entries.map((entry) => {
        if (entry.kind === "milestone") {
          return (
            <dl
              key={entry.key}
              className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-muted dark:bg-slate-900/40"
            >
              <div>
                <dt>{entry.label}</dt>
                <dd className="mt-0.5 text-body">
                  {formatTimestamp(entry.timestamp)}
                </dd>
              </div>
            </dl>
          );
        }

        if (entry.kind === "legacy_issue") {
          return (
            <div
              key={entry.key}
              className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm text-rose-950 dark:border-rose-900/60 dark:bg-rose-950/20 dark:text-rose-100"
            >
              <h5 className="font-semibold">Worker-reported issue</h5>
              {assignment.issue_reported_at && (
                <p className="mt-1 text-xs">
                  Reported {formatTimestamp(assignment.issue_reported_at)}
                </p>
              )}
              <p className="mt-2 whitespace-pre-wrap">
                {assignment.issue_description}
              </p>
            </div>
          );
        }

        if (entry.kind === "rework") {
          return (
            <div
              key={entry.key}
              className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-sm text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/20 dark:text-amber-100"
            >
              <h5 className="font-semibold">{entry.label}</h5>
              {entry.timestamp && (
                <p className="mt-1 text-xs">
                  Requested {formatTimestamp(entry.timestamp)}
                </p>
              )}
              <p className="mt-2 whitespace-pre-wrap">{entry.description}</p>
            </div>
          );
        }

        const event = entry.event;
        return (
          <div
            key={entry.key}
            className={
              event.action_type === "WORK_COMPLETED"
                ? "rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-sm dark:border-emerald-900/60 dark:bg-emerald-950/20"
                : "rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm dark:border-rose-900/60 dark:bg-rose-950/20"
            }
          >
            <h5 className="font-semibold text-ink">
              {event.action_type === "WORK_COMPLETED"
                ? "Work submission"
                : "Issue report"}
            </h5>
            <p className="mt-1 text-xs text-muted">
              Worker {assignment.worker_name} · {formatTimestamp(event.occurred_at)}
            </p>
            {event.comments && (
              <p className="mt-2 whitespace-pre-wrap text-body">
                {event.comments}
              </p>
            )}
            {event.attachments?.length > 0 && (
              <div className="mt-2">
                <h6 className="text-xs font-semibold text-ink">
                  {event.action_type === "WORK_COMPLETED"
                    ? "Completion attachments"
                    : "Issue attachments"}
                </h6>
                <ul className="mt-1 space-y-1">
                  {event.attachments.map((attachment) => (
                    <li
                      key={attachment.id}
                      className="flex items-center justify-between gap-2"
                    >
                      <span className="break-all text-xs text-muted">
                        {attachment.original_filename} · {formatFileSize(attachment.file_size_bytes)}
                      </span>
                      <button
                        type="button"
                        aria-label={`Download ${attachment.original_filename}`}
                        disabled={Boolean(downloadingId)}
                        onClick={() => void downloadAttachment(attachment)}
                        className="inline-flex shrink-0 items-center gap-1 rounded border border-line px-2 py-1 text-xs font-semibold text-body disabled:opacity-50"
                      >
                        <Download className="h-3 w-3" aria-hidden="true" />
                        {downloadingId === attachment.id ? "Downloading..." : "Download"}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {(!event.attachments || event.attachments.length === 0) && (
              <p className="mt-2 text-xs text-muted">No attachments uploaded</p>
            )}
          </div>
        );
      })}
      {downloadError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {downloadError}
        </p>
      )}
    </div>
  );
}

export function WorkerActionEvents({
  complaintId,
  assignment,
  token,
  logout,
}) {
  const events = Array.isArray(assignment.action_events)
    ? assignment.action_events
    : [];
  const [downloadingId, setDownloadingId] = useState("");
  const [downloadError, setDownloadError] = useState("");
  if (events.length === 0) return null;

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
    <div className="mt-3 space-y-3">
      {events.map((event) => (
        <div
          key={event.id}
          className={
            event.action_type === "WORK_COMPLETED"
              ? "rounded-lg border border-emerald-200 bg-emerald-50/70 p-3 text-sm dark:border-emerald-900/60 dark:bg-emerald-950/20"
              : "rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm dark:border-rose-900/60 dark:bg-rose-950/20"
          }
        >
          <h5 className="font-semibold text-ink">
            {event.action_type === "WORK_COMPLETED"
              ? "Work submission"
              : "Issue report"}
          </h5>
          <p className="mt-1 text-xs text-muted">
            Worker {assignment.worker_name} · {formatTimestamp(event.occurred_at)}
          </p>
          {event.comments && (
            <p className="mt-2 whitespace-pre-wrap text-body">
              {event.comments}
            </p>
          )}
          {event.attachments?.length > 0 && (
            <div className="mt-2">
              <h6 className="text-xs font-semibold text-ink">
                {event.action_type === "WORK_COMPLETED"
                  ? "Completion attachments"
                  : "Issue attachments"}
              </h6>
              <ul className="mt-1 space-y-1">
                {event.attachments.map((attachment) => (
                  <li
                    key={attachment.id}
                    className="flex items-center justify-between gap-2"
                  >
                    <span className="break-all text-xs text-muted">
                      {attachment.original_filename} · {formatFileSize(attachment.file_size_bytes)}
                    </span>
                    <button
                      type="button"
                      aria-label={`Download ${attachment.original_filename}`}
                      disabled={Boolean(downloadingId)}
                      onClick={() => void downloadAttachment(attachment)}
                      className="inline-flex shrink-0 items-center gap-1 rounded border border-line px-2 py-1 text-xs font-semibold text-body disabled:opacity-50"
                    >
                      <Download className="h-3 w-3" aria-hidden="true" />
                      {downloadingId === attachment.id ? "Downloading..." : "Download"}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {(!event.attachments || event.attachments.length === 0) && (
            <p className="mt-2 text-xs text-muted">No attachments uploaded</p>
          )}
        </div>
      ))}
      {downloadError && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {downloadError}
        </p>
      )}
    </div>
  );
}

export function WorkerIssueReport({
  assignment,
}) {
  if (!assignment.issue_description) return null;
  const hasIssueActionEvent = Array.isArray(assignment.action_events)
    && assignment.action_events.some(
      (event) => event?.action_type === "ISSUE_REPORTED"
    );
  if (hasIssueActionEvent) return null;

  return (
    <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50/70 p-3 text-sm text-rose-950 dark:border-rose-900/60 dark:bg-rose-950/20 dark:text-rose-100">
      <h5 className="font-semibold">Worker-reported issue</h5>
      {assignment.issue_reported_at && (
        <p className="mt-1 text-xs">
          Reported {formatTimestamp(assignment.issue_reported_at)}
        </p>
      )}
      <p className="mt-2 whitespace-pre-wrap">{assignment.issue_description}</p>
    </div>
  );
}

export function WorkerReworkAction({
  assignment,
  saving,
  readOnly = false,
  onRequestRework,
}) {
  if (
    readOnly ||
    !assignment.is_current ||
    !["WORK_COMPLETED", "ISSUE_REPORTED"].includes(assignment.status)
  ) {
    return null;
  }

  return (
    <button
      type="button"
      onClick={onRequestRework}
      disabled={saving}
      className="mt-3 rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
    >
      Request Rework
    </button>
  );
}

export function RequestReworkDialog({
  assignment,
  workers,
  saving,
  error = "",
  onCancel,
  onSubmit,
}) {
  const [reason, setReason] = useState("");
  const eligibleWorkers = (Array.isArray(workers) ? workers : []).filter(
    (worker) =>
      worker.is_active === true &&
      worker.department_id === assignment?.department_id
  );
  const workersWithEmail = eligibleWorkers.filter(
    (worker) => typeof worker.email === "string" && worker.email.trim().length > 0
  );
  const [workerId, setWorkerId] = useState(
    workersWithEmail.some((worker) => worker.id === assignment?.worker_id)
      ? assignment.worker_id
      : ""
  );
  const [reasonError, setReasonError] = useState("");
  const submitButtonRef = useRef(null);

  useEffect(() => {
    setReason("");
    const nextEligibleWorkers = (Array.isArray(workers) ? workers : []).filter(
      (worker) =>
        worker.is_active === true &&
        worker.department_id === assignment?.department_id
    );
    const nextWorkersWithEmail = nextEligibleWorkers.filter(
      (worker) => typeof worker.email === "string" && worker.email.trim().length > 0
    );
    setWorkerId(
      nextWorkersWithEmail.some(
        (worker) => worker.id === assignment?.worker_id
      )
        ? assignment.worker_id
        : ""
    );
    setReasonError("");
  }, [assignment?.id, assignment?.worker_id, assignment?.department_id, workers]);

  useEffect(() => {
    if (submitButtonRef.current) submitButtonRef.current.focus();
  }, []);

  if (!assignment) return null;

  const workerOptions = eligibleWorkers;

  function submit(event) {
    event.preventDefault();
    const trimmedReason = reason.trim();
    if (!trimmedReason) {
      setReasonError("Enter a rework reason.");
      return;
    }
    if (!workerId) {
      setReasonError("Select a Worker.");
      return;
    }
    setReasonError("");
    onSubmit(trimmedReason, workerId);
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[100] flex h-screen w-full items-end justify-center overflow-y-auto bg-slate-900/60 p-3 sm:items-center sm:p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saving) onCancel();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="request-rework-title"
        className="max-h-[calc(100vh-1.5rem)] w-full max-w-lg overflow-y-auto rounded-xl border border-line bg-white p-5 shadow-[0_10px_40px_rgba(0,0,0,0.2)] dark:bg-[#111B21] sm:p-6"
      >
        <h2
          id="request-rework-title"
          className="text-lg font-semibold text-ink"
        >
          Request Rework
        </h2>
        <p className="mt-1 text-sm text-muted">
          Select a Worker and explain what needs to be corrected.
        </p>
        <form onSubmit={submit} className="mt-4 space-y-4">
          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-body">
              Rework reason
            </span>
            <textarea
              aria-label="Rework reason"
              required
              maxLength={500}
              value={reason}
              onChange={(event) => {
                setReason(event.target.value);
                setReasonError("");
              }}
              className="min-h-28 w-full resize-y rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
            />
            <span className="mt-1 flex justify-between text-xs text-muted">
              <span>{reasonError || "Required, maximum 500 characters"}</span>
              <span>{reason.length}/500</span>
            </span>
          </label>

          <label className="block">
            <span className="mb-1.5 block text-sm font-medium text-body">
              Worker
            </span>
            <select
              value={workerId}
              onChange={(event) => setWorkerId(event.target.value)}
              disabled={saving}
              required
              className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 disabled:opacity-60 dark:bg-[#182229]"
            >
              <option value="">Select a Worker</option>
              {workerOptions.map((worker) => (
                <option
                  key={worker.id}
                  value={worker.id}
                  disabled={
                    typeof worker.email !== "string" ||
                    worker.email.trim().length === 0
                  }
                >
                  {worker.name} · {worker.phone_number}
                  {worker.id === assignment.worker_id
                    ? " (currently assigned)"
                    : ""}
                  {typeof worker.email !== "string" ||
                  worker.email.trim().length === 0
                    ? " — Email required for rework notification."
                    : ""}
                </option>
              ))}
            </select>
            {workersWithEmail.length === 0 && (
              <p className="mt-2 text-xs text-amber-800 dark:text-amber-200">
                Rework requires an active Worker in this department with an email address.
              </p>
            )}
          </label>

          {error && (
            <p role="alert" className="text-sm text-red-700 dark:text-red-300">
              {error}
            </p>
          )}

          <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
            <button
              type="button"
              onClick={onCancel}
              disabled={saving}
              className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Cancel
            </button>
            <button
              ref={submitButtonRef}
              type="submit"
              disabled={saving}
              className="inline-flex items-center justify-center rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? "Requesting..." : "Request Rework"}
            </button>
          </div>
        </form>
      </section>
    </div>,
    document.body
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

  if (attachmentState.status !== "loaded") return null;
  const legacyAttachments = attachmentState.items.filter(
    (attachment) =>
      attachment.action_event_id === null ||
      attachment.action_event_id === undefined
  );
  if (legacyAttachments.length === 0) return null;

  return (
    <section
      aria-label={`Legacy unassociated attachments for ${assignment.worker_name}`}
      data-assignment-id={assignment.id}
      className="mt-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-900/40"
    >
      <h5 className="text-sm font-semibold text-ink">
        Legacy/unassociated attachments
      </h5>
      <ul className="mt-2 space-y-2">
          {legacyAttachments.map((attachment) => (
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
