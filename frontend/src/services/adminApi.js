import { buildApiUrl } from "../apiBase.js";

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
  const res = await fetch(buildApiUrl(url), { ...options, headers });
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

function buildAdminResourceUrl(pathSegments = [], queryParams = {}) {
  const encodedSegments = pathSegments.map((segment) =>
    encodeURIComponent(String(segment))
  );
  const path = ["/api/admin", ...encodedSegments].join("/");
  return `${path}${serializeQueryParams(queryParams)}`;
}

export function fetchDepartments(
  token,
  { page, pageSize, search, isActive } = {}
) {
  return apiRequest(
    buildAdminResourceUrl(["departments"], {
      page,
      page_size: pageSize,
      search,
      is_active: isActive,
    }),
    token
  );
}

export function fetchAllActiveDepartments(token) {
  return fetchAllPages((page) =>
    fetchDepartments(token, {
      page,
      pageSize: 100,
      isActive: true,
    })
  );
}

export function createDepartment(token, department) {
  return apiRequest(buildAdminResourceUrl(["departments"]), token, {
    method: "POST",
    body: JSON.stringify(department),
  });
}

export function updateDepartment(token, departmentId, updates) {
  return apiRequest(
    buildAdminResourceUrl(["departments", departmentId]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify(updates),
    }
  );
}

export function fetchDepartmentMembers(
  token,
  departmentId,
  { page, pageSize } = {}
) {
  return apiRequest(
    buildAdminResourceUrl(["departments", departmentId, "members"], {
      page,
      page_size: pageSize,
    }),
    token
  );
}

export function addDepartmentMember(token, departmentId, adminId) {
  return apiRequest(
    buildAdminResourceUrl(["departments", departmentId, "members"]),
    token,
    {
      method: "POST",
      body: JSON.stringify({ admin_id: adminId }),
    }
  );
}

export function updateDepartmentMember(
  token,
  departmentId,
  adminId,
  isActive
) {
  return apiRequest(
    buildAdminResourceUrl([
      "departments",
      departmentId,
      "members",
      adminId,
    ]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    }
  );
}

export function fetchComplaintCategories(
  token,
  { page, pageSize, search, isActive } = {}
) {
  return apiRequest(
    buildAdminResourceUrl(["categories"], {
      page,
      page_size: pageSize,
      search,
      is_active: isActive,
    }),
    token
  );
}

export function createComplaintCategory(token, category) {
  return apiRequest(buildAdminResourceUrl(["categories"]), token, {
    method: "POST",
    body: JSON.stringify(category),
  });
}

export function updateComplaintCategory(token, categoryId, updates) {
  return apiRequest(
    buildAdminResourceUrl(["categories", categoryId]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify(updates),
    }
  );
}

export function fetchDepartmentCategories(token, departmentId) {
  return apiRequest(
    buildAdminResourceUrl(["departments", departmentId, "categories"]),
    token
  );
}

export function replaceDepartmentCategories(
  token,
  departmentId,
  categoryIds
) {
  return apiRequest(
    buildAdminResourceUrl(["departments", departmentId, "categories"]),
    token,
    {
      method: "PUT",
      body: JSON.stringify({ category_ids: categoryIds }),
    }
  );
}

async function fetchAllPages(fetchPage) {
  const firstPage = await fetchPage(1);
  const items = [...firstPage.items];
  const pageCount = Math.ceil(firstPage.total / firstPage.page_size);
  for (let page = 2; page <= pageCount; page += 1) {
    const response = await fetchPage(page);
    items.push(...response.items);
  }
  return items;
}

export function fetchAllDepartmentMembers(token, departmentId) {
  return fetchAllPages((page) =>
    fetchDepartmentMembers(token, departmentId, {
      page,
      pageSize: 100,
    })
  );
}

export function fetchAllActiveComplaintCategories(token) {
  return fetchAllPages((page) =>
    fetchComplaintCategories(token, {
      page,
      pageSize: 100,
      isActive: true,
    })
  );
}

export async function fetchActiveDepartmentMemberCount(
  token,
  departmentId
) {
  const members = await fetchAllDepartmentMembers(token, departmentId);
  return members.filter((member) => member.is_active).length;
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

export function fetchAllAdminAccounts(token, filters = {}) {
  return fetchAllPages((page) =>
    fetchAdminAccounts(token, {
      ...filters,
      page,
      pageSize: 100,
    })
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

export function classifyComplaint(
  token,
  complaintId,
  departmentId,
  categoryId
) {
  return apiRequest(
    `/api/admin/complaints/${encodeURIComponent(complaintId)}/classification`,
    token,
    {
      method: "PATCH",
      body: JSON.stringify({
        department_id: departmentId,
        category_id: categoryId,
      }),
    }
  );
}

export function assignComplaint(token, complaintId, adminId) {
  return apiRequest(
    `/api/admin/complaints/${encodeURIComponent(complaintId)}/assignment`,
    token,
    {
      method: "PATCH",
      body: JSON.stringify({ admin_id: adminId }),
    }
  );
}

export function distributeDepartmentComplaints(token, departmentId) {
  return apiRequest(
    buildAdminResourceUrl([
      "departments",
      departmentId,
      "distribute-complaints",
    ]),
    token,
    { method: "POST" }
  );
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

export function fetchWorkers(
  token,
  { page = 1, pageSize = 20, search, departmentId, isActive } = {}
) {
  return apiRequest(
    buildAdminResourceUrl(["workers"], {
      page,
      page_size: pageSize,
      search,
      department_id: departmentId,
      is_active: isActive,
    }),
    token
  );
}

export function fetchWorkerDepartments(
  token,
  { page = 1, pageSize = 100 } = {}
) {
  return apiRequest(
    buildAdminResourceUrl(["workers", "departments"], {
      page,
      page_size: pageSize,
    }),
    token
  );
}

export function fetchAllWorkerDepartments(token) {
  return fetchAllPages((page) =>
    fetchWorkerDepartments(token, { page, pageSize: 100 })
  );
}

export function createWorker(token, worker) {
  return apiRequest(buildAdminResourceUrl(["workers"]), token, {
    method: "POST",
    body: JSON.stringify(worker),
  });
}

export function updateWorker(token, workerId, updates) {
  return apiRequest(
    buildAdminResourceUrl(["workers", workerId]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify(updates),
    }
  );
}

export function updateWorkerStatus(token, workerId, isActive) {
  return apiRequest(
    buildAdminResourceUrl(["workers", workerId, "status"]),
    token,
    {
      method: "PATCH",
      body: JSON.stringify({ is_active: isActive }),
    }
  );
}

export function fetchComplaintWorkerAssignments(token, complaintId) {
  return apiRequest(
    buildAdminResourceUrl([
      "complaints",
      complaintId,
      "worker-assignments",
    ]),
    token
  );
}

export function assignWorkerToComplaint(token, complaintId, workerId) {
  return apiRequest(
    buildAdminResourceUrl([
      "complaints",
      complaintId,
      "worker-assignments",
    ]),
    token,
    {
      method: "POST",
      body: JSON.stringify({ worker_id: workerId }),
    }
  );
}

export function requestWorkerAssignmentRework(
  token,
  complaintId,
  assignmentId
) {
  return apiRequest(
    buildAdminResourceUrl([
      "complaints",
      complaintId,
      "worker-assignments",
      assignmentId,
      "request-rework",
    ]),
    token,
    { method: "PATCH" }
  );
}
