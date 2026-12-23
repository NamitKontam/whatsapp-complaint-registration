export default function StatusChart({ summary }) {
  const total = summary.total_complaints || 1;
  const bars = [
    {
      label: "Submitted",
      count: summary.submitted,
      color: "bg-amber-500",
    },
    {
      label: "Under Review",
      count: summary.under_review,
      color: "bg-blue-500",
    },
    {
      label: "Resolved",
      count: summary.resolved,
      color: "bg-green-500",
    },
    {
      label: "Rejected",
      count: summary.rejected,
      color: "bg-red-500",
    },
  ];

  return (
    <div className="rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
      <h2 className="border-l-4 border-wa-green pl-3 text-base font-semibold text-ink">
        Complaint Status Breakdown
      </h2>
      <p className="mt-1 pl-4 text-sm text-muted">
        Distribution across {summary.total_complaints} total complaints
      </p>

      <div className="mt-6 space-y-4">
        {bars.map((bar) => {
          const pct = Math.round((bar.count / total) * 100);
          return (
            <div key={bar.label}>
              <div className="mb-1.5 flex items-center justify-between text-sm">
                <span className="font-medium text-body">{bar.label}</span>
                <span className="text-muted">
                  {bar.count} ({pct}%)
                </span>
              </div>
              <div className="h-3 w-full overflow-hidden rounded-full bg-[#E5E7EB] dark:bg-[#222E35]">
                <div
                  className={`h-full rounded-full ${bar.color} transition-all duration-300`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
