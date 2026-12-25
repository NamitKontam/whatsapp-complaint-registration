const COMMON_NAVIGATION_ITEMS = [
  { id: "dashboard", label: "Dashboard" },
  { id: "complaints", label: "Complaints" },
  { id: "my-account", label: "My Account" },
];

const ADMIN_NAVIGATION_ITEMS = [
  { id: "worker-management", label: "Worker Management" },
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
  if (role === "SUPER_ADMIN") {
    return [...COMMON_NAVIGATION_ITEMS, ...SUPERADMIN_NAVIGATION_ITEMS];
  }
  if (role === "ADMIN") {
    return [...COMMON_NAVIGATION_ITEMS, ...ADMIN_NAVIGATION_ITEMS];
  }
  return COMMON_NAVIGATION_ITEMS;
}

export function resolveDashboardView(activePage, selectedComplaintId) {
  if (selectedComplaintId !== null) return "complaint-detail";
  return PAGE_TITLES[activePage] ? activePage : "dashboard";
}

export function getDashboardPageTitle(view) {
  return PAGE_TITLES[view] ?? PAGE_TITLES.dashboard;
}
