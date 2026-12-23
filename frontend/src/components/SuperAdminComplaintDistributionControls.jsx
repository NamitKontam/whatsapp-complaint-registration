import ComplaintDistributionPanel from "./ComplaintDistributionPanel";
import { canManageComplaintRouting } from "../utils/complaintRouting";

export default function SuperAdminComplaintDistributionControls({
  role,
  ...panelProps
}) {
  if (!canManageComplaintRouting(role)) return null;
  return <ComplaintDistributionPanel {...panelProps} />;
}
