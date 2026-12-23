import { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  Pencil,
  Plus,
  RotateCw,
  Save,
  X,
} from "lucide-react";
import {
  addDepartmentMember,
  fetchAllAdminAccounts,
  fetchAllActiveComplaintCategories,
  fetchAllDepartmentMembers,
  fetchDepartmentCategories,
  updateDepartmentMember,
  replaceDepartmentCategories,
} from "../services/adminApi";
import {
  getAvailableAdminPage,
  getDepartmentManagementErrorMessage,
} from "../utils/departmentManagement";

const MEMBER_PAGE_SIZE = 10;
const ADMIN_PICKER_PAGE_SIZE = 20;

export default function DepartmentDetailsDialog({
  open,
  department,
  token,
  onClose,
  onEditDepartment,
  onUnauthorized,
  onDataChanged,
  onSuccess,
}) {
  const dialogRef = useRef(null);
  const [members, setMembers] = useState([]);
  const [categories, setCategories] = useState([]);
  const [mappings, setMappings] = useState([]);
  const [selectedCategoryIds, setSelectedCategoryIds] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryCount, setRetryCount] = useState(0);
  const [memberPage, setMemberPage] = useState(1);
  const [showAddAdmin, setShowAddAdmin] = useState(false);
  const [candidateSearch, setCandidateSearch] = useState("");
  const [candidatePage, setCandidatePage] = useState(1);
  const [candidateAccounts, setCandidateAccounts] = useState([]);
  const [candidateLoading, setCandidateLoading] = useState(false);
  const [candidateError, setCandidateError] = useState("");
  const [selectedAdminId, setSelectedAdminId] = useState("");
  const [addingMember, setAddingMember] = useState(false);
  const [membershipMutationId, setMembershipMutationId] = useState(null);
  const [pendingMember, setPendingMember] = useState(null);
  const [savingMappings, setSavingMappings] = useState(false);
  const [mappingError, setMappingError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  useEffect(() => {
    if (!open || !department) return undefined;
    let active = true;
    setLoading(true);
    setError("");
    setMappingError("");
    setSuccessMessage("");
    setShowAddAdmin(false);

    Promise.all([
      fetchAllDepartmentMembers(token, department.id),
      fetchAllActiveComplaintCategories(token),
      fetchDepartmentCategories(token, department.id),
    ])
      .then(([loadedMembers, loadedCategories, mappingResponse]) => {
        if (!active) return;
        const loadedMappings = mappingResponse.items || [];
        setMembers(loadedMembers);
        setCategories(loadedCategories);
        setMappings(loadedMappings);
        setSelectedCategoryIds(
          department.is_active
            ? loadedMappings
                .filter(
                  (mapping) =>
                    mapping.is_active && mapping.category_is_active
                )
                .map((mapping) => mapping.category_id)
            : []
        );
        setMemberPage(1);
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
          getDepartmentManagementErrorMessage(
            requestError,
            "Unable to load department details."
          )
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [department, onUnauthorized, open, retryCount, token]);

  useEffect(() => {
    if (!open || !department || !showAddAdmin) return undefined;
    let active = true;
    setCandidateLoading(true);
    setCandidateError("");
    setCandidateAccounts([]);
    const timerId = setTimeout(() => {
      fetchAllAdminAccounts(token, {
        search: candidateSearch.trim() || undefined,
        role: "ADMIN",
        isActive: true,
        sortBy: "name",
        sortOrder: "asc",
      })
        .then((accounts) => {
          if (!active) return;
          setCandidateAccounts(accounts);
          setSelectedAdminId("");
        })
        .catch((requestError) => {
          if (!active) return;
          if (
            requestError.status === 401 ||
            requestError.message === "UNAUTHORIZED"
          ) {
            onUnauthorized?.();
          }
          setCandidateError(
            getDepartmentManagementErrorMessage(
              requestError,
              "Unable to load eligible Admin accounts."
            )
          );
        })
        .finally(() => {
          if (active) setCandidateLoading(false);
        });
    }, 250);
    return () => {
      active = false;
      clearTimeout(timerId);
    };
  }, [
    candidateSearch,
    department,
    onUnauthorized,
    open,
    showAddAdmin,
    token,
  ]);

  const memberPageCount = Math.max(
    1,
    Math.ceil(members.length / MEMBER_PAGE_SIZE)
  );
  const visibleMembers = useMemo(
    () =>
      members.slice(
        (memberPage - 1) * MEMBER_PAGE_SIZE,
        memberPage * MEMBER_PAGE_SIZE
      ),
    [memberPage, members]
  );
  const {
    items: candidates,
    total: candidateTotal,
    page: visibleCandidatePage,
    pageCount: candidatePageCount,
  } = useMemo(
    () =>
      getAvailableAdminPage({
        admins: candidateAccounts,
        members,
        page: candidatePage,
        pageSize: ADMIN_PICKER_PAGE_SIZE,
      }),
    [candidateAccounts, candidatePage, members]
  );
  const historicalMappings = mappings.filter(
    (mapping) =>
      !mapping.is_active ||
      !mapping.category_is_active ||
      !department?.is_active
  );

  async function submitMembership(adminId) {
    if (!department || addingMember) return;
    setAddingMember(true);
    setCandidateError("");
    try {
      await addDepartmentMember(token, department.id, adminId);
      setShowAddAdmin(false);
      setSuccessMessage("Admin added to the department.");
      setRetryCount((count) => count + 1);
      onDataChanged?.();
      onSuccess?.("Admin added to the department.");
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        onUnauthorized?.();
      }
      setCandidateError(
        getDepartmentManagementErrorMessage(
          requestError,
          "Unable to add this Admin to the department."
        )
      );
    } finally {
      setAddingMember(false);
    }
  }

  async function setMembershipStatus(member, isActive) {
    if (!department || membershipMutationId) return;
    setMembershipMutationId(member.id);
    setError("");
    try {
      await updateDepartmentMember(
        token,
        department.id,
        member.admin_id,
        isActive
      );
      const message = isActive
        ? `${member.name} was added back to the department.`
        : `${member.name} was deactivated in the department.`;
      setSuccessMessage(message);
      setPendingMember(null);
      setRetryCount((count) => count + 1);
      onDataChanged?.();
      onSuccess?.(message);
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        onUnauthorized?.();
      }
      setError(
        getDepartmentManagementErrorMessage(
          requestError,
          "Unable to update this department membership."
        )
      );
      setPendingMember(null);
    } finally {
      setMembershipMutationId(null);
    }
  }

  function toggleCategory(categoryId) {
    setSelectedCategoryIds((current) =>
      current.includes(categoryId)
        ? current.filter((id) => id !== categoryId)
        : [...current, categoryId]
    );
    setMappingError("");
  }

  async function saveCategoryMappings() {
    if (!department || savingMappings) return;
    setSavingMappings(true);
    setMappingError("");
    const activeCategoryIds = new Set(categories.map((category) => category.id));
    const completeCategoryIds = [
      ...new Set(
        selectedCategoryIds.filter((id) => activeCategoryIds.has(id))
      ),
    ];
    try {
      const replacement = await replaceDepartmentCategories(
        token,
        department.id,
        completeCategoryIds
      );
      setMappings(replacement.items || []);
      setSelectedCategoryIds(
        department.is_active
          ? (replacement.items || [])
              .filter(
                (mapping) =>
                  mapping.is_active && mapping.category_is_active
              )
              .map((mapping) => mapping.category_id)
          : []
      );
      setSuccessMessage("Department categories were updated.");
      onSuccess?.("Department categories were updated.");
      fetchDepartmentCategories(token, department.id)
        .then((mappingResponse) => {
          setMappings(mappingResponse.items || []);
        })
        .catch((refreshError) => {
          if (
            refreshError.status === 401 ||
            refreshError.message === "UNAUTHORIZED"
          ) {
            onUnauthorized?.();
          }
          setMappingError(
            `Mappings were saved, but their history could not be refreshed. ${getDepartmentManagementErrorMessage(
              refreshError,
              "Refresh the department details to try again."
            )}`
          );
        });
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        onUnauthorized?.();
      }
      setMappingError(
        getDepartmentManagementErrorMessage(
          requestError,
          "Unable to update department categories."
        )
      );
    } finally {
      setSavingMappings(false);
    }
  }

  function closeDialog() {
    if (addingMember || membershipMutationId || savingMappings) return;
    onClose?.();
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="department-details-title"
      onCancel={(event) => {
        event.preventDefault();
        closeDialog();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
    >
      <div className="flex min-h-full items-start justify-center p-3 sm:p-6">
        <section className="my-auto w-full max-w-5xl rounded-xl border border-line bg-white shadow-[0_10px_30px_rgba(0,0,0,0.2)] dark:bg-[#111B21]">
          <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6">
            <div className="min-w-0">
              <h2
                id="department-details-title"
                className="truncate text-lg font-semibold text-ink"
              >
                {department?.name || "Department"}
              </h2>
              <p className="mt-1 text-sm text-muted">
                Manage department details, Admin members, and supported
                categories.
              </p>
            </div>
            <button
              type="button"
              onClick={closeDialog}
              aria-label="Close department management"
              className="rounded-lg p-1.5 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10 dark:hover:text-wa-green"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>

          <div className="max-h-[calc(100dvh-8rem)] space-y-5 overflow-y-auto p-4 sm:p-6">
            {successMessage && (
              <p
                role="status"
                aria-live="polite"
                className="rounded-lg border border-green-200 bg-green-50 px-3 py-2.5 text-sm text-green-900 dark:border-green-900 dark:bg-green-950/30 dark:text-green-100"
              >
                {successMessage}
              </p>
            )}

            {loading ? (
              <div
                role="status"
                aria-live="polite"
                className="flex items-center justify-center gap-2 rounded-xl border border-line p-10 text-sm text-muted"
              >
                <LoaderCircle
                  className="h-5 w-5 animate-spin text-wa-teal"
                  aria-hidden="true"
                />
                Loading department details…
              </div>
            ) : error ? (
              <div
                role="alert"
                className="flex flex-col items-center gap-3 rounded-xl border border-red-200 bg-red-50 p-8 text-center text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
              >
                <AlertCircle className="h-7 w-7" aria-hidden="true" />
                <p>{error}</p>
                <button
                  type="button"
                  onClick={() => setRetryCount((count) => count + 1)}
                  className="inline-flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-2 font-semibold text-body focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229]"
                >
                  <RotateCw className="h-4 w-4" aria-hidden="true" />
                  Try again
                </button>
              </div>
            ) : (
              <>
                <section className="rounded-xl border border-line p-4 sm:p-5">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-semibold text-ink">
                          Department information
                        </h3>
                        <StatusBadge active={department.is_active} />
                      </div>
                      <p className="mt-2 text-sm text-body">
                        {department.description || "No description provided."}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => onEditDepartment?.(department)}
                      className="inline-flex items-center gap-2 rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium text-body transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229] dark:hover:bg-white/10"
                    >
                      <Pencil className="h-4 w-4" aria-hidden="true" />
                      Edit
                    </button>
                  </div>
                </section>

                <section className="overflow-hidden rounded-xl border border-line">
                  <div className="flex flex-col gap-3 border-b border-line px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                    <div>
                      <h3 className="font-semibold text-ink">Members</h3>
                      <p className="mt-0.5 text-xs text-muted">
                        {members.filter((member) => member.is_active).length}{" "}
                        active of {members.length} membership
                        {members.length === 1 ? "" : "s"}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddAdmin((shown) => !shown);
                        setCandidateSearch("");
                        setCandidatePage(1);
                        setCandidateError("");
                      }}
                      disabled={!department.is_active || addingMember}
                      className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Plus className="h-4 w-4" aria-hidden="true" />
                      Add existing Admin
                    </button>
                  </div>

                  {!department.is_active && (
                    <p className="border-b border-line bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-100 sm:px-5">
                      This department is inactive. Memberships can be reviewed
                      or deactivated, but new or reactivated memberships are
                      unavailable.
                    </p>
                  )}

                  {showAddAdmin && (
                    <div className="space-y-3 border-b border-line bg-[#F7FAF8] p-4 dark:bg-[#182229] sm:p-5">
                      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)_auto] sm:items-end">
                        <label className="block">
                          <span className="mb-1.5 block text-xs font-medium text-muted">
                            Find active Admins
                          </span>
                          <input
                            type="search"
                            value={candidateSearch}
                            onChange={(event) => {
                              setCandidateSearch(event.target.value);
                              setCandidatePage(1);
                            }}
                            placeholder="Search name or email"
                            className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#111B21]"
                          />
                        </label>
                        <label className="block">
                          <span className="mb-1.5 block text-xs font-medium text-muted">
                            Eligible Admin account
                          </span>
                          <select
                            value={selectedAdminId}
                            onChange={(event) =>
                              setSelectedAdminId(event.target.value)
                            }
                            disabled={candidateLoading || candidateTotal === 0}
                            className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 disabled:opacity-60 dark:bg-[#111B21]"
                          >
                            <option value="">
                              {candidateLoading
                                ? "Loading Admins…"
                                : "Select an Admin"}
                            </option>
                            {candidates.map((candidate) => (
                              <option key={candidate.id} value={candidate.id}>
                                {candidate.name} — {candidate.email}
                              </option>
                            ))}
                          </select>
                        </label>
                        <button
                          type="button"
                          onClick={() => void submitMembership(selectedAdminId)}
                          disabled={
                            !selectedAdminId ||
                            candidateLoading ||
                            addingMember
                          }
                          className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-3 py-2.5 text-sm font-semibold text-white hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {addingMember && (
                            <LoaderCircle
                              className="h-4 w-4 animate-spin"
                              aria-hidden="true"
                            />
                          )}
                          {addingMember ? "Adding…" : "Add Admin"}
                        </button>
                      </div>
                      {candidateLoading && (
                        <p role="status" className="text-xs text-muted">
                          Loading eligible Admin accounts…
                        </p>
                      )}
                      {candidateError && (
                        <p
                          role="alert"
                          className="text-sm text-red-700 dark:text-red-300"
                        >
                          {candidateError}
                        </p>
                      )}
                      {!candidateLoading &&
                        !candidateError &&
                        candidates.length === 0 && (
                          <p className="text-sm text-muted">
                            No eligible Admin accounts found.
                          </p>
                        )}
                      {candidateTotal > ADMIN_PICKER_PAGE_SIZE && (
                        <Pagination
                          page={visibleCandidatePage}
                          pageCount={candidatePageCount}
                          onPageChange={setCandidatePage}
                          disabled={candidateLoading}
                          label="Eligible Admins"
                        />
                      )}
                    </div>
                  )}

                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[680px] divide-y divide-line text-left text-sm">
                      <caption className="sr-only">
                        Admin members of {department.name}
                      </caption>
                      <thead className="bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
                        <tr>
                          <th scope="col" className="px-4 py-3">
                            Name
                          </th>
                          <th scope="col" className="px-4 py-3">
                            Email
                          </th>
                          <th scope="col" className="px-4 py-3">
                            Membership
                          </th>
                          <th scope="col" className="px-4 py-3">
                            Admin account
                          </th>
                          <th scope="col" className="px-4 py-3 text-right">
                            Actions
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {members.length === 0 ? (
                          <tr>
                            <td
                              colSpan={5}
                              className="px-4 py-10 text-center text-sm text-muted"
                            >
                              No Admins have been added to this department.
                            </td>
                          </tr>
                        ) : (
                          visibleMembers.map((member) => (
                            <tr
                              key={member.id}
                              className="hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
                            >
                              <td className="whitespace-nowrap px-4 py-3 font-medium text-ink">
                                {member.name}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-body">
                                {member.email}
                              </td>
                              <td className="whitespace-nowrap px-4 py-3">
                                <StatusBadge active={member.is_active} />
                              </td>
                              <td className="whitespace-nowrap px-4 py-3">
                                <StatusBadge active={member.admin_is_active} />
                              </td>
                              <td className="whitespace-nowrap px-4 py-3 text-right">
                                <button
                                  type="button"
                                  onClick={() =>
                                    member.is_active
                                      ? setPendingMember(member)
                                      : void setMembershipStatus(member, true)
                                  }
                                  disabled={Boolean(membershipMutationId)}
                                  className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-wa-teal transition hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:text-wa-green dark:hover:bg-white/10"
                                >
                                  {membershipMutationId === member.id
                                    ? "Saving…"
                                    : member.is_active
                                      ? "Deactivate"
                                      : "Activate"}
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                  {members.length > MEMBER_PAGE_SIZE && (
                    <div className="border-t border-line px-4 py-3">
                      <Pagination
                        page={memberPage}
                        pageCount={memberPageCount}
                        onPageChange={setMemberPage}
                        disabled={Boolean(membershipMutationId)}
                        label="Members"
                      />
                    </div>
                  )}
                </section>

                <section className="rounded-xl border border-line">
                  <div className="flex flex-col gap-2 border-b border-line px-4 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                    <div>
                      <h3 className="font-semibold text-ink">
                        Supported categories
                      </h3>
                      <p className="mt-0.5 text-xs text-muted">
                        Select the complete set of active categories for this
                        department.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void saveCategoryMappings()}
                      disabled={
                        savingMappings ||
                        (!department.is_active &&
                          selectedCategoryIds.length > 0)
                      }
                      className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {savingMappings ? (
                        <LoaderCircle
                          className="h-4 w-4 animate-spin"
                          aria-hidden="true"
                        />
                      ) : (
                        <Save className="h-4 w-4" aria-hidden="true" />
                      )}
                      {savingMappings ? "Saving…" : "Save mappings"}
                    </button>
                  </div>
                  {!department.is_active && (
                    <p className="border-b border-line bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
                      This department is inactive. Clear existing selections
                      before saving; new mappings cannot be added.
                    </p>
                  )}
                  {mappingError && (
                    <p
                      role="alert"
                      className="mx-4 mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200 sm:mx-5"
                    >
                      {mappingError}
                    </p>
                  )}
                  {categories.length === 0 ? (
                    <p className="px-4 py-8 text-sm text-muted sm:px-5">
                      No active complaint categories are available.
                    </p>
                  ) : (
                    <div className="grid gap-x-6 gap-y-2 p-4 sm:grid-cols-2 sm:p-5 lg:grid-cols-3">
                      {categories.map((category) => (
                        <label
                          key={category.id}
                          className="flex min-w-0 items-start gap-2 rounded-lg border border-line px-3 py-2.5 text-sm hover:bg-wa-tint dark:hover:bg-white/5"
                        >
                          <input
                            type="checkbox"
                            checked={selectedCategoryIds.includes(category.id)}
                            onChange={() => toggleCategory(category.id)}
                            disabled={
                              !department.is_active ||
                              savingMappings ||
                              loading
                            }
                            className="mt-0.5 h-4 w-4 shrink-0 rounded border-line text-wa-teal focus:ring-wa-green"
                          />
                          <span className="min-w-0">
                            <span className="block truncate font-medium text-ink">
                              {category.name}
                            </span>
                            <span className="block truncate text-xs text-muted">
                              {category.slug}
                            </span>
                          </span>
                        </label>
                      ))}
                    </div>
                  )}
                  {historicalMappings.length > 0 && (
                    <div className="border-t border-line px-4 py-4 sm:px-5">
                      <h4 className="text-sm font-semibold text-body">
                        Inactive or historical mappings
                      </h4>
                      <ul className="mt-2 space-y-1 text-sm text-muted">
                        {historicalMappings.map((mapping) => (
                          <li
                            key={mapping.id}
                            className="flex flex-wrap items-center gap-x-2 gap-y-1"
                          >
                            <span>{mapping.category_name}</span>
                            {!mapping.is_active && (
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                Mapping inactive
                              </span>
                            )}
                            {!mapping.category_is_active && (
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                Category inactive
                              </span>
                            )}
                            {!department.is_active && (
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                Department inactive
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>
              </>
            )}
          </div>

          {pendingMember && (
            <div className="border-t border-line bg-amber-50 p-4 dark:bg-amber-950/30 sm:p-5">
              <div
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="deactivate-membership-title"
                aria-describedby="deactivate-membership-description"
                className="mx-auto max-w-2xl"
              >
                <h3
                  id="deactivate-membership-title"
                  className="text-sm font-semibold text-amber-950 dark:text-amber-100"
                >
                  Deactivate {pendingMember.name} in this department?
                </h3>
                <p
                  id="deactivate-membership-description"
                  className="mt-1 text-sm text-amber-900 dark:text-amber-100"
                >
                  This changes only the department membership. The Admin
                  account remains unchanged.
                </p>
                <div className="mt-3 flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setPendingMember(null)}
                    disabled={Boolean(membershipMutationId)}
                    className="rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium text-body focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229]"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void setMembershipStatus(pendingMember, false)
                    }
                    disabled={Boolean(membershipMutationId)}
                    className="rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:opacity-50"
                  >
                    {membershipMutationId ? "Saving…" : "Deactivate"}
                  </button>
                </div>
              </div>
            </div>
          )}

          <div className="flex justify-end border-t border-line px-5 py-4 sm:px-6">
            <button
              type="button"
              onClick={closeDialog}
              disabled={addingMember || Boolean(membershipMutationId) || savingMappings}
              className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
            >
              Close
            </button>
          </div>
        </section>
      </div>
    </dialog>
  );
}

function StatusBadge({ active }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
        active
          ? "bg-green-100 text-green-800 ring-green-600/20 dark:bg-green-900/40 dark:text-green-300"
          : "bg-slate-100 text-slate-700 ring-slate-600/15 dark:bg-slate-800 dark:text-slate-300"
      }`}
    >
      <span
        aria-hidden="true"
        className={`h-1.5 w-1.5 rounded-full ${
          active ? "bg-green-600" : "bg-slate-500"
        }`}
      />
      {active ? "Active" : "Inactive"}
    </span>
  );
}

function Pagination({ page, pageCount, onPageChange, disabled, label }) {
  return (
    <nav
      aria-label={`${label} pagination`}
      className="flex items-center justify-between gap-3 text-xs text-muted"
    >
      <span>
        Page {page} of {pageCount}
      </span>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={page <= 1 || disabled}
          onClick={() => onPageChange(page - 1)}
          aria-label={`Previous ${label.toLowerCase()} page`}
          className="rounded-lg border border-line bg-white p-1.5 text-body hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:bg-[#182229]"
        >
          <ChevronLeft className="h-4 w-4" aria-hidden="true" />
        </button>
        <button
          type="button"
          disabled={page >= pageCount || disabled}
          onClick={() => onPageChange(page + 1)}
          aria-label={`Next ${label.toLowerCase()} page`}
          className="rounded-lg border border-line bg-white p-1.5 text-body hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:bg-[#182229]"
        >
          <ChevronRight className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}
