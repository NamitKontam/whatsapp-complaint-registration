async function apiRequest(url, token, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(url, { ...options, headers });
  if (res.status === 401) {
    throw new Error("UNAUTHORIZED");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

export function fetchDashboardSummary(token) {
  return apiRequest("/api/admin/dashboard/summary", token);
}

export function fetchComplaints(token, { q = "", status = "", page = 1, pageSize = 10 } = {}) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  if (q.trim()) params.set("q", q.trim());
  if (status) params.set("status", status);
  return apiRequest(`/api/admin/complaints?${params.toString()}`, token);
}

export function fetchComplaintDetail(token, complaintId) {
  return apiRequest(`/api/admin/complaints/${complaintId}`, token);
}

export function updateComplaintStatus(token, complaintId, status) {
  return apiRequest(`/api/admin/complaints/${complaintId}/status`, token, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}
