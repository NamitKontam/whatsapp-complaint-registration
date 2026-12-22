const COMMON_NAVIGATION_ITEMS = [
  { id: "dashboard", label: "Dashboard" },
  { id: "complaints", label: "Complaints" },
  { id: "worker-management", label: "Worker Management" },
  { id: "my-account", label: "My Account" },
];

const SUPERADMIN_NAVIGATION_ITEMS = [
  { id: "admin-management", label: "Admin Management" },
  { id: "admin-activity", label: "Activity Log" },
  { id: "department-management", label: "Department Management" },
];

const PAGE_TITLES = {
  "complaint-detail": "Complaint Detail",
  complaints: "Complaints",
  "admin-management": "Admin Management",
  "admin-activity": "Activity Log",
  "department-management": "Department Management",
  "worker-management": "Worker Management",
  "my-account": "My Account",
  dashboard: "Dashboard Overview",
};

export function getNavigationItems(role) {
  return role === "SUPER_ADMIN"
    ? [...COMMON_NAVIGATION_ITEMS, ...SUPERADMIN_NAVIGATION_ITEMS]
    : COMMON_NAVIGATION_ITEMS;
}

export function resolveDashboardView(activePage, selectedComplaintId) {
  if (selectedComplaintId !== null) return "complaint-detail";
  return PAGE_TITLES[activePage] ? activePage : "dashboard";
}

export function getDashboardPageTitle(view) {
  return PAGE_TITLES[view] ?? PAGE_TITLES.dashboard;
}
