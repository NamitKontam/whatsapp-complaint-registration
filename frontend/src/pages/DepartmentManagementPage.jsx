import { useEffect, useState } from "react";
import {
  AlertCircle,
  Building2,
  ChevronLeft,
  ChevronRight,
  Inbox,
  LoaderCircle,
  Pencil,
  Plus,
  Search,
} from "lucide-react";
import DepartmentDetailsDialog from "../components/DepartmentDetailsDialog";
import DepartmentEntityDialog from "../components/DepartmentEntityDialog";
import { useAuth } from "../context/AuthContext";
import {
  createComplaintCategory,
  createDepartment,
  fetchActiveDepartmentMemberCount,
  fetchComplaintCategories,
  fetchDepartments,
  updateComplaintCategory,
  updateDepartment,
} from "../services/adminApi";
import {
  DEPARTMENT_MANAGEMENT_PAGE_SIZE,
  getDepartmentManagementErrorMessage,
  getManagementContentState,
} from "../utils/departmentManagement";

const INITIAL_FILTERS = {
  page: 1,
  search: "",
  status: "",
};

const TABLE_CLASS =
  "w-full min-w-[860px] divide-y divide-line text-left text-sm";
const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]";
const BUTTON_CLASS =
  "inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50";

export default function DepartmentManagementPage() {
  const { token, logout } = useAuth();
  const [activeTab, setActiveTab] = useState("departments");
  const [departmentFilters, setDepartmentFilters] = useState(INITIAL_FILTERS);
  const [categoryFilters, setCategoryFilters] = useState(INITIAL_FILTERS);
  const [departmentSearch, setDepartmentSearch] = useState("");
  const [categorySearch, setCategorySearch] = useState("");
  const [departmentItems, setDepartmentItems] = useState([]);
  const [departmentCounts, setDepartmentCounts] = useState({});
  const [departmentTotal, setDepartmentTotal] = useState(0);
  const [departmentLoading, setDepartmentLoading] = useState(true);
  const [departmentLoaded, setDepartmentLoaded] = useState(false);
  const [departmentError, setDepartmentError] = useState(null);
  const [categoryItems, setCategoryItems] = useState([]);
  const [categoryTotal, setCategoryTotal] = useState(0);
  const [categoryLoading, setCategoryLoading] = useState(true);
  const [categoryLoaded, setCategoryLoaded] = useState(false);
  const [categoryError, setCategoryError] = useState(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [entityDialog, setEntityDialog] = useState(null);
  const [selectedDepartment, setSelectedDepartment] = useState(null);
  const [successMessage, setSuccessMessage] = useState("");

  const departmentPageCount = Math.max(
    1,
    Math.ceil(departmentTotal / DEPARTMENT_MANAGEMENT_PAGE_SIZE)
  );
  const categoryPageCount = Math.max(
    1,
    Math.ceil(categoryTotal / DEPARTMENT_MANAGEMENT_PAGE_SIZE)
  );
  const departmentContentState = getManagementContentState({
    loading: departmentLoading,
    error: departmentError,
    items: departmentItems,
  });
  const categoryContentState = getManagementContentState({
    loading: categoryLoading,
    error: categoryError,
    items: categoryItems,
  });

  useEffect(() => {
    const timerId = setTimeout(() => {
      setDepartmentFilters((current) => ({
        ...current,
        page: 1,
        search: departmentSearch,
      }));
    }, 250);
    return () => clearTimeout(timerId);
  }, [departmentSearch]);

  useEffect(() => {
    const timerId = setTimeout(() => {
      setCategoryFilters((current) => ({
        ...current,
        page: 1,
        search: categorySearch,
      }));
    }, 250);
    return () => clearTimeout(timerId);
  }, [categorySearch]);

  useEffect(() => {
    if (activeTab !== "departments") return undefined;
    let active = true;
    setDepartmentLoading(true);
    setDepartmentError(null);
    fetchDepartments(token, {
      page: departmentFilters.page,
      pageSize: DEPARTMENT_MANAGEMENT_PAGE_SIZE,
      search: departmentFilters.search.trim() || undefined,
      isActive:
        departmentFilters.status === ""
          ? undefined
          : departmentFilters.status === "active",
    })
      .then(async (response) => {
        const counts = await Promise.all(
          response.items.map(async (department) => [
            department.id,
            await fetchActiveDepartmentMemberCount(token, department.id),
          ])
        );
        if (!active) return;
        setDepartmentItems(response.items);
        setDepartmentTotal(response.total);
        setDepartmentCounts(Object.fromEntries(counts));
        setDepartmentLoaded(true);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setDepartmentError(
          getDepartmentManagementErrorMessage(
            requestError,
            "Unable to load departments."
          )
        );
      })
      .finally(() => {
        if (active) setDepartmentLoading(false);
      });

    return () => {
      active = false;
    };
  }, [
    activeTab,
    departmentFilters,
    logout,
    refreshVersion,
    token,
  ]);

  useEffect(() => {
    if (activeTab !== "categories") return undefined;
    let active = true;
    setCategoryLoading(true);
    setCategoryError(null);
    fetchComplaintCategories(token, {
      page: categoryFilters.page,
      pageSize: DEPARTMENT_MANAGEMENT_PAGE_SIZE,
      search: categoryFilters.search.trim() || undefined,
      isActive:
        categoryFilters.status === ""
          ? undefined
          : categoryFilters.status === "active",
    })
      .then((response) => {
        if (!active) return;
        setCategoryItems(response.items);
        setCategoryTotal(response.total);
        setCategoryLoaded(true);
      })
      .catch((requestError) => {
        if (!active) return;
        if (
          requestError.status === 401 ||
          requestError.message === "UNAUTHORIZED"
        ) {
          logout();
        }
        setCategoryError(
          getDepartmentManagementErrorMessage(
            requestError,
            "Unable to load complaint categories."
          )
        );
      })
      .finally(() => {
        if (active) setCategoryLoading(false);
      });

    return () => {
      active = false;
    };
  }, [activeTab, categoryFilters, logout, refreshVersion, token]);

  useEffect(() => {
    if (departmentLoaded && departmentFilters.page > departmentPageCount) {
      setDepartmentFilters((current) => ({
        ...current,
        page: departmentPageCount,
      }));
    }
  }, [departmentFilters.page, departmentLoaded, departmentPageCount]);

  useEffect(() => {
    if (categoryLoaded && categoryFilters.page > categoryPageCount) {
      setCategoryFilters((current) => ({
        ...current,
        page: categoryPageCount,
      }));
    }
  }, [categoryFilters.page, categoryLoaded, categoryPageCount]);

  async function saveEntity(payload) {
    if (entityDialog.type === "department") {
      if (entityDialog.record) {
        await updateDepartment(
          token,
          entityDialog.record.id,
          payload
        );
      } else {
        await createDepartment(token, payload);
      }
    } else if (entityDialog.record) {
      await updateComplaintCategory(
        token,
        entityDialog.record.id,
        payload
      );
    } else {
      await createComplaintCategory(token, payload);
    }
  }

  function entitySaved() {
    const entityType = entityDialog?.type;
    setEntityDialog(null);
    setSuccessMessage(
      entityDialog?.record
        ? `${entityType === "category" ? "Category" : "Department"} updated.`
        : `${entityType === "category" ? "Category" : "Department"} created.`
    );
    setRefreshVersion((version) => version + 1);
  }

  return (
    <div className="min-w-0 w-full space-y-5">
      <section className="flex flex-col gap-4 rounded-xl border border-line bg-white p-5 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Building2
              className="h-5 w-5 text-wa-teal dark:text-wa-green"
              aria-hidden="true"
            />
            <h2 className="text-xl font-semibold text-ink">
              Department Management
            </h2>
          </div>
          <p className="mt-1 text-sm text-muted">
            Manage departments, Admin memberships, and complaint categories.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setSuccessMessage("");
            setEntityDialog({
              type: activeTab === "categories" ? "category" : "department",
              record: null,
            });
          }}
          className={`${BUTTON_CLASS} w-full sm:w-auto`}
        >
          <Plus className="h-4 w-4" aria-hidden="true" />
          Create {activeTab === "categories" ? "Category" : "Department"}
        </button>
      </section>

      {successMessage && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center justify-between gap-3 rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-900 dark:border-green-900 dark:bg-green-950/30 dark:text-green-100"
        >
          <span>{successMessage}</span>
          <button
            type="button"
            onClick={() => setSuccessMessage("")}
            className="shrink-0 rounded px-2 py-1 font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
            aria-label="Dismiss success message"
          >
            Dismiss
          </button>
        </div>
      )}

      <div
        role="tablist"
        aria-label="Department management sections"
        className="flex gap-1 border-b border-line"
      >
        {[
          { id: "departments", label: "Departments" },
          { id: "categories", label: "Categories" },
        ].map((tab) => (
          <button
            key={tab.id}
            id={`${tab.id}-tab`}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            aria-controls={`${tab.id}-panel`}
            onClick={() => setActiveTab(tab.id)}
            className={`-mb-px border-b-2 px-4 py-3 text-sm font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal ${
              activeTab === tab.id
                ? "border-wa-teal text-wa-teal-dark dark:text-wa-green"
                : "border-transparent text-muted hover:text-body"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "departments" ? (
        <section
          id="departments-panel"
          role="tabpanel"
          aria-labelledby="departments-tab"
          className="space-y-4"
        >
          <ManagementFilters
            search={departmentSearch}
            onSearch={(search) => setDepartmentSearch(search)}
            status={departmentFilters.status}
            onStatus={(status) =>
              setDepartmentFilters((current) => ({
                ...current,
                page: 1,
                status,
              }))
            }
            searchLabel="Search departments"
          />
          {departmentError && departmentItems.length > 0 && (
            <ErrorBanner
              message={departmentError}
              onRetry={() => setRefreshVersion((version) => version + 1)}
            />
          )}
          <ManagementTableHeader
            title="Departments"
            total={departmentTotal}
            isLoading={departmentLoading && departmentItems.length > 0}
          />
          <section className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
            <div className="overflow-x-auto">
              <table className={TABLE_CLASS}>
                <caption className="sr-only">Department list</caption>
                <colgroup>
                  <col style={{ width: "22%" }} />
                  <col style={{ width: "34%" }} />
                  <col style={{ width: "13%" }} />
                  <col style={{ width: "13%" }} />
                  <col style={{ width: "18%" }} />
                </colgroup>
                <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
                  <tr>
                    <th scope="col" className="px-4 py-3.5">
                      Department
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Description
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Active members
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3.5 text-right">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
                  {departmentContentState !== "content" ? (
                    <DepartmentManagementStateRow
                      state={departmentContentState}
                      colSpan={5}
                      message={departmentError}
                      emptyTitle={
                        departmentFilters.search ||
                        departmentFilters.status
                          ? "No departments match these filters"
                          : "No departments yet"
                      }
                      emptyMessage="Create a department to begin configuring Admin membership and categories."
                      onRetry={() =>
                        setRefreshVersion((version) => version + 1)
                      }
                    />
                  ) : (
                    departmentItems.map((department) => (
                      <tr
                        key={department.id}
                        className="transition hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
                      >
                        <td className="px-4 py-3.5 font-medium text-ink">
                          {department.name}
                        </td>
                        <td className="max-w-0 px-4 py-3.5 text-body">
                          <span
                            className="block truncate"
                            title={department.description || ""}
                          >
                            {department.description || "—"}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 text-body">
                          {departmentLoading
                            ? "…"
                            : departmentCounts[department.id] ?? 0}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5">
                          <StatusBadge active={department.is_active} />
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 text-right">
                          <div className="inline-flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => {
                                setSuccessMessage("");
                                setSelectedDepartment(department);
                              }}
                              className="rounded-lg px-2.5 py-1.5 text-xs font-semibold text-wa-teal transition hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:text-wa-green dark:hover:bg-white/10"
                            >
                              Manage
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setSuccessMessage("");
                                setEntityDialog({
                                  type: "department",
                                  record: department,
                                });
                              }}
                              aria-label={`Edit ${department.name}`}
                              className="rounded-lg p-2 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10 dark:hover:text-wa-green"
                            >
                              <Pencil
                                className="h-4 w-4"
                                aria-hidden="true"
                              />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            <Pagination
              page={departmentFilters.page}
              pageCount={departmentPageCount}
              total={departmentTotal}
              pageSize={DEPARTMENT_MANAGEMENT_PAGE_SIZE}
              onPageChange={(page) =>
                setDepartmentFilters((current) => ({ ...current, page }))
              }
              disabled={departmentLoading}
              label="Departments"
            />
          </section>
        </section>
      ) : (
        <section
          id="categories-panel"
          role="tabpanel"
          aria-labelledby="categories-tab"
          className="space-y-4"
        >
          <ManagementFilters
            search={categorySearch}
            onSearch={(search) => setCategorySearch(search)}
            status={categoryFilters.status}
            onStatus={(status) =>
              setCategoryFilters((current) => ({
                ...current,
                page: 1,
                status,
              }))
            }
            searchLabel="Search categories"
          />
          {categoryError && categoryItems.length > 0 && (
            <ErrorBanner
              message={categoryError}
              onRetry={() => setRefreshVersion((version) => version + 1)}
            />
          )}
          <ManagementTableHeader
            title="Complaint categories"
            total={categoryTotal}
            isLoading={categoryLoading && categoryItems.length > 0}
          />
          <section className="overflow-hidden rounded-xl border border-line bg-white shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21]">
            <div className="overflow-x-auto">
              <table className={TABLE_CLASS}>
                <caption className="sr-only">Complaint category list</caption>
                <colgroup>
                  <col style={{ width: "20%" }} />
                  <col style={{ width: "20%" }} />
                  <col style={{ width: "30%" }} />
                  <col style={{ width: "13%" }} />
                  <col style={{ width: "17%" }} />
                </colgroup>
                <thead className="border-b border-line bg-[#DDF3E8] text-xs font-semibold uppercase tracking-wider text-wa-teal-dark dark:bg-[#182229] dark:text-wa-green">
                  <tr>
                    <th scope="col" className="px-4 py-3.5">
                      Category
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Slug
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Description
                    </th>
                    <th scope="col" className="px-4 py-3.5">
                      Status
                    </th>
                    <th scope="col" className="px-4 py-3.5 text-right">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line bg-white dark:bg-[#111B21]">
                  {categoryContentState !== "content" ? (
                    <DepartmentManagementStateRow
                      state={categoryContentState}
                      colSpan={5}
                      message={categoryError}
                      emptyTitle={
                        categoryFilters.search || categoryFilters.status
                          ? "No categories match these filters"
                          : "No categories yet"
                      }
                      emptyMessage="Create a complaint category when the category list is finalized."
                      onRetry={() =>
                        setRefreshVersion((version) => version + 1)
                      }
                    />
                  ) : (
                    categoryItems.map((category) => (
                      <tr
                        key={category.id}
                        className="transition hover:bg-[#E7F8EE] dark:hover:bg-[#1F2C33]"
                      >
                        <td className="px-4 py-3.5 font-medium text-ink">
                          {category.name}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 font-mono text-xs text-body">
                          {category.slug}
                        </td>
                        <td className="max-w-0 px-4 py-3.5 text-body">
                          <span
                            className="block truncate"
                            title={category.description || ""}
                          >
                            {category.description || "—"}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5">
                          <StatusBadge active={category.is_active} />
                        </td>
                        <td className="whitespace-nowrap px-4 py-3.5 text-right">
                          <button
                            type="button"
                            onClick={() => {
                              setSuccessMessage("");
                              setEntityDialog({
                                type: "category",
                                record: category,
                              });
                            }}
                            aria-label={`Edit ${category.name}`}
                            className="rounded-lg p-2 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:hover:bg-white/10 dark:hover:text-wa-green"
                          >
                            <Pencil
                              className="h-4 w-4"
                              aria-hidden="true"
                            />
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
            <Pagination
              page={categoryFilters.page}
              pageCount={categoryPageCount}
              total={categoryTotal}
              pageSize={DEPARTMENT_MANAGEMENT_PAGE_SIZE}
              onPageChange={(page) =>
                setCategoryFilters((current) => ({ ...current, page }))
              }
              disabled={categoryLoading}
              label="Categories"
            />
          </section>
        </section>
      )}

      {entityDialog && (
        <DepartmentEntityDialog
          open={Boolean(entityDialog)}
          type={entityDialog.type}
          record={entityDialog.record}
          onClose={() => setEntityDialog(null)}
          onSubmit={saveEntity}
          onUnauthorized={logout}
          onSuccess={entitySaved}
        />
      )}

      {selectedDepartment && (
        <DepartmentDetailsDialog
          open={Boolean(selectedDepartment)}
          department={selectedDepartment}
          token={token}
          onClose={() => setSelectedDepartment(null)}
          onEditDepartment={(department) => {
            setSelectedDepartment(null);
            setEntityDialog({ type: "department", record: department });
          }}
          onUnauthorized={logout}
          onDataChanged={() =>
            setRefreshVersion((version) => version + 1)
          }
          onSuccess={setSuccessMessage}
        />
      )}
    </div>
  );

}

export function DepartmentManagementStateRow({
  state,
  colSpan,
  message,
  emptyTitle,
  emptyMessage,
  onRetry,
}) {
  if (state === "loading") {
    return (
      <tr>
        <td colSpan={colSpan} className="px-4 py-10 text-center">
          <span
            role="status"
            aria-live="polite"
            className="inline-flex items-center gap-2 text-sm text-muted"
          >
            <LoaderCircle
              className="h-5 w-5 animate-spin text-wa-teal"
              aria-hidden="true"
            />
            Loading…
          </span>
        </td>
      </tr>
    );
  }
  if (state === "error") {
    return (
      <tr>
        <td colSpan={colSpan} className="px-4 py-12 text-center">
          <div className="flex flex-col items-center gap-3 text-muted">
            <AlertCircle
              className="h-8 w-8 text-red-500"
              aria-hidden="true"
            />
            <p role="alert" className="text-sm font-medium text-ink">
              {message || "Unable to load data."}
            </p>
            <button
              type="button"
              onClick={onRetry}
              className="rounded-lg px-3 py-1.5 text-sm font-semibold text-wa-teal underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:text-wa-green"
            >
              Try again
            </button>
          </div>
        </td>
      </tr>
    );
  }
  if (state === "empty") {
    return (
      <tr>
        <td colSpan={colSpan} className="px-4 py-12 text-center">
          <div className="flex flex-col items-center gap-2 text-muted">
            <Inbox className="h-8 w-8" aria-hidden="true" />
            <p className="text-sm font-medium text-ink">{emptyTitle}</p>
            <p className="max-w-md text-xs">{emptyMessage}</p>
          </div>
        </td>
      </tr>
    );
  }
  return null;
}

function ManagementFilters({
  search,
  onSearch,
  status,
  onStatus,
  searchLabel,
}) {
  return (
    <section
      aria-label={`${searchLabel} and status filters`}
      className="grid grid-cols-1 gap-3 rounded-xl border border-line bg-white p-4 shadow-[0_2px_8px_rgba(7,94,84,0.10)] dark:bg-[#111B21] sm:grid-cols-[minmax(0,1fr)_220px]"
    >
      <label className="relative">
        <span className="mb-1.5 block text-xs font-medium text-muted">
          {searchLabel}
        </span>
        <Search className="pointer-events-none absolute bottom-2.5 left-3 h-4 w-4 text-muted" />
        <input
          type="search"
          value={search}
          onChange={(event) => onSearch(event.target.value)}
          placeholder="Search by name"
          className={`${INPUT_CLASS} pl-9`}
        />
      </label>
      <label>
        <span className="mb-1.5 block text-xs font-medium text-muted">
          Status
        </span>
        <select
          value={status}
          onChange={(event) => onStatus(event.target.value)}
          className={INPUT_CLASS}
        >
          <option value="">All statuses</option>
          <option value="active">Active</option>
          <option value="inactive">Inactive</option>
        </select>
      </label>
    </section>
  );
}

function ManagementTableHeader({ title, total, isLoading }) {
  return (
    <div className="flex items-center justify-between gap-3 text-sm text-muted">
      <span>
        {title} <span className="text-xs">({total} total)</span>
      </span>
      {isLoading && (
        <span role="status" aria-live="polite" className="inline-flex items-center gap-2 text-xs">
          <LoaderCircle
            className="h-4 w-4 animate-spin text-wa-teal"
            aria-hidden="true"
          />
          Updating…
        </span>
      )}
    </div>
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

function ErrorBanner({ message, onRetry }) {
  return (
    <div
      role="alert"
      className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
    >
      <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
      <span>{message}</span>
      <button
        type="button"
        onClick={onRetry}
        className="ml-auto shrink-0 rounded px-2 py-1 font-semibold underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
      >
        Retry
      </button>
    </div>
  );
}

export function Pagination({
  page,
  pageCount,
  total,
  pageSize,
  onPageChange,
  disabled,
  label,
}) {
  const firstItem = total === 0 ? 0 : (page - 1) * pageSize + 1;
  const lastItem = Math.min(page * pageSize, total);
  return (
    <div className="flex flex-col gap-3 border-t border-line px-4 py-3 text-sm text-muted sm:flex-row sm:items-center sm:justify-between sm:px-5">
      <span>
        Showing {firstItem}–{lastItem} of {total}
      </span>
      <div className="flex items-center justify-between gap-2 sm:justify-end">
        <button
          type="button"
          disabled={page <= 1 || disabled}
          onClick={() => onPageChange(page - 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
        >
          <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          Previous
        </button>
        <span className="whitespace-nowrap text-xs font-medium text-ink">
          {label}: page {page} of {pageCount}
        </span>
        <button
          type="button"
          disabled={page >= pageCount || disabled}
          onClick={() => onPageChange(page + 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-line bg-white px-3 py-1.5 text-xs font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
        >
          Next
          <ChevronRight className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
