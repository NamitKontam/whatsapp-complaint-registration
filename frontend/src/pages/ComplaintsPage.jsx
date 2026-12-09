import { useEffect, useState } from "react";
import { Search, Inbox } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { fetchComplaints } from "../services/adminApi";

const STATUS_STYLES = {
  SUBMITTED:
    "bg-amber-100 text-amber-800 ring-amber-600/20 dark:bg-amber-900/40 dark:text-amber-300",
  UNDER_REVIEW:
    "bg-blue-100 text-blue-800 ring-blue-600/20 dark:bg-blue-900/40 dark:text-blue-300",
  RESOLVED:
    "bg-green-100 text-green-800 ring-green-600/20 dark:bg-green-900/40 dark:text-green-300",
  REJECTED:
    "bg-red-100 text-red-800 ring-red-600/20 dark:bg-red-900/40 dark:text-red-300",
};

function getInitials(name) {
  if (!name) return "?";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export default function ComplaintsPage({ onSelectComplaint }) {
  const { token, logout } = useAuth();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const pageSize = 10;

  const [data, setData] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    fetchComplaints(token, { q, status, page, pageSize })
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (err.message === "UNAUTHORIZED") {
          logout();
        } else if (active) {
          setError(err.message);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, q, status, page, logout]);

  const totalPages = Math.max(1, Math.ceil(data.total / pageSize));

  return (
    <div className="space-y-4">
      {/* Search + Status Filter Bar */}
      <div className="flex flex-col gap-3 rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input
            type="text"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
            placeholder="Search by complaint #, customer name, or phone..."
            className="w-full rounded-lg border border-line bg-white py-2 pl-9 pr-3 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
          />
        </div>

        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-line bg-white px-3 py-2 text-sm text-ink outline-none transition duration-150 focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
        >
          <option value="">All Statuses</option>
          <option value="SUBMITTED">Submitted</option>
          <option value="UNDER_REVIEW">Under Review</option>
          <option value="RESOLVED">Resolved</option>
          <option value="REJECTED">Rejected</option>
        </select>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          {error}
        </div>
      )}

      {/* Table Card */}
      <div className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-line text-left text-sm">
            <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
              <tr>
                <th className="px-4 py-3.5">Complaint #</th>
                <th className="px-4 py-3.5">Customer</th>
                <th className="px-4 py-3.5">Phone</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5">Created At</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
              {loading ? (
                Array.from({ length: 5 }).map((_, idx) => (
                  <tr key={idx} className="animate-pulse">
                    <td className="px-4 py-3.5" colSpan={5}>
                      <div className="h-4 w-full rounded bg-gray-200 dark:bg-white/10" />
                    </td>
                  </tr>
                ))
              ) : data.items.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-12 text-center">
                    <div className="flex flex-col items-center gap-2 text-muted">
                      <Inbox className="h-8 w-8" />
                      <p className="text-sm font-medium">No complaints found</p>
                    </div>
                  </td>
                </tr>
              ) : (
                data.items.map((item) => (
                  <tr
                    key={item.id}
                    onClick={() => onSelectComplaint(item.id)}
                    className="cursor-pointer transition duration-150 hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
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
                    <td className="whitespace-nowrap px-4 py-3.5 text-muted">
                      {item.whatsapp_number}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5">
                      <span
                        className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
                          STATUS_STYLES[item.status] ||
                          "bg-gray-100 text-gray-800"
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

        {/* Pagination */}
        <div className="flex items-center justify-between border-t border-line px-5 py-3 text-sm text-muted">
          <span>
            Total: {data.total} complaint{data.total === 1 ? "" : "s"}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Previous
            </button>
            <span className="text-xs font-medium text-ink">
              Page {page} of {totalPages}
            </span>
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
