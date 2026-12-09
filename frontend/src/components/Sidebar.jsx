import {
  LayoutDashboard,
  FileText,
  Users,
  Menu,
  X,
  MessageSquareText,
  LogOut,
} from "lucide-react";

const NAV_ITEMS = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard, active: true },
  { id: "complaints", label: "Complaints", icon: FileText, active: false },
  { id: "admins", label: "Admins", icon: Users, active: false },
];

export default function Sidebar({ isOpen, onClose }) {
  return (
    <>
      {isOpen && (
        <div
          className="fixed inset-0 z-20 bg-slate-900/50 lg:hidden"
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
              className="rounded-lg p-1 text-white/70 transition duration-150 hover:bg-white/10 hover:text-white lg:hidden"
              aria-label="Close sidebar"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          <nav className="mt-6 space-y-1 px-3">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              return (
                <a
                  key={item.id}
                  href={`#${item.id}`}
                  className={`flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition duration-150 ${
                    item.active
                      ? "border-l-[3px] border-[#25D366] bg-white/20 text-white"
                      : "text-white/80 hover:bg-white/10 hover:text-white"
                  }`}
                >
                  <Icon className="h-5 w-5" />
                  {item.label}
                </a>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-white/10 p-4">
          <div className="flex items-center justify-between gap-3 rounded-lg bg-white/10 px-3 py-2.5">
            <div className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-wa-green text-xs font-semibold text-wa-teal-dark">
                AD
              </span>
              <div className="leading-tight">
                <p className="text-sm font-medium text-white">Admin User</p>
                <p className="text-xs text-white/65">Administrator</p>
              </div>
            </div>
            <button
              type="button"
              className="rounded-lg p-1.5 text-white/70 transition duration-150 hover:bg-white/10 hover:text-white"
              aria-label="Logout"
              title="Logout"
            >
              <LogOut className="h-4 w-4" />
            </button>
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
      className="rounded-lg p-2 text-body transition duration-150 hover:bg-wa-tint lg:hidden"
      aria-label="Open sidebar"
    >
      <Menu className="h-5 w-5" />
    </button>
  );
}
