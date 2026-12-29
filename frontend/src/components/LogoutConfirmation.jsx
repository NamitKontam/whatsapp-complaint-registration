import { createPortal } from "react-dom";
import { useEffect, useRef, useState } from "react";

export default function LogoutConfirmation({ onConfirm, children }) {
  const [open, setOpen] = useState(false);
  const confirmedRef = useRef(false);
  const confirmButtonRef = useRef(null);
  const triggerRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
      }
    };

    const previousBodyOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.addEventListener("keydown", handleKeyDown);
    confirmButtonRef.current?.focus();
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousBodyOverflow;
      if (triggerRef.current?.isConnected) triggerRef.current.focus();
    };
  }, [open]);

  function showConfirmation() {
    triggerRef.current = document.activeElement;
    confirmedRef.current = false;
    setOpen(true);
  }

  function confirmLogout() {
    if (confirmedRef.current) return;
    confirmedRef.current = true;
    setOpen(false);
    onConfirm();
  }

  return (
    <>
      {children(showConfirmation)}
      {open &&
        createPortal(
          <div
            className="fixed inset-0 z-[100] flex h-screen w-full items-center justify-center overflow-y-auto bg-slate-900/60 p-4"
            onClick={(event) => {
              if (event.target === event.currentTarget) setOpen(false);
            }}
          >
            <section
              role="dialog"
              aria-modal="true"
              aria-labelledby="logout-confirmation-title"
              aria-describedby="logout-confirmation-message"
              className="max-h-[calc(100vh-2rem)] w-full max-w-md overflow-y-auto rounded-xl border border-line bg-white p-6 shadow-[0_10px_40px_rgba(0,0,0,0.2)] dark:bg-[#111B21]"
            >
              <h2
                id="logout-confirmation-title"
                className="text-lg font-semibold text-ink"
              >
                Log out?
              </h2>
              <p
                id="logout-confirmation-message"
                className="mt-2 text-sm text-muted"
              >
                Are you sure you want to log out of your account?
              </p>
              <div className="mt-6 flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229] dark:hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  ref={confirmButtonRef}
                  type="button"
                  onClick={confirmLogout}
                  className="rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30"
                >
                  Log out
                </button>
              </div>
            </section>
          </div>,
          document.body
        )}
    </>
  );
}
