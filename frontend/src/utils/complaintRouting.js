export function canManageComplaintRouting(role) {
  return role === "SUPER_ADMIN";
}

export function getActiveDepartmentCategories(mappings = []) {
  return mappings
    .filter(
      (mapping) => mapping.is_active && mapping.category_is_active
    )
    .map((mapping) => ({
      id: mapping.category_id,
      name: mapping.category_name,
    }));
}

export function getEligibleDepartmentMembers(members = []) {
  return members.filter(
    (member) =>
      member.role === "ADMIN" &&
      member.is_active === true &&
      member.admin_is_active === true
  );
}

export function getCurrentEligibleAdminId(members, currentAdminId) {
  return getEligibleDepartmentMembers(members).some(
    (member) => member.admin_id === currentAdminId
  )
    ? currentAdminId
    : "";
}

export function canRouteComplaint(status) {
  return status === "SUBMITTED" || status === "UNDER_REVIEW";
}

export function getComplaintRoutingErrorMessage(error, fallback) {
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to continue.";
  }
  return error?.message || fallback;
}
