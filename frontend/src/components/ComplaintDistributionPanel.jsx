import { useEffect, useRef, useState } from "react";
import { distributeDepartmentComplaints } from "../services/adminApi";
import { getComplaintRoutingErrorMessage } from "../utils/complaintRouting";

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-[#182229]";
const BUTTON_CLASS =
  "inline-flex items-center justify-center rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-50";

export function DistributionResultSummary({ result }) {
  if (!result) return null;

  const noEligibleAdmins =
    result.eligible_admin_count === 0 ||
    result.unassigned_due_to_no_eligible_admin;

  return (
    <div
      role="status"
      className="mt-4 rounded-lg border border-line bg-surface p-4 text-sm text-body"
    >
      <h3 className="font-semibold text-ink">Distribution complete</h3>
      {noEligibleAdmins && (
        <p className="mt-2 text-amber-800">
          No eligible Admins were available. {result.unassigned_complaint_count}{" "}
          complaint(s) remain unassigned.
        </p>
      )}
      <dl className="mt-3 grid gap-2 sm:grid-cols-2">
        <div>
          <dt className="text-muted">Assigned</dt>
          <dd className="font-medium text-ink">{result.assigned_count}</dd>
        </div>
        <div>
          <dt className="text-muted">Eligible complaints processed</dt>
          <dd className="font-medium text-ink">
            {result.eligible_unassigned_complaints_processed}
          </dd>
        </div>
        <div>
          <dt className="text-muted">Eligible Admins</dt>
          <dd className="font-medium text-ink">{result.eligible_admin_count}</dd>
        </div>
        <div>
          <dt className="text-muted">Complaints left unassigned</dt>
          <dd className="font-medium text-ink">
            {result.unassigned_complaint_count}
          </dd>
        </div>
      </dl>
    </div>
  );
}

export default function ComplaintDistributionPanel({
  departments,
  departmentsLoading = false,
  departmentsError = "",
  token,
  onRefresh,
  onUnauthorized,
}) {
  const [departmentId, setDepartmentId] = useState("");
  const [confirmationOpen, setConfirmationOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const submissionLock = useRef(false);
  const selectedDepartment = departments.find(
    (department) => department.id === departmentId
  );

  useEffect(() => {
    if (!departmentId && departments.length > 0) {
      setDepartmentId(departments[0].id);
    }
  }, [departmentId, departments]);

  async function handleDistribution() {
    if (!selectedDepartment || submissionLock.current) return;
    submissionLock.current = true;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const distributionResult = await distributeDepartmentComplaints(
        token,
        departmentId
      );
      setResult(distributionResult);
      setConfirmationOpen(false);
      onRefresh();
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        onUnauthorized?.();
      }
      setError(
        getComplaintRoutingErrorMessage(
          requestError,
          "Unable to distribute complaints."
        )
      );
      setConfirmationOpen(false);
    } finally {
      submissionLock.current = false;
      setLoading(false);
    }
  }

  return (
    <section
      aria-labelledby="automatic-distribution-title"
      className="rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex-1">
          <h2
            id="automatic-distribution-title"
            className="font-semibold text-ink"
          >
            Automatic distribution
          </h2>
          <p className="mt-1 text-sm text-muted">
            Assign eligible unassigned complaints using global open workload.
          </p>
          <label className="mt-3 block max-w-md text-sm font-medium text-body">
            Department
            <select
              aria-label="Distribution department"
              className={`${INPUT_CLASS} mt-1`}
              value={departmentId}
              onChange={(event) => {
                setDepartmentId(event.target.value);
                setResult(null);
                setError("");
              }}
              disabled={departments.length === 0 || loading}
            >
              <option value="">Select department</option>
              {departments.map((department) => (
                <option key={department.id} value={department.id}>
                  {department.name}
                </option>
              ))}
            </select>
          </label>
        </div>
        <button
          type="button"
          className={BUTTON_CLASS}
          disabled={!selectedDepartment || loading}
          onClick={() => setConfirmationOpen(true)}
        >
          {loading ? "Distributing..." : "Distribute complaints"}
        </button>
      </div>

      {error && (
        <p role="alert" className="mt-3 text-sm text-red-700">
          {error}
        </p>
      )}
      {departmentsLoading && (
        <p role="status" className="mt-3 text-sm text-muted">
          Loading active departments...
        </p>
      )}
      {!departmentsLoading &&
        !departmentsError &&
        departments.length === 0 && (
        <p className="mt-3 text-sm text-muted">
          No active departments are available for distribution.
        </p>
        )}
      {result && <DistributionResultSummary result={result} />}

      {confirmationOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
          <section
            role="dialog"
            aria-modal="true"
            aria-labelledby="distribution-confirm-title"
            className="w-full max-w-md rounded-xl border border-line bg-white p-6 shadow-[0_10px_40px_rgba(0,0,0,0.2)] dark:bg-[#111B21]"
          >
            <h2
              id="distribution-confirm-title"
              className="text-lg font-semibold text-ink"
            >
              Confirm automatic distribution
            </h2>
            <p className="mt-2 text-sm text-muted">
              Distribute eligible unassigned complaints in{" "}
              <span className="font-semibold text-ink">
                {selectedDepartment?.name}
              </span>
              ? Existing assignments will not be changed.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmationOpen(false)}
                disabled={loading}
                className="rounded-lg border border-line px-4 py-2 text-sm font-medium text-body hover:bg-gray-50 dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                type="button"
                className={BUTTON_CLASS}
                disabled={loading}
                onClick={handleDistribution}
              >
                Confirm distribution
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
