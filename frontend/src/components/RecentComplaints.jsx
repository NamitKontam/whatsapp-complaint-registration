import { useState } from "react";
import { Phone } from "lucide-react";
import ComplaintStatusBadge from "./ComplaintStatusBadge";
import { isWhatsAppPhoneNumber } from "../utils/phoneDisplay";

const PAGE_SIZE = 5;

function getInitials(name) {
  if (!name) return "?";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function resolveRecentComplaintCustomerDisplay(item) {
  const customerName =
    typeof item.customer_name === "string" ? item.customer_name.trim() : "";
  const customerIsPhone = isWhatsAppPhoneNumber(customerName);

  return {
    label: customerName,
    hasName: Boolean(customerName) && !customerIsPhone,
  };
}

export default function RecentComplaints({
  complaints,
  onSelectComplaint,
  onViewAll,
}) {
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
          className="rounded px-1 text-sm font-medium text-wa-teal transition duration-150 hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:text-wa-green dark:hover:text-emerald-300"
        >
          View all
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full min-w-[760px] table-fixed divide-y divide-line text-left text-sm">
          <caption className="sr-only">Recent complaints</caption>
          <colgroup>
            <col style={{ width: "22%" }} />
            <col style={{ width: "34%" }} />
            <col style={{ width: "20%" }} />
            <col style={{ width: "24%" }} />
          </colgroup>
          <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
            <tr>
              <th scope="col" className="px-4 py-3.5">Complaint #</th>
              <th scope="col" className="px-4 py-3.5">Customer</th>
              <th scope="col" className="px-4 py-3.5">Status</th>
              <th scope="col" className="px-4 py-3.5">Created At</th>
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
              paginatedComplaints.map((item) => {
                const {
                  label: customerLabel,
                  hasName,
                } = resolveRecentComplaintCustomerDisplay(item);

                return (
                  <tr
                    key={item.id}
                    role="link"
                    tabIndex={0}
                    aria-label={`View complaint ${item.complaint_number}`}
                    onClick={() => onSelectComplaint(item.id)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault();
                        onSelectComplaint(item.id);
                      }
                    }}
                    className="cursor-pointer transition duration-150 hover:bg-[#E7F8EE] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-wa-teal dark:hover:bg-[#1F2C33]"
                  >
                    <td className="whitespace-nowrap px-4 py-3.5 font-semibold text-wa-teal dark:text-wa-green">
                      {item.complaint_number}
                    </td>
                    <td className="px-4 py-3.5 text-body">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-wa-teal text-xs font-semibold text-white">
                          {!hasName ? (
                            <Phone className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            getInitials(customerLabel)
                          )}
                        </span>
                        <div className="min-w-0">
                          <span
                            className="block truncate"
                            title={customerLabel}
                          >
                            {customerLabel}
                          </span>
                        </div>
                      </div>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5">
                      <ComplaintStatusBadge status={item.status} />
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-muted">
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {complaints.length > 0 && (
        <div className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between sm:px-5">
          <span>
            Showing {startIndex + 1}–
            {Math.min(startIndex + PAGE_SIZE, complaints.length)} of{" "}
            {complaints.length}
          </span>
          <div className="flex items-center justify-between gap-2 sm:justify-end">
            <button
              type="button"
              disabled={currentPage === 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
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
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition duration-150 hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
