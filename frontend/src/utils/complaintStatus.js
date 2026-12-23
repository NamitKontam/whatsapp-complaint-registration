const NEXT_COMPLAINT_STATUSES = {
  SUBMITTED: ["UNDER_REVIEW"],
  UNDER_REVIEW: ["RESOLVED", "REJECTED"],
  RESOLVED: [],
  REJECTED: [],
};

const COMPLAINT_STATUS_LABELS = {
  DRAFT: "Draft",
  SUBMITTED: "Submitted",
  UNDER_REVIEW: "Under Review",
  RESOLVED: "Resolved",
  REJECTED: "Rejected",
  ABANDONED: "Abandoned",
};

export function getAvailableComplaintStatuses(status) {
  if (!Object.hasOwn(NEXT_COMPLAINT_STATUSES, status)) {
    return [];
  }

  return [status, ...NEXT_COMPLAINT_STATUSES[status]];
}

export function getComplaintStatusLabel(status) {
  return Object.hasOwn(COMPLAINT_STATUS_LABELS, status)
    ? COMPLAINT_STATUS_LABELS[status]
    : status;
}

export function getSelectedComplaintStatus(
  selection,
  complaintId,
  currentStatus
) {
  return selection?.complaintId === complaintId
    ? selection.status
    : currentStatus;
}

export function isCurrentStatusUpdateRequest(
  request,
  activeRequest,
  activeComplaintView
) {
  return request === activeRequest && request?.view === activeComplaintView;
}
