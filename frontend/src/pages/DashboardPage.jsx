import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Bell, Moon, Sun } from "lucide-react";
import Sidebar, { MobileMenuButton } from "../components/Sidebar";
import SummaryCards from "../components/SummaryCards";
import StatusChart from "../components/StatusChart";
import RecentComplaints from "../components/RecentComplaints";
import ComplaintsPage from "./ComplaintsPage";
import ComplaintDetailPage from "./ComplaintDetailPage";
import AdminManagementPage from "./AdminManagementPage";
import AdminActivityLogPage from "./AdminActivityLogPage";
import DepartmentManagementPage from "./DepartmentManagementPage";
import MyAccountPage from "./MyAccountPage";
import WorkerManagementPage from "./WorkerManagementPage";
import { useAuth } from "../context/AuthContext";
import { fetchDashboardSummary } from "../services/adminApi";
import { getAdminRoleLabel } from "../utils/adminRoleLabel";
import {
  getDashboardPageTitle,
  resolveDashboardView,
} from "../utils/dashboardNavigation";
import { getValidAdminComplaintPath } from "../utils/adminComplaintRedirect";

const EMPTY_SUMMARY = {
  total_complaints: 0,
  submitted: 0,
  under_review: 0,
  resolved: 0,
  rejected: 0,
  recent_complaints: [],
};

export default function DashboardPage() {
  const { token, admin, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [activePage, setActivePage] = useState("dashboard");
  const [selectedComplaintId, setSelectedComplaintId] = useState(null);
  const [darkMode, setDarkMode] = useState(
    () => localStorage.getItem("theme") === "dark"
  );
  const [summary, setSummary] = useState(EMPTY_SUMMARY);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [accessDenied, setAccessDenied] = useState(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  useEffect(() => {
    if (activePage !== "dashboard") return;
    let active = true;
    setLoading(true);
    setError("");
    setAccessDenied(false);
    fetchDashboardSummary(token)
      .then((data) => {
        if (active) setSummary(data);
      })
      .catch((err) => {
        if (err.message === "UNAUTHORIZED") {
          logout();
        } else if (active) {
          setAccessDenied(err.status === 403);
          setError(
            err.status === 403
              ? "You do not have permission to access this resource."
              : err.message
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token, activePage, logout]);

  const currentView = resolveDashboardView(activePage, selectedComplaintId);
  const pageTitle = getDashboardPageTitle(currentView);

  useEffect(() => {
    const complaintPath = getValidAdminComplaintPath(location.pathname);
    if (complaintPath) {
      setSelectedComplaintId(complaintPath.split("/").pop());
      setActivePage("complaints");
    } else if (location.pathname === "/complaints") {
      setSelectedComplaintId(null);
      setActivePage("complaints");
    } else if (location.pathname === "/") {
      setSelectedComplaintId(null);
      setActivePage("dashboard");
    } else {
      setSelectedComplaintId(null);
      const section = location.pathname.slice(1);
      if (
        [
          "my-account",
          "worker-management",
          "admin-management",
          "admin-activity",
          "department-management",
        ].includes(section)
      ) {
        setActivePage(section);
      } else {
        setActivePage("dashboard");
      }
    }
  }, [location.pathname]);

  function navigateToAdminSection(page) {
    setSelectedComplaintId(null);
    setAccessDenied(false);
    setError("");
    setActivePage(page);
    navigate(page === "dashboard" ? "/" : `/${page}`);
  }

  function openComplaintDetail(complaintId) {
    setSelectedComplaintId(complaintId);
    navigate(`/complaints/${encodeURIComponent(complaintId)}`);
  }

  function closeComplaintDetail() {
    setSelectedComplaintId(null);
    navigate("/complaints");
  }

  const initials = admin?.name
    ? admin.name
        .split(/\s+/)
        .map((p) => p[0])
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "AD";

  return (
    <div className="flex min-h-screen bg-surface">
      <Sidebar
        isOpen={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        activePage={activePage}
        onNavigate={(page) => {
          navigateToAdminSection(page);
        }}
        admin={admin}
        onLogout={logout}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-line bg-white px-4 shadow-sm dark:bg-[#111B21] sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <MobileMenuButton onClick={() => setSidebarOpen(true)} />
            <h1 className="text-xl font-semibold text-ink">{pageTitle}</h1>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setDarkMode((prev) => !prev)}
              className="rounded-lg p-2 text-muted transition duration-150 hover:bg-wa-tint hover:text-wa-teal-dark dark:hover:bg-white/10 dark:hover:text-white"
              aria-label="Toggle theme"
              title={darkMode ? "Switch to light mode" : "Switch to dark mode"}
            >
              {darkMode ? (
                <Sun className="h-5 w-5" />
              ) : (
                <Moon className="h-5 w-5" />
              )}
            </button>
            <button
              type="button"
              className="relative rounded-lg p-2 text-muted transition duration-150 hover:bg-wa-tint hover:text-wa-teal-dark dark:hover:bg-white/10 dark:hover:text-white"
              aria-label="Notifications"
            >
              <Bell className="h-5 w-5" />
            </button>
            <span className="flex h-8 w-8 items-center justify-center rounded-full bg-wa-teal text-xs font-semibold text-white">
              {initials}
            </span>
          </div>
        </header>

        <main className="min-w-0 flex-1 space-y-6 p-4 sm:p-6 lg:p-8">
          {accessDenied && currentView === "dashboard" ? (
            <AccessDeniedPage message={error} />
          ) : !canAccessDashboardPage(currentView, admin?.role) ? (
            <AccessDeniedPage
              message={`This page is available to ${getAdminRoleLabel(
                "SUPER_ADMIN"
              )}s only.`}
            />
          ) : currentView === "complaint-detail" ? (
            <ComplaintDetailPage
              complaintId={selectedComplaintId}
              onBack={closeComplaintDetail}
            />
          ) : currentView === "complaints" ? (
            <ComplaintsPage
              onSelectComplaint={openComplaintDetail}
            />
          ) : currentView === "admin-management" ? (
            <AdminManagementPage />
          ) : currentView === "admin-activity" ? (
            <AdminActivityLogPage />
          ) : currentView === "department-management" ? (
            <DepartmentManagementPage />
          ) : currentView === "worker-management" ? (
            <WorkerManagementPage />
          ) : currentView === "my-account" ? (
            <MyAccountPage />
          ) : (
            <>
              {error && (
                <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
                  {error}
                </div>
              )}
              {loading ? (
                <div className="animate-pulse space-y-6">
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
                    {Array.from({ length: 5 }).map((_, i) => (
                      <div
                        key={i}
                        className="h-32 rounded-xl bg-white dark:bg-[#111B21]"
                      />
                    ))}
                  </div>
                  <div className="h-64 rounded-xl bg-white dark:bg-[#111B21]" />
                </div>
              ) : (
                <>
                  <SummaryCards summary={summary} />
                  <StatusChart summary={summary} />
                  <RecentComplaints
                    complaints={summary.recent_complaints}
                    onSelectComplaint={openComplaintDetail}
                    onViewAll={() =>
                      navigateToAdminSection("complaints")
                    }
                  />
                </>
              )}
            </>
          )}
        </main>
      </div>
    </div>
  );
}

export function hasSuperadminPageAccess(role) {
  return role === "SUPER_ADMIN";
}

export function canAccessDashboardPage(page, role) {
  const superadminPages = [
    "admin-management",
    "admin-activity",
    "department-management",
  ];
  if (superadminPages.includes(page)) {
    return hasSuperadminPageAccess(role);
  }
  if (page === "worker-management") {
    return role === "ADMIN";
  }
  return true;
}

function AccessDeniedPage({ message }) {
  return (
    <section
      aria-labelledby="access-denied-title"
      role="alert"
      className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-amber-900 shadow-sm dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100 sm:p-8"
    >
      <h2 id="access-denied-title" className="text-lg font-semibold">
        Access denied
      </h2>
      <p className="mt-2 text-sm">{message}</p>
    </section>
  );
}
