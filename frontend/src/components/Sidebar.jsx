import {
  LayoutDashboard,
  FileText,
  Menu,
  X,
  MessageSquareText,
  LogOut,
  UsersRound,
  History,
  UserRound,
  Building2,
} from "lucide-react";
import LogoutConfirmation from "./LogoutConfirmation";
import { getNavigationItems } from "../utils/dashboardNavigation";
import { getAdminRoleLabel } from "../utils/adminRoleLabel";

const NAV_ICONS = {
  dashboard: LayoutDashboard,
  complaints: FileText,
  "worker-management": UsersRound,
  "admin-management": UsersRound,
  "admin-activity": History,
  "department-management": Building2,
  "my-account": UserRound,
};

export default function Sidebar({
  isOpen,
  onClose,
  activePage = "dashboard",
  onNavigate,
  admin,
  onLogout,
}) {
  const navItems = getNavigationItems(admin?.role);
  const initials = admin?.name
    ? admin.name
        .split(/\s+/)
        .map((p) => p[0])
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "AD";

  return (
    <>
      {isOpen && (
        <button
          type="button"
          aria-label="Close sidebar"
          className="fixed inset-0 z-20 bg-slate-900/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-white lg:hidden"
          onClick={onClose}
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-64 flex-col justify-between bg-gradient-to-b from-[#075E54] to-[#064A42] text-white/80 transition-transform duration-150 lg:static lg:translate-x-0 ${
          isOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div>
          <div className="flex h-16 items-center justify-between border-b border-white/10 px-6">
            <div className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-wa-green text-wa-teal-dark">
                <MessageSquareText className="h-5 w-5" />
              </span>
              <span className="text-lg font-semibold tracking-tight text-white">
                Complaint Admin
              </span>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1 text-white/70 transition duration-150 hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#25D366] lg:hidden"
              aria-label="Close sidebar"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <nav aria-label="Main navigation" className="mt-6 space-y-1 px-3">
            {navItems.map((item) => {
              const Icon = NAV_ICONS[item.id];
              const isActive = activePage === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={isActive ? "page" : undefined}
                  onClick={() => {
                    onNavigate?.(item.id);
                    onClose?.();
                  }}
                  className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition duration-150 ${
                    isActive
                      ? "border-l-[3px] border-[#25D366] bg-white/20 text-white"
                      : "text-white/80 hover:bg-white/10 hover:text-white"
                  } focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#25D366] focus-visible:ring-offset-2 focus-visible:ring-offset-[#075E54]`}
                >
                  <Icon className="h-5 w-5" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-white/10 p-4">
          <div className="flex items-center justify-between gap-3 rounded-lg bg-white/10 px-3 py-2.5">
            <div className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-wa-green text-xs font-semibold text-wa-teal-dark">
                {initials}
              </span>
              <div className="leading-tight">
                <p className="text-sm font-medium text-white">
                  {admin?.name || "Admin User"}
                </p>
                <p className="text-xs text-white/65">
                  {getAdminRoleLabel(admin?.role)}
                </p>
              </div>
            </div>
            <LogoutConfirmation onConfirm={onLogout}>
              {(showConfirmation) => (
                <button
                  type="button"
                  onClick={showConfirmation}
                  className="rounded-lg p-1.5 text-white/70 transition duration-150 hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#25D366]"
                  aria-label="Logout"
                  title="Logout"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              )}
            </LogoutConfirmation>
          </div>
        </div>
      </aside>
    </>
  );
}

export function MobileMenuButton({ onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="rounded-lg p-2 text-body transition duration-150 hover:bg-wa-tint focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal lg:hidden"
      aria-label="Open sidebar"
    >
      <Menu className="h-5 w-5" />
    </button>
  );
}
