import { canManageComplaintRouting, canRouteComplaint } from "../utils/complaintRouting";

export default function ComplaintRoutingAction({
  role,
  complaint,
  onOpen,
}) {
  if (!canManageComplaintRouting(role)) return null;

  const canRoute = canRouteComplaint(complaint.status);
  return (
    <button
      type="button"
      aria-label={`Manage routing for ${complaint.complaint_number}`}
      disabled={!canRoute}
      title={
        canRoute
          ? "Classify or assign this complaint"
          : "Only submitted or under-review complaints can be routed"
      }
      onClick={(event) => {
        event.stopPropagation();
        onOpen();
      }}
      onKeyDown={(event) => event.stopPropagation()}
      className="rounded-lg border border-orange-300 px-2.5 py-1.5 text-xs font-semibold text-orange-800 transition hover:bg-orange-50 disabled:cursor-not-allowed disabled:opacity-50"
    >
      Manage routing
    </button>
  );
}
