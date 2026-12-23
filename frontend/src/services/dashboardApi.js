import { buildApiUrl } from "../apiBase.js";

export const MOCK_DASHBOARD_SUMMARY = {
  total_complaints: 120,
  submitted: 25,
  under_review: 40,
  resolved: 45,
  rejected: 10,
  recent_complaints: [
    {
      complaint_number: "CMP-2026-001",
      customer_name: "Example Customer",
      status: "SUBMITTED",
      created_at: "2026-12-09T10:30:00Z",
    },
    {
      complaint_number: "CMP-2026-002",
      customer_name: "Aarav Sharma",
      status: "UNDER_REVIEW",
      created_at: "2026-12-09T09:15:00Z",
    },
    {
      complaint_number: "CMP-2026-003",
      customer_name: "Priya Patel",
      status: "RESOLVED",
      created_at: "2026-12-08T17:45:00Z",
    },
    {
      complaint_number: "CMP-2026-004",
      customer_name: "Rohan Verma",
      status: "REJECTED",
      created_at: "2026-12-08T14:20:00Z",
    },
  ],
};

export async function fetchDashboardSummary(token = null) {
  const headers = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(
    buildApiUrl("/api/admin/dashboard/summary"),
    { headers },
  );
  if (!response.ok) {
    throw new Error(`Failed to fetch dashboard summary (${response.status})`);
  }
  return response.json();
}
