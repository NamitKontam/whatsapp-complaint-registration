import { useEffect, useRef, useState } from "react";
import {
  assignComplaint,
  classifyComplaint,
  fetchAllDepartmentMembers,
  fetchDepartmentCategories,
} from "../services/adminApi";
import {
  canRouteComplaint,
  getActiveDepartmentCategories,
  getCurrentEligibleAdminId,
  getComplaintRoutingErrorMessage,
  getEligibleDepartmentMembers,
} from "../utils/complaintRouting";

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-[#182229]";
const BUTTON_CLASS =
  "inline-flex items-center justify-center rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-50";

export default function ComplaintRoutingDialog({
  complaint,
  departments,
  token,
  onClose,
  onRefresh,
  onSuccess,
  onUnauthorized,
}) {
  const [departmentId, setDepartmentId] = useState(
    departments.some((department) => department.id === complaint.department_id)
      ? complaint.department_id
      : ""
  );
  const [categoryId, setCategoryId] = useState(complaint.category_id || "");
  const [adminId, setAdminId] = useState(complaint.assigned_admin_id || "");
  const [categories, setCategories] = useState([]);
  const [members, setMembers] = useState([]);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [savingClassification, setSavingClassification] = useState(false);
  const [savingAssignment, setSavingAssignment] = useState(false);
  const [error, setError] = useState("");
  const [errorSource, setErrorSource] = useState(null);
  const [retryCount, setRetryCount] = useState(0);
  const classificationSubmissionLock = useRef(false);
  const assignmentSubmissionLock = useRef(false);

  const selectedDepartment = departments.find(
    (department) => department.id === departmentId
  );
  const currentDepartment = departments.find(
    (department) => department.id === complaint.department_id
  );
  const eligibleCategories = getActiveDepartmentCategories(categories);
  const eligibleMembers = getEligibleDepartmentMembers(members);
  const canEditRouting = canRouteComplaint(complaint.status);
  const isClassified = Boolean(
    complaint.department_id && complaint.category_id
  );
  const assignmentDepartmentIsCurrent =
    isClassified && departmentId === complaint.department_id;

  useEffect(() => {
    if (
      !departmentId &&
      departments.some(
        (department) => department.id === complaint.department_id
      )
    ) {
      setDepartmentId(complaint.department_id);
    }
  }, [complaint.department_id, departmentId, departments]);

  useEffect(() => {
    if (!departmentId) {
      setCategories([]);
      setMembers([]);
      setCategoryId("");
      setAdminId("");
      return undefined;
    }

    let active = true;
    setLoadingOptions(true);
    setError("");
    setErrorSource(null);
    Promise.all([
      fetchDepartmentCategories(token, departmentId),
      fetchAllDepartmentMembers(token, departmentId),
    ])
      .then(([mappingResponse, loadedMembers]) => {
        if (!active) return;
        const loadedCategories = mappingResponse.items || [];
        const availableCategories =
          getActiveDepartmentCategories(loadedCategories);
        const loadedEligibleMembers =
          getEligibleDepartmentMembers(loadedMembers);
        setCategories(loadedCategories);
        setMembers(loadedMembers);
        setCategoryId((current) => {
          if (availableCategories.some((category) => category.id === current)) {
            return current;
          }
          if (
            departmentId === complaint.department_id &&
            availableCategories.some(
              (category) => category.id === complaint.category_id
            )
          ) {
            return complaint.category_id;
          }
          return "";
        });
        setAdminId(
          departmentId === complaint.department_id
            ? getCurrentEligibleAdminId(
                loadedEligibleMembers,
                complaint.assigned_admin_id
              )
            : ""
        );
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          onUnauthorized?.();
        }
        setError(
          getComplaintRoutingErrorMessage(
            requestError,
            "Unable to load routing options."
          )
        );
        setErrorSource("options");
        setCategories([]);
        setMembers([]);
      })
      .finally(() => {
        if (active) setLoadingOptions(false);
      });

    return () => {
      active = false;
    };
  }, [
    complaint.assigned_admin_id,
    complaint.category_id,
    complaint.department_id,
    departmentId,
    onUnauthorized,
    retryCount,
    token,
  ]);

  async function handleClassificationSubmit(event) {
    event.preventDefault();
    if (
      classificationSubmissionLock.current ||
      !canEditRouting ||
      !selectedDepartment?.is_active ||
      !eligibleCategories.some((category) => category.id === categoryId)
    ) {
      return;
    }

    classificationSubmissionLock.current = true;
    setSavingClassification(true);
    setError("");
    setErrorSource("mutation");
    try {
      await classifyComplaint(token, complaint.id, departmentId, categoryId);
      onSuccess("Complaint classification saved.");
      onRefresh();
      onClose();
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
          "Unable to classify complaint."
        )
      );
    } finally {
      classificationSubmissionLock.current = false;
      setSavingClassification(false);
    }
  }

  async function handleAssignmentSubmit(event) {
    event.preventDefault();
    if (
      assignmentSubmissionLock.current ||
      !canEditRouting ||
      !assignmentDepartmentIsCurrent ||
      !eligibleMembers.some((member) => member.admin_id === adminId)
    ) {
      return;
    }

    assignmentSubmissionLock.current = true;
    setSavingAssignment(true);
    setError("");
    setErrorSource("mutation");
    try {
      await assignComplaint(token, complaint.id, adminId);
      onSuccess("Responsible Admin assignment saved.");
      onRefresh();
      onClose();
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
          "Unable to assign complaint."
        )
      );
    } finally {
      assignmentSubmissionLock.current = false;
      setSavingAssignment(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4">
      <section
        role="dialog"
        aria-modal="true"
        aria-labelledby="routing-dialog-title"
        className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-line bg-white p-5 shadow-[0_10px_40px_rgba(0,0,0,0.2)] dark:bg-[#111B21] sm:p-6"
      >
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="routing-dialog-title" className="text-lg font-semibold text-ink">
              Route {complaint.complaint_number}
            </h2>
            <p className="mt-1 text-sm text-muted">
              Classification and assignment do not change complaint status.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            disabled={savingClassification || savingAssignment}
            className="rounded-lg border border-line px-3 py-1.5 text-sm font-medium text-body hover:bg-gray-50 dark:hover:bg-white/10"
          >
            Close
          </button>
        </div>

        {error && (
          <div role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            <p>{error}</p>
            {errorSource === "options" && (
              <button
                type="button"
                onClick={() => setRetryCount((count) => count + 1)}
                className="mt-2 font-semibold underline"
              >
                Retry loading options
              </button>
            )}
          </div>
        )}

        {!canEditRouting && (
          <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            Routing is available only for submitted or under-review complaints.
          </p>
        )}

        <form onSubmit={handleClassificationSubmit} className="mt-5 space-y-4">
          <div className="rounded-xl border border-line p-4">
            <h3 className="font-semibold text-ink">
              {isClassified ? "Classification" : "Classify complaint"}
            </h3>
            <p className="mt-1 text-sm text-muted">
              Current: {complaint.department_name || "Unclassified"}
              {complaint.category_name ? ` · ${complaint.category_name}` : ""}
            </p>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
              <label className="text-sm font-medium text-body">
                Department
                <select
                  aria-label="Classification department"
                  className={`${INPUT_CLASS} mt-1`}
                  value={departmentId}
                  onChange={(event) => {
                    setDepartmentId(event.target.value);
                    setCategoryId("");
                    setAdminId("");
                    setCategories([]);
                    setMembers([]);
                    setLoadingOptions(Boolean(event.target.value));
                    setError("");
                    setErrorSource(null);
                  }}
                  disabled={!canEditRouting || loadingOptions}
                  required
                >
                  <option value="">Select department</option>
                  {departments.map((department) => (
                    <option key={department.id} value={department.id}>
                      {department.name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-sm font-medium text-body">
                Category
                <select
                  aria-label="Complaint category"
                  className={`${INPUT_CLASS} mt-1`}
                  value={categoryId}
                  onChange={(event) => setCategoryId(event.target.value)}
                  disabled={
                    !canEditRouting ||
                    !departmentId ||
                    loadingOptions ||
                    eligibleCategories.length === 0
                  }
                  required
                >
                  <option value="">
                    {loadingOptions
                      ? "Loading categories..."
                      : "Select category"}
                  </option>
                  {eligibleCategories.map((category) => (
                    <option key={category.id} value={category.id}>
                      {category.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {departmentId && !loadingOptions && eligibleCategories.length === 0 && (
              <p className="mt-2 text-sm text-amber-800">
                This department has no active categories available.
              </p>
            )}
            <div className="mt-4 flex justify-end">
              <button
                type="submit"
                className={BUTTON_CLASS}
                disabled={
                  !canEditRouting ||
                  loadingOptions ||
                  !selectedDepartment?.is_active ||
                  !eligibleCategories.some(
                    (category) => category.id === categoryId
                  ) ||
                  savingClassification ||
                  (departmentId === complaint.department_id &&
                    categoryId === complaint.category_id)
                }
              >
                {savingClassification ? "Saving..." : "Save classification"}
              </button>
            </div>
          </div>
        </form>

        <form onSubmit={handleAssignmentSubmit} className="mt-4 rounded-xl border border-line p-4">
          <h3 className="font-semibold text-ink">Responsible Admin</h3>
          <p className="mt-1 text-sm text-muted">
            Current: {complaint.assigned_admin_name || "Unassigned"}
            {complaint.department_name ? ` · ${complaint.department_name}` : ""}
          </p>
          {!isClassified ? (
            <p className="mt-3 text-sm text-muted">
              Classify this complaint before assigning a responsible Admin.
            </p>
          ) : !currentDepartment ? (
            <p className="mt-3 text-sm text-amber-800">
              The current department is inactive or unavailable. Assignment is disabled.
            </p>
          ) : (
            <>
              {departmentId !== complaint.department_id && (
                <p className="mt-3 text-sm text-amber-800">
                  Save the selected classification before changing the assignment.
                </p>
              )}
              <label className="mt-4 block text-sm font-medium text-body">
                Active department member
                <select
                  aria-label="Responsible Admin"
                  className={`${INPUT_CLASS} mt-1`}
                  value={adminId}
                  onChange={(event) => setAdminId(event.target.value)}
                  disabled={
                    !canEditRouting ||
                    !assignmentDepartmentIsCurrent ||
                    loadingOptions ||
                    eligibleMembers.length === 0
                  }
                >
                  <option value="">
                    {loadingOptions
                      ? "Loading department members..."
                      : eligibleMembers.length === 0
                        ? "No eligible Admins"
                        : "Select Admin"}
                  </option>
                  {eligibleMembers.map((member) => (
                    <option key={member.admin_id} value={member.admin_id}>
                      {member.name}
                    </option>
                  ))}
                </select>
              </label>
              {eligibleMembers.length === 0 && !loadingOptions && (
                <p className="mt-2 text-sm text-amber-800">
                  No active regular Admins with active membership are available.
                </p>
              )}
              <div className="mt-4 flex justify-end">
                <button
                  type="submit"
                  className={BUTTON_CLASS}
                  disabled={
                    !canEditRouting ||
                    !assignmentDepartmentIsCurrent ||
                    loadingOptions ||
                    !eligibleMembers.some((member) => member.admin_id === adminId) ||
                    savingAssignment ||
                    adminId === complaint.assigned_admin_id
                  }
                >
                  {savingAssignment
                    ? "Saving..."
                    : complaint.assigned_admin_id
                      ? "Reassign Admin"
                      : "Assign Admin"}
                </button>
              </div>
            </>
          )}
        </form>
      </section>
    </div>
  );
}
