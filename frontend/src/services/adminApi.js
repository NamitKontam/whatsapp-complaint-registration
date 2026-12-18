function getRequestHeaders(token, options) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  return headers;
}

async function fetchApiResponse(url, token, options = {}) {
  const headers = getRequestHeaders(token, options);
  const res = await fetch(url, { ...options, headers });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({}));
    const detail = errorBody?.detail ?? null;
    const message =
      res.status === 401
        ? "UNAUTHORIZED"
        : typeof detail === "string" && detail
          ? detail
          : `Request failed (${res.status})`;
    const error = new Error(message);
    error.status = res.status;
    error.detail = detail;
    throw error;
  }
  return res;
}

async function apiRequest(url, token, options = {}) {
  const res = await fetchApiResponse(url, token, options);
  return res.json();
}

export function fetchDashboardSummary(token) {
  return apiRequest("/api/admin/dashboard/summary", token);
}

function serializeQueryParams(queryParams) {
  const params = new URLSearchParams();
  Object.entries(queryParams).forEach(([key, value]) => {
    if (value === undefined || value === null) return;
    params.set(
      key,
      value instanceof Date ? value.toISOString() : String(value)
    );
  });

  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

function buildAdminManagementUrl(pathSegments = [], queryParams = {}) {
  const encodedSegments = pathSegments.map((segment) =>
    encodeURIComponent(String(segment))
  );
  const path = ["/api/admin/management", ...encodedSegments].join("/");
  return `${path}${serializeQueryParams(queryParams)}`;
}

export function fetchAdminAccounts(
  token,
  {
    page,
    pageSize,
    search,
    role,
    isActive,
    sortBy,
    sortOrder,
  } = {}
) {
  return apiRequest(
    buildAdminManagementUrl([], {
      page,
      page_size: pageSize,
      search,
      role,
      is_active: isActive,
      sort_by: sortBy,
      sort_order: sortOrder,
    }),
    token
  );
}

export function fetchAdminAccount(token, adminId) {
  return apiRequest(
    buildAdminManagementUrl([adminId]),
    token
  );
}

export function createAdminAccount(token, adminData) {
  return apiRequest(buildAdminManagementUrl(), token, {
    method: "POST",
    body: JSON.stringify(adminData),
  });
}

export function updateAdminProfile(token, adminId, profile) {
  return apiRequest(buildAdminManagementUrl([adminId]), token, {
    method: "PATCH",
    body: JSON.stringify(profile),
  });
}

export function updateCurrentAdminProfile(token, profile) {
  return apiRequest("/api/admin/auth/me", token, {
    method: "PATCH",
    body: JSON.stringify(profile),
  });
}

export async function changeCurrentAdminPassword(token, passwordChange) {
  await fetchApiResponse("/api/admin/auth/me/password", token, {
    method: "PATCH",
    body: JSON.stringify(passwordChange),
  });
}

export function updateAdminRole(token, adminId, role) {
  return apiRequest(
    buildAdminManagementUrl([adminId, "role"]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }
  );
}

export function updateAdminActivation(token, adminId, isActive) {
  return apiRequest(
    buildAdminManagementUrl([adminId, "activation"]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    }
  );
}

export function fetchAdminActivity(
  token,
  {
    page,
    pageSize,
    action,
    actorAdminId,
    targetAdminId,
    startDate,
    endDate,
    sortOrder,
  } = {}
) {
  return apiRequest(
    buildAdminManagementUrl(["activity"], {
      page,
      page_size: pageSize,
      action,
      actor_admin_id: actorAdminId,
      target_admin_id: targetAdminId,
      start_date: startDate,
      end_date: endDate,
      sort_order: sortOrder,
    }),
    token
  );
}

export function fetchComplaints(
  token,
  {
    q = "",
    status = "",
    page = 1,
    pageSize = 10,
    sortBy = "created_at",
    sortOrder = "desc",
  } = {}
) {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
    sort_by: sortBy,
    sort_order: sortOrder,
  });
  if (q.trim()) params.set("q", q.trim());
  if (status) params.set("status", status);
  return apiRequest(`/api/admin/complaints?${params.toString()}`, token);
}

export function fetchComplaintDetail(token, complaintId) {
  return apiRequest(`/api/admin/complaints/${complaintId}`, token);
}

export function fetchComplaintStatusHistory(token, complaintId) {
  return apiRequest(
    `/api/admin/complaints/${complaintId}/history`,
    token
  );
}

export async function fetchComplaintMedia(token, messageId, { signal } = {}) {
  const res = await fetchApiResponse(
    `/api/admin/complaints/media/${encodeURIComponent(messageId)}`,
    token,
    { signal }
  );
  return res.blob();
}

export function updateComplaintStatus(token, complaintId, status) {
  return apiRequest(`/api/admin/complaints/${complaintId}/status`, token, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}
