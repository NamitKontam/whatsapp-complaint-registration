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
      icon: ClipboardList,
      color: "bg-slate-100 text-slate-700",
    },
    {
      label: "Submitted",
      value: summary.submitted,
      icon: Inbox,
      color: "bg-blue-50 text-blue-700",
    },
    {
      label: "Under Review",
      value: summary.under_review,
      icon: Clock,
      color: "bg-amber-50 text-amber-700",
    },
    {
      label: "Resolved",
      value: summary.resolved,
      icon: CheckCircle2,
      color: "bg-emerald-50 text-emerald-700",
    },
    {
      label: "Rejected",
      value: summary.rejected,
      icon: XCircle,
      color: "bg-rose-50 text-rose-700",
    },
  ];

  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
      {cards.map((card) => {
        const Icon = card.icon;
        return (
          <div
            key={card.label}
            className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-slate-500">
                {card.label}
              </span>
              <span className={`rounded-lg p-2 ${card.color}`}>
                <Icon className="h-5 w-5" />
              </span>
            </div>
            <p className="mt-3 text-3xl font-bold text-slate-900">
              {card.value}
            </p>
          </div>
        );
      })}
    </div>
  );
}
