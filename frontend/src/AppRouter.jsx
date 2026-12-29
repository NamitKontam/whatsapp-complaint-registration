import {
  BrowserRouter,
  Navigate,
  useLocation,
  useParams,
  useRoutes,
} from "react-router-dom";
import {
  AuthProvider,
  getAuthProfileErrorMessage,
  useAuth,
} from "./context/AuthContext";
import DashboardPage from "./pages/DashboardPage";
import LoginPage from "./pages/LoginPage";
import WorkerApplication from "./worker/WorkerApplication";
import LogoutConfirmation from "./components/LogoutConfirmation";
import { getValidAdminComplaintPath } from "./utils/adminComplaintRedirect";

function AdminRouter() {
  const { token, loading, profileError, refreshAdmin, logout } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface text-sm text-muted">
        Loading...
      </div>
    );
  }

  if (token && profileError) {
    return (
      <ProfileLoadError
        message={getAuthProfileErrorMessage(profileError)}
        onRetry={() => {
          refreshAdmin().catch(() => {});
        }}
        onLogout={logout}
      />
    );
  }

  return token ? <DashboardPage /> : <LoginPage />;
}

function AdminApplication() {
  return <AdminRouter />;
}

function AdminComplaintDetailRoute() {
  const { complaintId } = useParams();
  const complaintPath = getValidAdminComplaintPath(
    `/complaints/${complaintId}`
  );
  if (!complaintPath) {
    return <NavigateToDefault />;
  }
  return <AdminApplication />;
}

function NavigateToDefault() {
  return <Navigate to="/" replace />;
}

export const ROOT_ROUTE_CONFIG = [
  { path: "/worker/*", element: <WorkerApplication /> },
  { path: "/complaints/:complaintId", element: <AdminComplaintDetailRoute /> },
  { path: "/complaints", element: <AdminApplication /> },
  { path: "*", element: <AdminApplication /> },
];

export function RootRoutes() {
  return useRoutes(ROOT_ROUTE_CONFIG);
}

function RouteApplication() {
  const location = useLocation();
  if (
    location.pathname === "/worker" ||
    location.pathname.startsWith("/worker/")
  ) {
    return <RootRoutes />;
  }
  return (
    <AuthProvider>
      <RootRoutes />
    </AuthProvider>
  );
}

export default function RootApplication() {
  return (
    <BrowserRouter>
      <RouteApplication />
    </BrowserRouter>
  );
}

function ProfileLoadError({ message, onRetry, onLogout }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface p-4">
      <section
        aria-labelledby="profile-load-error-title"
        role="alert"
        className="w-full max-w-lg rounded-2xl border border-red-200 bg-white p-6 shadow-sm dark:border-red-900/50 dark:bg-[#111B21] sm:p-8"
      >
        <h1
          id="profile-load-error-title"
          className="text-xl font-semibold text-ink"
        >
          Unable to load your admin profile
        </h1>
        <p className="mt-2 text-sm text-muted">{message}</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <button
            type="button"
            onClick={onRetry}
            className="rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30"
          >
            Retry
          </button>
          <LogoutConfirmation onConfirm={onLogout}>
            {(showConfirmation) => (
              <button
                type="button"
                onClick={showConfirmation}
                className="rounded-lg border border-line px-4 py-2.5 text-sm font-semibold text-body transition hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
              >
                Sign out
              </button>
            )}
          </LogoutConfirmation>
        </div>
      </section>
    </main>
  );
}
