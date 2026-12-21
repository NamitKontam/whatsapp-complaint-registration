export const DEPARTMENT_MANAGEMENT_PAGE_SIZE = 10;

const SLUG_PATTERN = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function getManagementContentState({
  loading,
  error,
  items,
}) {
  if (loading && items.length === 0) return "loading";
  if (error && items.length === 0) return "error";
  if (items.length === 0) return "empty";
  return "content";
}

export function getAvailableAdminPage({
  admins,
  members,
  page,
  pageSize,
}) {
  const memberIds = new Set(members.map((member) => member.admin_id));
  const availableAdmins = admins.filter((admin) => !memberIds.has(admin.id));
  const pageCount = Math.max(1, Math.ceil(availableAdmins.length / pageSize));
  const currentPage = Math.min(Math.max(page, 1), pageCount);
  const offset = (currentPage - 1) * pageSize;

  return {
    items: availableAdmins.slice(offset, offset + pageSize),
    total: availableAdmins.length,
    page: currentPage,
    pageCount,
  };
}

export function validateDepartmentForm(values) {
  const errors = {};
  const name = typeof values.name === "string" ? values.name.trim() : "";

  if (!name) {
    errors.name = "Department name is required.";
  } else if (name.length > 255) {
    errors.name = "Department name must be 255 characters or fewer.";
  }

  return errors;
}

export function validateCategoryForm(values) {
  const errors = {};
  const name = typeof values.name === "string" ? values.name.trim() : "";
  const slug =
    typeof values.slug === "string" ? values.slug.trim().toLowerCase() : "";

  if (!name) {
    errors.name = "Category name is required.";
  } else if (name.length > 255) {
    errors.name = "Category name must be 255 characters or fewer.";
  }

  if (!slug) {
    errors.slug = "Category slug is required.";
  } else if (slug.length > 100) {
    errors.slug = "Category slug must be 100 characters or fewer.";
  } else if (!SLUG_PATTERN.test(slug)) {
    errors.slug =
      "Use lowercase letters, numbers, and single hyphens in the slug.";
  }

  return errors;
}

export function getDepartmentManagementErrorMessage(
  error,
  fallback = "The request could not be completed. Please try again."
) {
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to continue.";
  }
  if (error?.status === 403) {
    return error.message || "You do not have permission to manage departments.";
  }
  if (typeof error?.detail === "string" && error.detail) {
    return error.detail;
  }
  if (Array.isArray(error?.detail)) {
    const firstError = error.detail.find(
      (item) => typeof item?.msg === "string"
    );
    if (firstError) return firstError.msg;
  }
  if (
    typeof error?.message === "string" &&
    error.message !== "Request failed (422)"
  ) {
    return error.message;
  }
  return fallback;
}

export function buildDepartmentPayload(values, existing = null) {
  const payload = {};
  const name = values.name.trim();
  const description = values.description.trim() || null;

  if (!existing || name !== existing.name) payload.name = name;
  if (!existing || description !== (existing.description || null)) {
    payload.description = description;
  }
  if (existing && values.is_active !== existing.is_active) {
    payload.is_active = values.is_active;
  }
  return payload;
}

export function buildCategoryPayload(values, existing = null) {
  const payload = {};
  const name = values.name.trim();
  const slug = values.slug.trim().toLowerCase();
  const description = values.description.trim() || null;

  if (!existing || name !== existing.name) payload.name = name;
  if (!existing || slug !== existing.slug) payload.slug = slug;
  if (!existing || description !== (existing.description || null)) {
    payload.description = description;
  }
  if (!existing || values.is_active !== existing.is_active) {
    payload.is_active = values.is_active;
  }
  return payload;
}
