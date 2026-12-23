const STATUS_STYLES = {
  SUBMITTED:
    "bg-amber-100 text-amber-800 ring-amber-600/20 dark:bg-amber-900/40 dark:text-amber-300 dark:ring-amber-500/30",
  UNDER_REVIEW:
    "bg-blue-100 text-blue-800 ring-blue-600/20 dark:bg-blue-900/40 dark:text-blue-300 dark:ring-blue-500/30",
  RESOLVED:
    "bg-green-100 text-green-800 ring-green-600/20 dark:bg-green-900/40 dark:text-green-300 dark:ring-green-500/30",
  REJECTED:
    "bg-red-100 text-red-800 ring-red-600/20 dark:bg-red-900/40 dark:text-red-300 dark:ring-red-500/30",
};

export default function ComplaintStatusBadge({ status }) {
  const label = String(status || "Unknown").replace("_", " ");

  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
        STATUS_STYLES[status] ||
        "bg-gray-100 text-gray-800 ring-gray-600/20 dark:bg-gray-800 dark:text-gray-200"
      }`}
    >
      {label}
    </span>
  );
}
