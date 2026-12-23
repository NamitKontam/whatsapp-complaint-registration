import {
  getAssignmentStatusClassName,
  getAssignmentStatusLabel,
} from "./workerStatus";

export default function WorkerStatusBadge({ status }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset ${getAssignmentStatusClassName(status)}`}
    >
      {getAssignmentStatusLabel(status)}
    </span>
  );
}
