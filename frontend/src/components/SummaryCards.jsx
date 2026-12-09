import {
  Inbox,
  Clock,
  CheckCircle2,
  XCircle,
  ClipboardList,
} from "lucide-react";

export default function SummaryCards({ summary }) {
  const cards = [
    {
      label: "Total Complaints",
      value: summary.total_complaints,
      trend: "All active & closed records",
      icon: ClipboardList,
      topBorder: "border-t-4 border-t-[#128C7E]",
      iconTile: "bg-[#128C7E]/15 text-[#128C7E]",
    },
    {
      label: "Submitted",
      value: summary.submitted,
      trend: "Awaiting initial triage",
      icon: Inbox,
      topBorder: "border-t-4 border-t-amber-500",
      iconTile: "bg-amber-100 text-amber-700",
    },
    {
      label: "Under Review",
      value: summary.under_review,
      trend: "Currently being investigated",
      icon: Clock,
      topBorder: "border-t-4 border-t-blue-500",
      iconTile: "bg-blue-100 text-blue-700",
    },
    {
      label: "Resolved",
      value: summary.resolved,
      trend: "Completed & closed",
      icon: CheckCircle2,
      topBorder: "border-t-4 border-t-green-500",
      iconTile: "bg-green-100 text-green-700",
    },
    {
      label: "Rejected",
      value: summary.rejected,
      trend: "Closed without action",
      icon: XCircle,
      topBorder: "border-t-4 border-t-red-500",
      iconTile: "bg-red-100 text-red-700",
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className={`rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] transition duration-150 hover:-translate-y-0.5 hover:shadow-[0_6px_16px_rgba(7,94,84,0.16)] dark:bg-[#111B21] ${card.topBorder}`}
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-muted">
                {card.label}
              </span>
              <span
                className={`flex h-11 w-11 items-center justify-center rounded-lg ${card.iconTile}`}
              >
                <Icon className="h-5 w-5" />
              </span>
            </div>
            <p className="mt-3 text-4xl font-bold text-ink">{card.value}</p>
            <p className="mt-1.5 text-xs text-muted">{card.trend}</p>
          </div>
        );
      })}
    </div>
  );
}
