import { useEffect, useState } from "react";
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
  const [summary, setSummary] = useState(MOCK_DASHBOARD_SUMMARY);
  const [usingMock, setUsingMock] = useState(false);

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
    <div className="flex min-h-screen bg-slate-50">
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <div className="flex flex-1 flex-col">
        <header className="flex h-16 items-center justify-between border-b border-slate-200 bg-white px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-3">
            <MobileMenuButton onClick={() => setSidebarOpen(true)} />
            <h1 className="text-lg font-semibold text-slate-900">
              Dashboard Overview
            </h1>
          </div>
          {usingMock && (
            <span className="rounded-full bg-amber-50 px-3 py-1 text-xs font-medium text-amber-700">
              Preview Mode (Mock Data)
            </span>
          )}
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
