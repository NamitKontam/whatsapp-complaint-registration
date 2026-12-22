export const ASSIGNMENT_STATUSES = [
  "ASSIGNED",
  "ACCEPTED",
  "IN_PROGRESS",
  "WORK_COMPLETED",
  "ISSUE_REPORTED",
  "NEEDS_REWORK",
];

const STATUS_STYLES = {
  ASSIGNED: "bg-sky-100 text-sky-800 ring-sky-700/15",
  ACCEPTED: "bg-indigo-100 text-indigo-800 ring-indigo-700/15",
  IN_PROGRESS: "bg-amber-100 text-amber-900 ring-amber-700/15",
  WORK_COMPLETED: "bg-emerald-100 text-emerald-800 ring-emerald-700/15",
  ISSUE_REPORTED: "bg-rose-100 text-rose-800 ring-rose-700/15",
  NEEDS_REWORK: "bg-orange-100 text-orange-900 ring-orange-700/15",
};

export function getAssignmentStatusLabel(status) {
  return String(status || "UNKNOWN")
    .toLowerCase()
    .split("_")
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(" ");
}

export function getAssignmentStatusClassName(status) {
  return (
    STATUS_STYLES[status] ||
    "bg-slate-100 text-slate-700 ring-slate-600/15"
  );
}

export function formatWorkerDate(value) {
  if (!value) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not recorded";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function normalizeWorkerPhone(value) {
  if (typeof value !== "string") return null;
  const input = value.trim().replace(/[\s().-]/g, "");
  if (!/^\+?\d{8,15}$/.test(input)) return null;
  return `+${input.replace(/\D/g, "")}`;
}
