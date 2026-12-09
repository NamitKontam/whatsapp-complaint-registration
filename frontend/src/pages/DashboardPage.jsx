import { useEffect, useState } from "react";
import { Bell, Moon, Sun } from "lucide-react";
import Sidebar, { MobileMenuButton } from "../components/Sidebar";
import SummaryCards from "../components/SummaryCards";
import StatusChart from "../components/StatusChart";
import RecentComplaints from "../components/RecentComplaints";
import {
  fetchDashboardSummary,
  MOCK_DASHBOARD_SUMMARY,
} from "../services/dashboardApi";

export default function DashboardPage({ token = null }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [darkMode, setDarkMode] = useState(
    () => localStorage.getItem("theme") === "dark"
  );
  const [summary, setSummary] = useState(MOCK_DASHBOARD_SUMMARY);
  const [usingMock, setUsingMock] = useState(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    localStorage.setItem("theme", darkMode ? "dark" : "light");
  }, [darkMode]);

  useEffect(() => {
    let active = true;
    fetchDashboardSummary(token)
      .then((data) => {
        if (active) {
          setSummary(data);
          setUsingMock(false);
        }
      })
      .catch(() => {
        if (active) {
          setSummary(MOCK_DASHBOARD_SUMMARY);
          setUsingMock(true);
        }
      });
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div className="flex min-h-screen bg-surface">
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <div className="flex flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-line bg-white px-4 shadow-sm dark:bg-[#111B21] sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <MobileMenuButton onClick={() => setSidebarOpen(true)} />
            <h1 className="text-xl font-semibold text-ink">
              Dashboard Overview
            </h1>
          </div>
          <div className="flex items-center gap-3">
            {usingMock && (
              <span className="rounded-full bg-wa-tint px-3 py-1 text-xs font-medium text-wa-teal-dark">
                Preview Mode (Mock Data)
              </span>
            )}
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
              AD
            </span>
          </div>
        </header>

        <main className="flex-1 space-y-6 p-4 sm:p-6 lg:p-8">
          <SummaryCards summary={summary} />
          <StatusChart summary={summary} />
          <RecentComplaints complaints={summary.recent_complaints} />
        </main>
      </div>
    </div>
  );
}
