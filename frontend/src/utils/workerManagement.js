export const WORKER_MANAGEMENT_PAGE_SIZE = 20;

export function buildWorkerCreatePayload(values) {
  const email = typeof values.email === "string"
    ? values.email.trim().toLowerCase()
    : "";
  return {
    name: values.name.trim(),
    phone_number: values.phone_number.trim(),
    email: email || null,
    department_id: values.department_id,
    whatsapp_notification_consent:
      values.whatsapp_notification_consent === true,
  };
}

export function buildWorkerUpdatePayload(values, worker, isSuperAdmin) {
  const updates = {};
  const name = values.name.trim();
  const phoneNumber = values.phone_number.trim();
  const email = typeof values.email === "string"
    ? values.email.trim().toLowerCase()
    : "";
  const normalizedEmail = email || null;

  if (name !== worker.name) updates.name = name;
  if (phoneNumber !== worker.phone_number) {
    updates.phone_number = phoneNumber;
  }
  if (isSuperAdmin && values.department_id !== worker.department_id) {
    updates.department_id = values.department_id;
  }
  if (normalizedEmail !== (worker.email || null)) {
    updates.email = normalizedEmail;
  }
  return updates;
}

export function getWorkerManagementErrorMessage(
  error,
  fallback = "The request could not be completed. Please try again."
) {
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to continue.";
  }
  if (error?.status === 403) {
    return "You do not have permission to manage this Worker.";
  }
  if (error?.status === 404) {
    return "The requested Worker, department, or complaint could not be found in your authorized scope.";
  }
  if (error?.status === 409 && typeof error.detail === "string") {
    return error.detail;
  }
  if (error?.status === 422 && Array.isArray(error.detail)) {
    const firstError = error.detail.find(
      (item) => typeof item?.msg === "string"
    );
    if (firstError) return firstError.msg;
  }
  if (error?.status === 422 && typeof error.detail === "string") {
    return error.detail;
  }
  if (
    error?.status === 503 &&
    error.detail === "Worker invitation delivery is not configured"
  ) {
    return "Worker invitation delivery is not configured. Configure an approved WhatsApp invitation template before granting consent.";
  }
  if (
    error?.status === 503 &&
    error.detail === "Worker Portal URL is not configured"
  ) {
    return "Worker Portal URL is not configured. Contact your administrator before requesting rework.";
  }
  if (error?.status >= 500) {
    return "The Worker service is temporarily unavailable. Please try again.";
  }
  if (
    typeof error?.message === "string" &&
    !error.message.startsWith("Request failed (")
  ) {
    return error.message;
  }
  return fallback;
}

export function getWorkerAssignmentAvailability(complaint) {
  if (!complaint?.department_id || !complaint?.category_id) {
    return {
      canAssign: false,
      message: "Classify and route this complaint before assigning a Worker.",
    };
  }
  if (!["SUBMITTED", "UNDER_REVIEW"].includes(complaint.status)) {
    return {
      canAssign: false,
      message:
        "Workers can only be assigned while a complaint is submitted or under review.",
    };
  }
  return { canAssign: true, message: "" };
}

export function getWorkerAssignmentStatusLabel(status) {
  return typeof status === "string"
    ? status
        .toLowerCase()
        .split("_")
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(" ")
    : "Unknown";
}
