import { ClipboardList, LogOut, UserRound } from "lucide-react";
import { Link, Outlet, useNavigate } from "react-router-dom";
import LogoutConfirmation from "../components/LogoutConfirmation";
import { useWorkerAuth } from "./WorkerAuthContext";

export default function WorkerLayout() {
  const { worker, logout } = useWorkerAuth();
  const navigate = useNavigate();
  const initials = worker?.name
    ? worker.name
        .split(/\s+/)
        .map((part) => part[0])
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "WK";

  function handleLogout() {
    logout();
    navigate("/worker/login", { replace: true });
  }

  return (
    <div className="min-h-screen bg-surface">
      <header className="sticky top-0 z-20 border-b border-line bg-white/95 shadow-sm backdrop-blur dark:bg-[#111B21]/95">
        <div className="mx-auto flex min-h-16 max-w-5xl items-center justify-between gap-3 px-4 py-2 sm:px-6">
          <Link
            to="/worker/assignments"
            className="flex min-w-0 items-center gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal"
          >
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-wa-tint text-wa-teal-dark">
              <ClipboardList className="h-5 w-5" aria-hidden="true" />
            </span>
            <span className="min-w-0">
              <span className="block truncate text-sm font-bold text-ink sm:text-base">
                Field workspace
              </span>
              <span className="hidden text-xs text-muted sm:block">
                WhatsApp Complaint System
              </span>
            </span>
          </Link>

          <div className="flex items-center gap-2 sm:gap-4">
            <Link
              to="/worker/assignments"
              className="hidden min-h-11 items-center rounded-lg px-3 text-sm font-semibold text-body hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal sm:inline-flex"
            >
              My assignments
            </Link>
            <LogoutConfirmation onConfirm={handleLogout}>
              {(showConfirmation) => (
                <button
                  type="button"
                  onClick={showConfirmation}
                  aria-label="Logout"
                  className="inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-lg border border-line px-2.5 text-sm font-semibold text-body hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal sm:px-3"
                >
                  <LogOut className="h-4 w-4" aria-hidden="true" />
                  Logout
                </button>
              )}
            </LogoutConfirmation>
            <details className="relative">
              <summary
                aria-label="Worker profile menu"
                className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded-full p-1 pr-3 hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal [&::-webkit-details-marker]:hidden"
              >
                <span className="flex h-9 w-9 items-center justify-center rounded-full bg-wa-teal text-xs font-bold text-white">
                  {initials}
                </span>
                <span className="hidden max-w-36 truncate text-sm font-semibold text-ink sm:block">
                  {worker?.name}
                </span>
                <UserRound
                  className="h-4 w-4 text-muted sm:hidden"
                  aria-hidden="true"
                />
              </summary>
              <div className="absolute right-0 mt-2 w-64 rounded-xl border border-line bg-white p-4 shadow-xl dark:bg-[#182229]">
                <p className="truncate text-sm font-semibold text-ink">
                  {worker?.name}
                </p>
                <p className="mt-1 text-xs text-muted">
                  {worker?.department_name}
                </p>
                {worker?.phone_number && (
                  <p className="mt-1 text-xs text-muted">
                    {worker.phone_number}
                  </p>
                )}
              </div>
            </details>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-5xl px-4 py-5 sm:px-6 sm:py-8">
        <Outlet />
      </main>
    </div>
  );
}
