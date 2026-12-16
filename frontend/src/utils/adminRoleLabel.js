const ADMIN_ROLE_LABELS = {
  SUPER_ADMIN: "Super Admin",
  ADMIN: "Admin",
};

export function getAdminRoleLabel(role) {
  return Object.prototype.hasOwnProperty.call(ADMIN_ROLE_LABELS, role)
    ? ADMIN_ROLE_LABELS[role]
    : "Unknown role";
}
