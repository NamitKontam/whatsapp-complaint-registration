import { useEffect } from "react";
import {
  Navigate,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";
import { useWorkerAuth, WorkerAuthProvider } from "./WorkerAuthContext";
import LogoutConfirmation from "../components/LogoutConfirmation";
import WorkerAssignmentDetailPage from "./WorkerAssignmentDetailPage";
import WorkerAssignmentsPage from "./WorkerAssignmentsPage";
import WorkerLayout from "./WorkerLayout";
import WorkerLoginPage from "./WorkerLoginPage";
import WorkerVerifyOtpPage from "./WorkerVerifyOtpPage";

function WorkerLoading() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4">
      <p className="rounded-xl border border-line bg-white px-5 py-4 text-sm text-muted shadow-sm dark:bg-[#111B21]">
        Loading your Worker workspace...
      </p>
    </main>
  );
}

function WorkerProfileError() {
  const { profileError, refreshWorker, logout } = useWorkerAuth();

  return (
    <main className="flex min-h-screen items-center justify-center bg-surface px-4 py-8">
      <section
        role="alert"
        className="w-full max-w-md rounded-2xl border border-red-200 bg-white p-6 shadow-sm dark:bg-[#111B21]"
      >
        <h1 className="text-xl font-bold text-ink">
          Unable to load your Worker profile
        </h1>
        <p className="mt-2 text-sm leading-6 text-muted">
          {getProfileErrorMessage(profileError)}
        </p>
        <div className="mt-5 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => refreshWorker().catch(() => {})}
            className="min-h-11 rounded-lg bg-wa-teal px-4 text-sm font-semibold text-white hover:bg-wa-teal-dark"
          >
            Retry
          </button>
          <LogoutConfirmation onConfirm={() => logout()}>
            {(showConfirmation) => (
              <button
                type="button"
                onClick={showConfirmation}
                className="min-h-11 rounded-lg border border-line px-4 text-sm font-semibold text-body hover:bg-wa-tint"
              >
                Sign in again
              </button>
            )}
          </LogoutConfirmation>
        </div>
      </section>
    </main>
  );
}

function getProfileErrorMessage(error) {
  if (error?.status === 404) {
    return "This Worker profile is no longer available.";
  }
  if (error?.status === 401) {
    return "Your Worker session has expired. Sign in again.";
  }
  return "We could not connect to your profile. Check your connection and retry.";
}

function WorkerLoginGate() {
  const { loading, worker, hasSession, profileError } = useWorkerAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (worker) navigate("/worker/assignments", { replace: true });
  }, [navigate, worker]);

  if (loading) return <WorkerLoading />;
  if (worker) return <WorkerLoading />;
  if (hasSession && profileError) return <WorkerProfileError />;
  return <WorkerLoginPage />;
}

function WorkerVerifyGate() {
  const {
    loading,
    worker,
    hasSession,
    profileError,
    pendingPhone,
    pendingLoginRequestId,
  } = useWorkerAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (worker) navigate("/worker/assignments", { replace: true });
    else if (
      !loading &&
      !hasSession &&
      (!pendingPhone || !pendingLoginRequestId)
    ) {
      navigate("/worker/login", { replace: true });
    }
  }, [
    hasSession,
    loading,
    navigate,
    pendingLoginRequestId,
    pendingPhone,
    worker,
  ]);

  if (loading) return <WorkerLoading />;
  if (worker) return <WorkerLoading />;
  if (hasSession && profileError) return <WorkerProfileError />;
  if (!pendingPhone || !pendingLoginRequestId) return <WorkerLoading />;
  return <WorkerVerifyOtpPage />;
}

function WorkerProtectedRoutes() {
  const { loading, worker } = useWorkerAuth();

  if (loading) return <WorkerLoading />;
  if (!worker) return <Navigate to="/worker/login" replace />;

  return (
    <Routes>
      <Route element={<WorkerLayout />}>
        <Route
          index
          element={<Navigate to="/worker/assignments" replace />}
        />
        <Route
          path="assignments"
          element={<WorkerAssignmentsPage />}
        />
        <Route
          path="assignments/:assignmentId"
          element={<WorkerAssignmentDetailPage />}
        />
      </Route>
      <Route
        path="*"
        element={<Navigate to="/worker/assignments" replace />}
      />
    </Routes>
  );
}

function WorkerRoutes() {
  return (
    <Routes>
      <Route path="login" element={<WorkerLoginGate />} />
      <Route path="verify-otp" element={<WorkerVerifyGate />} />
      <Route path="*" element={<WorkerProtectedRoutes />} />
    </Routes>
  );
}

export default function WorkerApplication() {
  return (
    <WorkerAuthProvider>
      <WorkerRoutes />
    </WorkerAuthProvider>
  );
}
