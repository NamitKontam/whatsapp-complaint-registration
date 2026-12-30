import { fetchApi } from "../apiBase.js";

export const ADMIN_ACCESS_TOKEN_REFRESHED_EVENT =
  "admin-access-token-refreshed";
export const ADMIN_SESSION_EXPIRED_EVENT = "admin-session-expired";

let refreshRequest = null;
let adminSessionGeneration = 0;
let sessionChangeTail = null;
let pendingSessionChanges = 0;

export function invalidateAdminRefreshSession() {
  adminSessionGeneration += 1;
  refreshRequest = null;
}

export function runAdminSessionChange(operation) {
  const refreshToSettle = refreshRequest;
  invalidateAdminRefreshSession();
  const operationGeneration = adminSessionGeneration;
  const previous = sessionChangeTail;
  let releaseSessionChange;
  const sessionChange = new Promise((resolve) => {
    releaseSessionChange = resolve;
  });
  const queuedSessionChange = previous
    ? previous.then(() => sessionChange)
    : sessionChange;
  sessionChangeTail = queuedSessionChange;
  pendingSessionChanges += 1;

  const result = (async () => {
    if (previous) await previous;
    if (refreshToSettle) {
      try {
        await refreshToSettle;
      } catch {
        // A failed refresh must not prevent the requested login or logout.
      }
    }
    if (operationGeneration !== adminSessionGeneration) return undefined;
    return operation(() => operationGeneration === adminSessionGeneration);
  })();

  return result.finally(() => {
    pendingSessionChanges -= 1;
    releaseSessionChange();
    if (sessionChangeTail === queuedSessionChange) {
      sessionChangeTail = null;
    }
  });
}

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

function createResponseError(response, errorBody = {}) {
  const detail = errorBody?.detail ?? null;
  const message =
    response.status === 401
      ? "UNAUTHORIZED"
      : typeof detail === "string" && detail
        ? detail
        : `Request failed (${response.status})`;
  const error = new Error(message);
  error.status = response.status;
  error.detail = detail;
  return error;
}

function dispatchAdminEvent(eventName, detail = {}) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new window.CustomEvent(eventName, { detail }));
  }
}

function storeAdminAccessToken(accessToken) {
  if (typeof window !== "undefined") {
    window.localStorage.setItem("admin_token", accessToken);
  }
  dispatchAdminEvent(ADMIN_ACCESS_TOKEN_REFRESHED_EVENT, { accessToken });
}

function clearAdminAccessToken() {
  invalidateAdminRefreshSession();
  if (typeof window !== "undefined") {
    window.localStorage.removeItem("admin_token");
  }
  dispatchAdminEvent(ADMIN_SESSION_EXPIRED_EVENT);
}

async function responseError(response) {
  const errorBody = await response.json().catch(() => ({}));
  return createResponseError(response, errorBody);
}

async function refreshAdminAccessToken(requestGeneration) {
  if (pendingSessionChanges > 0 && sessionChangeTail) {
    await sessionChangeTail;
  }
  if (requestGeneration !== adminSessionGeneration) {
    throw new Error("Admin refresh was superseded by a newer session");
  }
  if (!refreshRequest) {
    let requestPromise;
    requestPromise = (async () => {
      const response = await fetchApi("/api/admin/auth/refresh", {
        method: "POST",
        credentials: "include",
      });

      if (requestGeneration !== adminSessionGeneration) {
        throw new Error("Admin refresh was superseded by a newer session");
      }
      if (response.status === 401) {
        clearAdminAccessToken();
        throw await responseError(response);
      }
      if (!response.ok) {
        throw await responseError(response);
      }

      const data = await response.json();
      if (requestGeneration !== adminSessionGeneration) {
        throw new Error("Admin refresh was superseded by a newer session");
      }
      if (typeof data?.access_token !== "string" || !data.access_token) {
        throw new Error("Admin refresh response did not include an access token");
      }
      storeAdminAccessToken(data.access_token);
      return data.access_token;
    })().finally(() => {
      if (refreshRequest === requestPromise) {
        refreshRequest = null;
      }
    });
    refreshRequest = requestPromise;
  }
  return refreshRequest;
}

function getCurrentAdminToken(fallbackToken) {
  if (typeof window === "undefined") return fallbackToken;
  return window.localStorage.getItem("admin_token");
}

async function fetchWithToken(url, token, options) {
  const headers = getRequestHeaders(token, options);
  return fetchApi(url, {
    ...options,
    credentials: "include",
    headers,
  });
}

export async function fetchAdminApiResponse(url, token, options = {}) {
  const requestGeneration = adminSessionGeneration;
  const currentToken = getCurrentAdminToken(token);
  const res = await fetchWithToken(url, currentToken, options);
  if (res.status === 401 && currentToken) {
    if (requestGeneration !== adminSessionGeneration) {
      throw new Error("Admin request belongs to a superseded session");
    }
    const latestToken = getCurrentAdminToken(currentToken);
    const refreshedToken =
      latestToken && latestToken !== currentToken
        ? latestToken
        : await refreshAdminAccessToken(requestGeneration);
    if (requestGeneration !== adminSessionGeneration) {
      throw new Error("Admin request belongs to a superseded session");
    }
    const retryResponse = await fetchWithToken(url, refreshedToken, options);
    if (requestGeneration !== adminSessionGeneration) {
      throw new Error("Admin request belongs to a superseded session");
    }
    if (retryResponse.status === 401) {
      clearAdminAccessToken();
      throw await responseError(retryResponse);
    }
    if (!retryResponse.ok) {
      throw await responseError(retryResponse);
    }
    return retryResponse;
  }
  if (!res.ok) {
    throw await responseError(res);
  }
  return res;
}

async function apiRequest(url, token, options = {}) {
  const res = await fetchAdminApiResponse(url, token, options);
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
  await fetchAdminApiResponse("/api/admin/auth/me/password", token, {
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
  const res = await fetchAdminApiResponse(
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

export function fetchComplaintWorkerAssignmentAttachments(
  token,
  complaintId,
  assignmentId,
  { signal } = {}
) {
  return apiRequest(
    buildAdminResourceUrl([
      "complaints",
      complaintId,
      "worker-assignments",
      assignmentId,
      "attachments",
    ]),
    token,
    { signal }
  );
}

export async function downloadComplaintWorkerAssignmentAttachment(
  token,
  complaintId,
  assignmentId,
  attachmentId,
  { signal } = {}
) {
  const response = await fetchAdminApiResponse(
    buildAdminResourceUrl([
      "complaints",
      complaintId,
      "worker-assignments",
      assignmentId,
      "attachments",
      attachmentId,
      "download",
    ]),
    token,
    { signal }
  );
  return response.blob();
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
  assignmentId,
  reworkReason,
  workerId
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
    {
      method: "PATCH",
      body: JSON.stringify({
        rework_reason: reworkReason,
        ...(workerId ? { worker_id: workerId } : {}),
      }),
    }
  );
}
