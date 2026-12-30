import assert from "node:assert/strict";
import test from "node:test";

import {
  addDepartmentMember,
  assignComplaint,
  assignWorkerToComplaint,
  classifyComplaint,
  createComplaintCategory,
  createDepartment,
  createAdminAccount,
  fetchActiveDepartmentMemberCount,
  fetchAllActiveComplaintCategories,
  fetchAllAdminAccounts,
  fetchAllDepartmentMembers,
  fetchAdminAccount,
  fetchAdminApiResponse,
  fetchAdminAccounts,
  fetchAdminActivity,
  fetchAllActiveDepartments,
  fetchAllWorkerDepartments,
  fetchWorkerDepartments,
  fetchWorkers,
  createWorker,
  fetchComplaintCategories,
  fetchComplaints,
  fetchComplaintMedia,
  fetchComplaintStatusHistory,
  fetchComplaintWorkerAssignmentAttachments,
  fetchComplaintWorkerAssignments,
  downloadComplaintWorkerAssignmentAttachment,
  requestWorkerAssignmentRework,
  fetchDepartmentCategories,
  fetchDepartmentMembers,
  fetchDepartments,
  distributeDepartmentComplaints,
  replaceDepartmentCategories,
  updateComplaintCategory,
  updateDepartment,
  updateDepartmentMember,
  updateWorker,
  updateWorkerStatus,
  updateAdminActivation,
  updateAdminProfile,
  updateAdminRole,
} from "./adminApi.js";

async function withMockedFetch(mockFetch, callback) {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = mockFetch;
  try {
    return await callback();
  } finally {
    globalThis.fetch = originalFetch;
  }
}

function jsonResponse(status, body) {
  return {
    status,
    ok: status >= 200 && status < 300,
    json: async () => body,
  };
}

test("department and category API helpers use the authenticated admin client", async () => {
  const token = "admin-token";
  const calls = [
    {
      invoke: () =>
        fetchDepartments(token, {
          page: 2,
          pageSize: 10,
          search: "Public Works",
          isActive: false,
        }),
      path: "/api/admin/departments?page=2&page_size=10&search=Public+Works&is_active=false",
      method: "GET",
    },
    {
      invoke: () => createDepartment(token, { name: "Public Works" }),
      path: "/api/admin/departments",
      method: "POST",
      body: { name: "Public Works" },
    },
    {
      invoke: () =>
        updateDepartment(token, "department-1", { is_active: false }),
      path: "/api/admin/departments/department-1",
      method: "PATCH",
      body: { is_active: false },
    },
    {
      invoke: () =>
        fetchDepartmentMembers(token, "department-1", {
          page: 1,
          pageSize: 100,
        }),
      path: "/api/admin/departments/department-1/members?page=1&page_size=100",
      method: "GET",
    },
    {
      invoke: () =>
        addDepartmentMember(token, "department-1", "admin-1"),
      path: "/api/admin/departments/department-1/members",
      method: "POST",
      body: { admin_id: "admin-1" },
    },
    {
      invoke: () =>
        updateDepartmentMember(
          token,
          "department-1",
          "admin-1",
          false
        ),
      path: "/api/admin/departments/department-1/members/admin-1",
      method: "PATCH",
      body: { is_active: false },
    },
    {
      invoke: () =>
        fetchComplaintCategories(token, {
          page: 3,
          pageSize: 20,
          search: "road",
          isActive: true,
        }),
      path: "/api/admin/categories?page=3&page_size=20&search=road&is_active=true",
      method: "GET",
    },
    {
      invoke: () =>
        createComplaintCategory(token, {
          name: "Road Damage",
          slug: "road-damage",
        }),
      path: "/api/admin/categories",
      method: "POST",
      body: { name: "Road Damage", slug: "road-damage" },
    },
    {
      invoke: () =>
        updateComplaintCategory(token, "category-1", {
          is_active: false,
        }),
      path: "/api/admin/categories/category-1",
      method: "PATCH",
      body: { is_active: false },
    },
    {
      invoke: () => fetchDepartmentCategories(token, "department-1"),
      path: "/api/admin/departments/department-1/categories",
      method: "GET",
    },
    {
      invoke: () =>
        replaceDepartmentCategories(token, "department-1", []),
      path: "/api/admin/departments/department-1/categories",
      method: "PUT",
      body: { category_ids: [] },
    },
  ];

  for (const call of calls) {
    let requestUrl;
    let requestOptions;
    await withMockedFetch(
      async (url, options) => {
        requestUrl = url;
        requestOptions = options;
        return jsonResponse(200, {});
      },
      async () => {
        await call.invoke();
      }
    );

    assert.equal(requestUrl, call.path);
    assert.equal(requestOptions.method || "GET", call.method);
    assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
    if (call.body) {
      assert.deepEqual(JSON.parse(requestOptions.body), call.body);
    }
  }
});

test(
  "Worker management and assignment API helpers use exact backend contracts",
  async () => {
    const calls = [
      {
        invoke: () =>
          fetchWorkers("admin-token", {
            page: 2,
            pageSize: 25,
            search: "Alex",
            departmentId: "department-1",
            isActive: true,
          }),
        path: "/api/admin/workers?page=2&page_size=25&search=Alex&department_id=department-1&is_active=true",
        method: "GET",
      },
      {
        invoke: () =>
          fetchWorkerDepartments("admin-token", {
            page: 3,
            pageSize: 100,
          }),
        path: "/api/admin/workers/departments?page=3&page_size=100",
        method: "GET",
      },
      {
        invoke: () =>
          createWorker("admin-token", {
            name: "Alex",
            phone_number: "+12025550123",
            department_id: "department-1",
            whatsapp_notification_consent: false,
          }),
        path: "/api/admin/workers",
        method: "POST",
        body: {
          name: "Alex",
          phone_number: "+12025550123",
          department_id: "department-1",
          whatsapp_notification_consent: false,
        },
      },
      {
        invoke: () =>
          updateWorker("admin-token", "worker-1", {
            phone_number: "+12025550124",
          }),
        path: "/api/admin/workers/worker-1",
        method: "PATCH",
        body: { phone_number: "+12025550124" },
      },
      {
        invoke: () => updateWorkerStatus("admin-token", "worker-1", false),
        path: "/api/admin/workers/worker-1/status",
        method: "PATCH",
        body: { is_active: false },
      },
      {
        invoke: () =>
          fetchComplaintWorkerAssignments("admin-token", "complaint-1"),
        path: "/api/admin/complaints/complaint-1/worker-assignments",
        method: "GET",
      },
      {
        invoke: () =>
          assignWorkerToComplaint(
            "admin-token",
            "complaint-1",
            "worker-1"
          ),
        path: "/api/admin/complaints/complaint-1/worker-assignments",
        method: "POST",
        body: { worker_id: "worker-1" },
      },
      {
        invoke: () =>
          requestWorkerAssignmentRework(
            "admin-token",
            "complaint-1",
            "assignment-1",
            "Recheck the inspection",
            "worker-2"
          ),
        path: "/api/admin/complaints/complaint-1/worker-assignments/assignment-1/request-rework",
        method: "PATCH",
        body: {
          rework_reason: "Recheck the inspection",
          worker_id: "worker-2",
        },
      },
    ];

    for (const call of calls) {
      let requestUrl;
      let requestOptions;
      await withMockedFetch(
        async (url, options) => {
          requestUrl = url;
          requestOptions = options;
          return jsonResponse(200, {});
        },
        async () => call.invoke()
      );

      assert.equal(requestUrl, call.path);
      assert.equal(requestOptions.method || "GET", call.method);
      assert.equal(
        requestOptions.headers.Authorization,
        "Bearer admin-token"
      );
      if (call.body) {
        assert.deepEqual(JSON.parse(requestOptions.body), call.body);
      }
    }
  }
);

test(
  "Worker assignment attachment helpers use authenticated list and Blob download endpoints",
  async () => {
    const calls = [];
    const expectedBytes = new Uint8Array([37, 80, 68, 70]);
    const result = await withMockedFetch(
      async (input, options = {}) => {
        const path = new URL(input, "http://localhost").pathname;
        calls.push({ path, options });
        if (path.endsWith("/attachments")) {
          return new Response(
            JSON.stringify([{ id: "attachment-1" }]),
            {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }
          );
        }
        return new Response(new Blob([expectedBytes]), {
          status: 200,
          headers: { "Content-Type": "application/pdf" },
        });
      },
      async () => {
        const attachments = await fetchComplaintWorkerAssignmentAttachments(
          "admin-token",
          "complaint-1",
          "assignment-1"
        );
        const blob = await downloadComplaintWorkerAssignmentAttachment(
          "admin-token",
          "complaint-1",
          "assignment-1",
          "attachment-1"
        );
        return { attachments, blob };
      }
    );

    assert.deepEqual(result.attachments, [{ id: "attachment-1" }]);
    assert.equal(result.blob.type, "application/pdf");
    assert.deepEqual(
      [...new Uint8Array(await result.blob.arrayBuffer())],
      [...expectedBytes]
    );
    assert.deepEqual(
      calls.map(({ path }) => path),
      [
        "/api/admin/complaints/complaint-1/worker-assignments/assignment-1/attachments",
        "/api/admin/complaints/complaint-1/worker-assignments/assignment-1/attachments/attachment-1/download",
      ]
    );
    assert.ok(
      calls.every(
        ({ options }) =>
          options.headers.Authorization === "Bearer admin-token"
      )
    );
  }
);

test("Worker department helper fetches every scoped page", async () => {
  const requests = [];
  await withMockedFetch(
    async (url) => {
      const request = new URL(url, "http://localhost");
      requests.push(request);
      const page = Number(request.searchParams.get("page"));
      return jsonResponse(200, {
        items: [{ id: `department-${page}` }],
        total: 101,
        page,
        page_size: 100,
      });
    },
    async () => {
      assert.deepEqual(await fetchAllWorkerDepartments("admin-token"), [
        { id: "department-1" },
        { id: "department-2" },
      ]);
    }
  );

  assert.equal(requests.length, 2);
  assert.ok(
    requests.every(
      (request) =>
        request.pathname === "/api/admin/workers/departments" &&
        request.searchParams.get("page_size") === "100"
    )
  );
});

test("department management pagination helpers fetch all pages", async () => {
  const requests = [];
  await withMockedFetch(
    async (url) => {
      const request = new URL(url, "http://localhost");
      requests.push(request);
      const page = Number(request.searchParams.get("page"));
      if (request.pathname === "/api/admin/categories") {
        assert.equal(request.searchParams.get("is_active"), "true");
        return jsonResponse(200, {
          items: [{ is_active: true, id: page === 1 ? "one" : "two" }],
          total: 2,
          page,
          page_size: 1,
        });
      }
      return jsonResponse(200, {
        items:
          page === 1
            ? [{ is_active: true, id: "one" }]
            : [{ is_active: false, id: "two" }],
        total: 2,
        page,
        page_size: 1,
      });
    },
    async () => {
      assert.deepEqual(
        await fetchAllDepartmentMembers("admin-token", "department-1"),
        [
          { is_active: true, id: "one" },
          { is_active: false, id: "two" },
        ]
      );
      assert.equal(
        await fetchActiveDepartmentMemberCount(
          "admin-token",
          "department-1"
        ),
        1
      );
      assert.deepEqual(
        await fetchAllActiveComplaintCategories("admin-token"),
        [
          { is_active: true, id: "one" },
          { is_active: true, id: "two" },
        ]
      );
    }
  );

  assert.equal(requests.length, 6);
});

test("routing API helpers use the authenticated complaint endpoints", async () => {
  const calls = [
    {
      invoke: () =>
        classifyComplaint(
          "admin-token",
          "complaint-1",
          "department-1",
          "category-1"
        ),
      path: "/api/admin/complaints/complaint-1/classification",
      method: "PATCH",
      body: {
        department_id: "department-1",
        category_id: "category-1",
      },
    },
    {
      invoke: () =>
        assignComplaint("admin-token", "complaint-1", "admin-1"),
      path: "/api/admin/complaints/complaint-1/assignment",
      method: "PATCH",
      body: { admin_id: "admin-1" },
    },
    {
      invoke: () =>
        distributeDepartmentComplaints("admin-token", "department-1"),
      path: "/api/admin/departments/department-1/distribute-complaints",
      method: "POST",
    },
  ];

  for (const call of calls) {
    let requestUrl;
    let requestOptions;
    await withMockedFetch(
      async (url, options) => {
        requestUrl = url;
        requestOptions = options;
        return jsonResponse(200, {});
      },
      async () => call.invoke()
    );

    assert.equal(requestUrl, call.path);
    assert.equal(requestOptions.method, call.method);
    assert.equal(requestOptions.headers.Authorization, "Bearer admin-token");
    if (call.body) {
      assert.deepEqual(JSON.parse(requestOptions.body), call.body);
    }
  }
});

test("routing API errors preserve the backend validation detail", async () => {
  await withMockedFetch(
    async () => jsonResponse(409, { detail: "Department category is inactive" }),
    async () => {
      await assert.rejects(
        classifyComplaint(
          "admin-token",
          "complaint-1",
          "department-1",
          "category-1"
        ),
        (error) => {
          assert.equal(error.status, 409);
          assert.equal(error.message, "Department category is inactive");
          return true;
        }
      );
    }
  );
});

test("active department helper fetches every page with active filtering", async () => {
  const requests = [];
  await withMockedFetch(
    async (url) => {
      const request = new URL(url, "http://localhost");
      requests.push(request);
      const page = Number(request.searchParams.get("page"));
      return jsonResponse(200, {
        items: [{ id: `department-${page}` }],
        total: 101,
        page,
        page_size: 100,
      });
    },
    async () => {
      assert.deepEqual(
        await fetchAllActiveDepartments("admin-token"),
        [{ id: "department-1" }, { id: "department-2" }]
      );
    }
  );

  assert.equal(requests.length, 2);
  for (const [index, request] of requests.entries()) {
    assert.equal(request.pathname, "/api/admin/departments");
    assert.equal(request.searchParams.get("page"), String(index + 1));
    assert.equal(request.searchParams.get("page_size"), "100");
    assert.equal(request.searchParams.get("is_active"), "true");
  }
});

test("all Admin pages preserve active regular-Admin filters", async () => {
  const requests = [];
  await withMockedFetch(
    async (url) => {
      const request = new URL(url, "http://localhost");
      requests.push(request);
      const page = Number(request.searchParams.get("page"));
      const items =
        page === 1
          ? Array.from({ length: 100 }, (_, index) => ({ id: index }))
          : [{ id: 100 }];
      return jsonResponse(200, {
        items,
        total: 101,
        page,
        page_size: 100,
      });
    },
    async () => {
      const accounts = await fetchAllAdminAccounts("admin-token", {
        search: "Taylor",
        role: "ADMIN",
        isActive: true,
        sortBy: "name",
        sortOrder: "asc",
      });

      assert.equal(accounts.length, 101);
      assert.equal(accounts[accounts.length - 1].id, 100);
    }
  );

  assert.equal(requests.length, 2);
  for (const [index, request] of requests.entries()) {
    assert.equal(request.pathname, "/api/admin/management");
    assert.equal(request.searchParams.get("page"), String(index + 1));
    assert.equal(request.searchParams.get("page_size"), "100");
    assert.equal(request.searchParams.get("search"), "Taylor");
    assert.equal(request.searchParams.get("role"), "ADMIN");
    assert.equal(request.searchParams.get("is_active"), "true");
    assert.equal(request.searchParams.get("sort_by"), "name");
    assert.equal(request.searchParams.get("sort_order"), "asc");
  }
});

test("Admin listing serializes filters and preserves false and zero", async () => {
  const token = "admin-token";
  const responseBody = {
    items: [],
    total: 0,
    page: 0,
    page_size: 20,
  };
  let requestUrl;
  let requestOptions;

  await withMockedFetch(
    async (url, options) => {
      requestUrl = url;
      requestOptions = options;
      return jsonResponse(200, responseBody);
    },
    async () => {
      const result = await fetchAdminAccounts(token, {
        page: 0,
        pageSize: null,
        search: null,
        role: "ADMIN",
        isActive: false,
        sortBy: undefined,
        sortOrder: "asc",
      });

      assert.deepEqual(result, responseBody);
    }
  );

  assert.equal(
    requestUrl,
    "/api/admin/management?page=0&role=ADMIN&is_active=false&sort_order=asc"
  );
  assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
  assert.equal(requestOptions.headers["Content-Type"], "application/json");
});

test("Admin listing serializes search, role, activation, sorting, and pagination", async () => {
  let requestUrl;

  await withMockedFetch(
    async (url) => {
      requestUrl = url;
      return jsonResponse(200, {
        items: [],
        total: 0,
        page: 3,
        page_size: 20,
      });
    },
    async () => {
      await fetchAdminAccounts("admin-token", {
        page: 3,
        pageSize: 20,
        search: "Mei & Co",
        role: "SUPER_ADMIN",
        isActive: false,
        sortBy: "email",
        sortOrder: "asc",
      });
    }
  );

  assert.equal(
    requestUrl,
    "/api/admin/management?page=3&page_size=20&search=Mei+%26+Co&role=SUPER_ADMIN&is_active=false&sort_by=email&sort_order=asc"
  );
});

test("complaint listing serializes server-side filters and sorting", async () => {
  const token = "admin-token";
  let requestUrl;
  let requestOptions;

  await withMockedFetch(
    async (url, options) => {
      requestUrl = url;
      requestOptions = options;
      return jsonResponse(200, {
        items: [],
        total: 0,
        page: 2,
        page_size: 10,
      });
    },
    async () => {
      await fetchComplaints(token, {
        q: "  streetlight  ",
        status: "UNDER_REVIEW",
        page: 2,
        pageSize: 10,
        sortBy: "complaint_number",
        sortOrder: "asc",
      });
    }
  );

  const url = new URL(requestUrl, "http://localhost");
  assert.equal(url.pathname, "/api/admin/complaints");
  assert.deepEqual([...url.searchParams.entries()], [
    ["page", "2"],
    ["page_size", "10"],
    ["sort_by", "complaint_number"],
    ["sort_order", "asc"],
    ["q", "streetlight"],
    ["status", "UNDER_REVIEW"],
  ]);
  assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
});

test("complaint status history uses the complaint-specific history endpoint", async () => {
  const token = "admin-token";
  const complaintId = "complaint-uuid";
  const responseBody = { items: [] };
  let requestUrl;
  let requestOptions;

  await withMockedFetch(
    async (url, options) => {
      requestUrl = url;
      requestOptions = options;
      return jsonResponse(200, responseBody);
    },
    async () => {
      assert.deepEqual(
        await fetchComplaintStatusHistory(token, complaintId),
        responseBody
      );
    }
  );

  assert.equal(
    requestUrl,
    `/api/admin/complaints/${complaintId}/history`
  );
  assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
});

test("Admin detail and mutations encode path IDs safely", async () => {
  const token = "admin-token";
  const adminId = "admin/one?value#fragment";
  const encodedId = encodeURIComponent(adminId);
  const requests = [
    {
      invoke: () => fetchAdminAccount(token, adminId),
      method: "GET",
      path: `/api/admin/management/${encodedId}`,
    },
    {
      invoke: () => updateAdminProfile(token, adminId, { name: "Updated" }),
      method: "PATCH",
      path: `/api/admin/management/${encodedId}`,
    },
    {
      invoke: () => updateAdminRole(token, adminId, "SUPER_ADMIN"),
      method: "PATCH",
      path: `/api/admin/management/${encodedId}/role`,
    },
    {
      invoke: () => updateAdminActivation(token, adminId, false),
      method: "PATCH",
      path: `/api/admin/management/${encodedId}/activation`,
    },
  ];

  for (const request of requests) {
    let requestUrl;
    let requestOptions;
    await withMockedFetch(
      async (url, options) => {
        requestUrl = url;
        requestOptions = options;
        return jsonResponse(200, { id: adminId });
      },
      async () => {
        const result = await request.invoke();
        assert.deepEqual(result, { id: adminId });
      }
    );

    assert.equal(requestUrl, request.path);
    assert.equal(requestOptions.method || "GET", request.method);
    assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
  }
});

test("Admin creation and update methods send the expected JSON bodies", async () => {
  const token = "admin-token";
  const requests = [
    {
      invoke: () =>
        createAdminAccount(token, {
          name: "New Admin",
          email: "new@example.com",
          initial_password: "LongInitialPassword123",
          role: "ADMIN",
        }),
      method: "POST",
      path: "/api/admin/management",
      body: {
        name: "New Admin",
        email: "new@example.com",
        initial_password: "LongInitialPassword123",
        role: "ADMIN",
      },
    },
    {
      invoke: () =>
        updateAdminProfile(token, "admin-id", {
          name: "Updated Admin",
          email: "updated@example.com",
        }),
      method: "PATCH",
      path: "/api/admin/management/admin-id",
      body: {
        name: "Updated Admin",
        email: "updated@example.com",
      },
    },
    {
      invoke: () => updateAdminRole(token, "admin-id", "SUPER_ADMIN"),
      method: "PATCH",
      path: "/api/admin/management/admin-id/role",
      body: { role: "SUPER_ADMIN" },
    },
    {
      invoke: () => updateAdminActivation(token, "admin-id", false),
      method: "PATCH",
      path: "/api/admin/management/admin-id/activation",
      body: { is_active: false },
    },
  ];

  for (const request of requests) {
    let requestUrl;
    let requestOptions;
    await withMockedFetch(
      async (url, options) => {
        requestUrl = url;
        requestOptions = options;
        return jsonResponse(200, { success: true });
      },
      async () => {
        assert.deepEqual(await request.invoke(), { success: true });
      }
    );

    assert.equal(requestUrl, request.path);
    assert.equal(requestOptions.method, request.method);
    assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
    assert.deepEqual(JSON.parse(requestOptions.body), request.body);
  }
});

test("Admin activity serializes all supported query filters", async () => {
  const token = "admin-token";
  const startDate = new Date("2025-06-01T10:00:00.000Z");
  let requestUrl;
  let requestOptions;

  await withMockedFetch(
    async (url, options) => {
      requestUrl = url;
      requestOptions = options;
      return jsonResponse(200, {
        items: [],
        total: 0,
        page: 2,
        page_size: 5,
      });
    },
    async () => {
      await fetchAdminActivity(token, {
        page: 2,
        pageSize: 5,
        action: "ROLE_CHANGED",
        actorAdminId: null,
        targetAdminId: "target-id",
        startDate,
        endDate: "2025-06-02T10:00:00+05:30",
        sortOrder: "asc",
      });
    }
  );

  const url = new URL(requestUrl, "http://localhost");
  assert.equal(url.pathname, "/api/admin/management/activity");
  assert.deepEqual([...url.searchParams.entries()], [
    ["page", "2"],
    ["page_size", "5"],
    ["action", "ROLE_CHANGED"],
    ["target_admin_id", "target-id"],
    ["start_date", startDate.toISOString()],
    ["end_date", "2025-06-02T10:00:00+05:30"],
    ["sort_order", "asc"],
  ]);
  assert.equal(requestOptions.headers.Authorization, `Bearer ${token}`);
});

test("Admin API errors preserve HTTP status and backend detail", async () => {
  const cases = [
    [401, "Authentication required", "UNAUTHORIZED"],
    [403, "Superadmin access required", "Superadmin access required"],
    [404, "Admin not found", "Admin not found"],
    [409, "At least one active Superadmin must remain", "At least one active Superadmin must remain"],
    [
      422,
      [{ loc: ["query", "page"], msg: "Input should be greater than 0" }],
      "Request failed (422)",
    ],
  ];

  for (const [status, detail, expectedMessage] of cases) {
    await withMockedFetch(
      async () => jsonResponse(status, { detail }),
      async () => {
        await assert.rejects(
          fetchAdminAccounts("admin-token"),
          (error) => {
            assert.equal(error.message, expectedMessage);
            assert.equal(error.status, status);
            assert.deepEqual(error.detail, detail);
            return true;
          }
        );
      }
    );
  }
});

test("network failures propagate without being converted or swallowed", async () => {
  await withMockedFetch(
    async () => {
      throw new TypeError("Network unavailable");
    },
    async () => {
      await assert.rejects(fetchAdminActivity("admin-token"), {
        name: "TypeError",
        message: "Network unavailable",
      });
    }
  );
});

test("authenticated media requests return the binary response as a Blob", async () => {
  const originalFetch = globalThis.fetch;
  const blob = new Blob(["image-bytes"], { type: "image/jpeg" });
  let requestUrl;
  let requestOptions;
  globalThis.fetch = async (url, options) => {
    requestUrl = url;
    requestOptions = options;
    return {
      status: 200,
      ok: true,
      blob: async () => blob,
      json() {
        assert.fail("Successful media responses must not be parsed as JSON");
      },
    };
  };

  try {
    const controller = new AbortController();
    const responseBlob = await fetchComplaintMedia("admin-token", "message/1", {
      signal: controller.signal,
    });
    assert.equal(requestUrl, "/api/admin/complaints/media/message%2F1");
    assert.equal(requestOptions.headers.Authorization, "Bearer admin-token");
    assert.equal(requestOptions.signal, controller.signal);
    assert.equal(responseBlob, blob);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("media requests preserve the existing API error conventions", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (_url, _options) => ({
    status: 401,
    ok: false,
    json: async () => ({ detail: "Unauthorized" }),
  });

  try {
    await assert.rejects(
      fetchComplaintMedia("expired-token", "message-1"),
      { message: "UNAUTHORIZED" }
    );

    globalThis.fetch = async () => ({
      status: 404,
      ok: false,
      json: async () => ({ detail: "Media not found" }),
    });
    await assert.rejects(fetchComplaintMedia("admin-token", "message-1"), {
      message: "Media not found",
    });

    globalThis.fetch = async () => ({
      status: 500,
      ok: false,
      json: async () => ({}),
    });
    await assert.rejects(fetchComplaintMedia("admin-token", "message-1"), {
      message: "Request failed (500)",
    });
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Admin requests refresh after 401 and retry once with the new token", async () => {
  const requests = [];
  await withMockedFetch(async (url, options) => {
    requests.push({ url, options });
    if (url === "/api/admin/auth/refresh") {
      return jsonResponse(200, { access_token: "refreshed-token" });
    }
    if (requests.filter((request) => request.url === url).length === 1) {
      return jsonResponse(401, { detail: "Expired access token" });
    }
    return jsonResponse(200, { ok: true });
  }, async () => {
    const response = await fetchAdminApiResponse(
      "/api/admin/management/accounts",
      "expired-token",
      { method: "GET", headers: { Accept: "application/json" } }
    );
    assert.deepEqual(await response.json(), { ok: true });
  });

  assert.equal(requests.length, 3);
  assert.equal(requests[0].options.headers.Authorization, "Bearer expired-token");
  assert.equal(requests[1].url, "/api/admin/auth/refresh");
  assert.equal(requests[1].options.method, "POST");
  assert.equal(requests[1].options.credentials, "include");
  assert.equal(requests[2].options.headers.Authorization, "Bearer refreshed-token");
  assert.equal(requests[2].options.headers.Accept, "application/json");
  assert.equal(requests[2].options.credentials, "include");
});

test("simultaneous Admin 401 responses share one refresh request", async () => {
  let releaseRefresh;
  const refreshGate = new Promise((resolve) => {
    releaseRefresh = resolve;
  });
  let refreshRequests = 0;
  const requestCounts = new Map();
  await withMockedFetch(async (url, options) => {
    if (url === "/api/admin/auth/refresh") {
      refreshRequests += 1;
      await refreshGate;
      return jsonResponse(200, { access_token: "shared-token" });
    }
    const count = (requestCounts.get(url) || 0) + 1;
    requestCounts.set(url, count);
    if (count === 1) return jsonResponse(401, { detail: "Expired" });
    assert.equal(options.headers.Authorization, "Bearer shared-token");
    return jsonResponse(200, { url });
  }, async () => {
    const first = fetchAdminApiResponse("/api/admin/management/first", "old-token");
    const second = fetchAdminApiResponse("/api/admin/management/second", "old-token");
    while (refreshRequests === 0) {
      await new Promise((resolve) => setImmediate(resolve));
    }
    await new Promise((resolve) => setImmediate(resolve));
    releaseRefresh();
    const results = await Promise.all([first, second]);
    assert.equal((await results[0].json()).url, "/api/admin/management/first");
    assert.equal((await results[1].json()).url, "/api/admin/management/second");
  });

  assert.equal(refreshRequests, 1);
});

test("refresh 401 clears access, while refresh server and network failures preserve errors", async (t) => {
  await t.test("unauthorized refresh", async () => {
    const calls = [];
    await withMockedFetch(async (url) => {
      calls.push(url);
      return url === "/api/admin/auth/refresh"
        ? jsonResponse(401, { detail: "Refresh expired" })
        : jsonResponse(401, { detail: "Access expired" });
    }, async () => {
      await assert.rejects(
        fetchAdminApiResponse("/api/admin/management/accounts", "old-token"),
        (error) => error.status === 401 && error.message === "UNAUTHORIZED"
      );
    });
    assert.deepEqual(calls, [
      "/api/admin/management/accounts",
      "/api/admin/auth/refresh",
    ]);
  });

  await t.test("server failure", async () => {
    await withMockedFetch(async (url) =>
      url === "/api/admin/auth/refresh"
        ? jsonResponse(503, { detail: "Refresh unavailable" })
        : jsonResponse(401, { detail: "Access expired" }), async () => {
      await assert.rejects(
        fetchAdminApiResponse("/api/admin/management/accounts", "old-token"),
        (error) => error.status === 503 && error.message === "Refresh unavailable"
      );
    });
  });

  await t.test("network failure", async () => {
    const networkError = new TypeError("Network unavailable");
    await withMockedFetch(async (url) => {
      if (url === "/api/admin/auth/refresh") throw networkError;
      return jsonResponse(401, { detail: "Access expired" });
    }, async () => {
      await assert.rejects(
        fetchAdminApiResponse("/api/admin/management/accounts", "old-token"),
        (error) => error === networkError
      );
    });
  });
});

test("an API retry that returns 401 does not trigger a second refresh", async () => {
  let refreshRequests = 0;
  let apiRequests = 0;
  await withMockedFetch(async (url) => {
    if (url === "/api/admin/auth/refresh") {
      refreshRequests += 1;
      return jsonResponse(200, { access_token: "new-token" });
    }
    apiRequests += 1;
    return jsonResponse(401, { detail: "Still unauthorized" });
  }, async () => {
    await assert.rejects(
      fetchAdminApiResponse("/api/admin/management/accounts", "old-token"),
      (error) => error.status === 401
    );
  });

  assert.equal(refreshRequests, 1);
  assert.equal(apiRequests, 2);
});
