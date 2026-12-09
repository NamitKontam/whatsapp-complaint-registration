import { useState } from "react";

const PAGE_SIZE = 5;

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

function getInitials(name) {
  if (!name) return "?";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export default function RecentComplaints({ complaints, onViewAll }) {
  const [page, setPage] = useState(1);
  const totalPages = Math.max(1, Math.ceil(complaints.length / PAGE_SIZE));
  const currentPage = Math.min(page, totalPages);
  const startIndex = (currentPage - 1) * PAGE_SIZE;
  const paginatedComplaints = complaints.slice(
    startIndex,
    startIndex + PAGE_SIZE
  );

  return (
    <div className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
      <div className="flex items-center justify-between border-b border-line px-5 py-4">
        <h2 className="border-l-4 border-wa-green pl-3 text-base font-semibold text-ink">
          Recent Complaints
        </h2>
        <button
          type="button"
          onClick={onViewAll}
          className="text-sm font-medium text-wa-teal transition duration-150 hover:text-wa-teal-dark dark:text-wa-green dark:hover:text-emerald-300"
        >
          View all
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="min-w-full divide-y divide-line text-left text-sm">
          <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
            <tr>
              <th className="px-4 py-3.5">Complaint #</th>
              <th className="px-4 py-3.5">Customer</th>
              <th className="px-4 py-3.5">Status</th>
              <th className="px-4 py-3.5">Created At</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
            {complaints.length === 0 ? (
              <tr>
                <td
                  colSpan={4}
                  className="px-4 py-8 text-center text-muted"
                >
                  No complaints recorded yet.
                </td>
              </tr>
            ) : (
              paginatedComplaints.map((item) => (
                <tr
                  key={item.complaint_number}
                  className="transition duration-150 hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
                >
                  <td className="whitespace-nowrap px-4 py-3.5 font-semibold text-wa-teal dark:text-wa-green">
                    {item.complaint_number}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-body">
                    <div className="flex items-center gap-2.5">
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-wa-teal text-xs font-semibold text-white">
                        {getInitials(item.customer_name)}
                      </span>
                      <span>{item.customer_name}</span>
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5">
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
                        STATUS_STYLES[item.status] ||
                        "bg-gray-100 text-gray-800 ring-gray-600/20"
                      }`}
                    >
                      {item.status.replace("_", " ")}
                    </span>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-muted">
                    {new Date(item.created_at).toLocaleString()}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {complaints.length > 0 && (
        <div className="flex items-center justify-between border-t border-line px-5 py-3 text-sm text-muted">
          <span>
            Showing {startIndex + 1}–
            {Math.min(startIndex + PAGE_SIZE, complaints.length)} of{" "}
            {complaints.length}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={currentPage === 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Previous
            </button>
            <span className="text-xs font-medium text-ink">
              Page {currentPage} of {totalPages}
            </span>
            <button
              type="button"
              disabled={currentPage === totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
