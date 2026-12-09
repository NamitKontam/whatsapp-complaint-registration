export default function StatusChart({ summary }) {
  const total = summary.total_complaints || 1;
  const bars = [
    { label: "Submitted", count: summary.submitted, color: "bg-blue-500" },
    { label: "Under Review", count: summary.under_review, color: "bg-amber-500" },
    { label: "Resolved", count: summary.resolved, color: "bg-emerald-500" },
    { label: "Rejected", count: summary.rejected, color: "bg-rose-500" },
  ];

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-base font-semibold text-slate-900">
        Complaint Status Breakdown
      </h2>
      <p className="mt-1 text-sm text-slate-500">
        Distribution across {summary.total_complaints} total complaints
      </p>

      <div className="mt-6 space-y-4">
        {bars.map((bar) => {
          const pct = Math.round((bar.count / total) * 100);
          return (
            <div key={bar.label}>
              <div className="mb-1.5 flex items-center justify-between text-sm">
                <span className="font-medium text-slate-700">{bar.label}</span>
                <span className="text-slate-500">
                  {bar.count} ({pct}%)
                </span>
              </div>
              <div className="h-3 w-full overflow-hidden rounded-full bg-slate-100">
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
