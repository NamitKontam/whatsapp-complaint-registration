import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { LoaderCircle } from "lucide-react";
import {
  updateAdminActivation,
  updateAdminRole,
} from "../services/adminApi";
import { getAdminRoleLabel } from "../utils/adminRoleLabel";

const useIsomorphicLayoutEffect =
  typeof window === "undefined" ? useEffect : useLayoutEffect;

export function getAdminManagementActionIdentity(action) {
  if (!action) return null;
  return JSON.stringify([
    action.type,
    action.account.id,
    action.type === "role" ? action.nextRole : action.nextIsActive,
  ]);
}

export function createAdminManagementRequestGuard() {
  let generation = 0;
  return {
    invalidate() {
      generation += 1;
      return generation;
    },
    getCurrent() {
      return generation;
    },
    isCurrent(requestGeneration) {
      return requestGeneration === generation;
    },
  };
}

export function getAdminManagementActionDialogError(errorState, actionIdentity) {
  return errorState.actionIdentity === actionIdentity ? errorState.message : "";
}

export function getAdminManagementActionButtonState(action, submitting) {
  const isRoleChange = action.type === "role";
  const targetRole = getAdminRoleLabel(action.nextRole);
  return {
    disabled: submitting,
    busy: submitting,
    label: submitting
      ? "Saving…"
      : isRoleChange
        ? `Change role to ${targetRole}`
        : action.nextIsActive
          ? "Activate account"
          : "Deactivate account",
  };
}

export function getAdminManagementActionErrorMessage(error, action) {
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to continue.";
  }
  if (error?.status === 403) {
    const detail =
      typeof error.detail === "string" && error.detail
        ? ` ${error.detail}`
        : "";
    return `This action is not permitted.${detail}`;
  }
  if (error?.status === 404) {
    return "This admin account could not be found. It may no longer exist.";
  }
  if (error?.status === 409) {
    if (error.detail === "At least one active Superadmin must remain") {
      return `At least one active ${getAdminRoleLabel("SUPER_ADMIN")} must remain`;
    }
    return (
      (typeof error.detail === "string" && error.detail) ||
      error.message ||
      "This change conflicts with the current admin account state."
    );
  }
  return (
    error?.message ||
    `Unable to change this admin's ${
      action.type === "role" ? "role" : "account status"
    }. Please try again.`
  );
}

export async function submitAdminManagementAction({
  token,
  action,
  submissionLock,
  changeRole = updateAdminRole,
  changeActivation = updateAdminActivation,
  isCurrent = () => true,
  onSuccess,
}) {
  if (submissionLock.current) return { status: "duplicate" };

  submissionLock.current = true;
  try {
    const updatedAdmin =
      action.type === "role"
        ? await changeRole(token, action.account.id, action.nextRole)
        : await changeActivation(
            token,
            action.account.id,
            action.nextIsActive
          );
    if (!isCurrent()) return { status: "stale" };
    onSuccess?.(updatedAdmin);
    return { status: "success", admin: updatedAdmin };
  } catch (error) {
    if (!isCurrent()) return { status: "stale" };
    return { status: "error", error };
  } finally {
    submissionLock.current = false;
  }
}

export function cancelAdminManagementAction({ submissionLock, onCancel }) {
  if (submissionLock.current) return false;
  onCancel?.();
  return true;
}

export default function AdminManagementActionDialog({
  open,
  action,
  token,
  onClose,
  onUnauthorized,
  onSuccess,
}) {
  const dialogRef = useRef(null);
  const confirmButtonRef = useRef(null);
  const submissionLock = useRef(false);
  const requestGuardRef = useRef(null);
  const dialogContextRef = useRef({ open: false, actionIdentity: null });
  if (requestGuardRef.current === null) {
    requestGuardRef.current = createAdminManagementRequestGuard();
  }
  const [submitting, setSubmitting] = useState(false);
  const [errorState, setErrorState] = useState({
    actionIdentity: null,
    message: "",
  });
  const actionIdentity = getAdminManagementActionIdentity(action);
  const errorMessage = getAdminManagementActionDialogError(
    errorState,
    actionIdentity
  );

  useIsomorphicLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;

    const requestGeneration = requestGuardRef.current.invalidate();
    dialogContextRef.current = {
      open: Boolean(open && action),
      actionIdentity: open && action ? actionIdentity : null,
    };
    setErrorState({ actionIdentity, message: "" });
    if (!submissionLock.current) setSubmitting(false);

    if (!open || !action) {
      if (dialog.open) dialog.close();
    } else {
      if (!dialog.open) dialog.showModal();
      confirmButtonRef.current?.focus();
    }

    return () => {
      if (requestGuardRef.current.isCurrent(requestGeneration)) {
        requestGuardRef.current.invalidate();
      }
      dialogContextRef.current = { open: false, actionIdentity: null };
    };
  }, [open, actionIdentity]);

  function requestClose() {
    cancelAdminManagementAction({ submissionLock, onCancel: onClose });
  }

  function handleCancel(event) {
    if (!cancelAdminManagementAction({ submissionLock, onCancel: onClose })) {
      event.preventDefault();
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (!action || submissionLock.current) return;

    const requestGeneration = requestGuardRef.current.getCurrent();
    const isCurrent = () =>
      requestGuardRef.current.isCurrent(requestGeneration) &&
      dialogContextRef.current.open &&
      dialogContextRef.current.actionIdentity === actionIdentity;

    setErrorState({ actionIdentity, message: "" });
    setSubmitting(true);
    const result = await submitAdminManagementAction({
      token,
      action,
      submissionLock,
      isCurrent,
      onSuccess: () => onSuccess?.(action),
    });

    if (result.status === "stale" || !isCurrent()) {
      if (
        dialogContextRef.current.open &&
        !submissionLock.current
      ) {
        setSubmitting(false);
      }
      return;
    }

    setSubmitting(false);
    if (result.status !== "error") return;
    if (
      result.error.status === 401 ||
      result.error.message === "UNAUTHORIZED"
    ) {
      onUnauthorized?.();
    }
    if (!isCurrent()) return;
    setErrorState({
      actionIdentity,
      message: getAdminManagementActionErrorMessage(result.error, action),
    });
  }

  if (!action) {
    return (
      <dialog
        ref={dialogRef}
        aria-labelledby="admin-management-action-title"
        aria-describedby="admin-management-action-description"
        onCancel={handleCancel}
        onClose={() => {
          if (!submissionLock.current) onClose?.();
        }}
        className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
      />
    );
  }

  const isRoleChange = action.type === "role";
  const targetRole = getAdminRoleLabel(action.nextRole);
  const submitButtonState = getAdminManagementActionButtonState(
    action,
    submitting
  );
  const heading = isRoleChange
    ? `Change ${action.account.name}'s role?`
    : `${action.nextIsActive ? "Activate" : "Deactivate"} ${
        action.account.name
      }?`;
  const description = isRoleChange
    ? `This will change ${action.account.name}'s role from ${
        getAdminRoleLabel(action.account.role)
      } to ${targetRole}.`
    : `This will change ${action.account.name}'s account status from ${
        action.account.is_active ? "Active" : "Inactive"
      } to ${action.nextIsActive ? "Active" : "Inactive"}. ${
        action.nextIsActive
          ? "This will restore access to the admin system."
          : "Deactivation will prevent access to the admin system."
      }`;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="admin-management-action-title"
      aria-describedby="admin-management-action-description"
      onCancel={handleCancel}
      onClose={() => {
        if (!submissionLock.current) onClose?.();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
    >
      <div className="flex min-h-full items-start justify-center p-3 sm:items-center sm:p-6">
        <section className="my-auto w-full max-w-lg rounded-xl border border-line bg-white p-5 shadow-[0_10px_30px_rgba(0,0,0,0.2)] dark:bg-[#111B21] sm:p-6">
          <h2
            id="admin-management-action-title"
            className="text-lg font-semibold text-ink"
          >
            {heading}
          </h2>
          <p
            id="admin-management-action-description"
            className="mt-2 text-sm text-muted"
          >
            {description}
          </p>

          {errorMessage && (
            <p
              role="alert"
              className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
            >
              {errorMessage}
            </p>
          )}

          <form onSubmit={handleSubmit}>
            <div className="mt-6 flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
              <button
                type="button"
                onClick={requestClose}
                disabled={submitButtonState.disabled}
                className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                ref={confirmButtonRef}
                type="submit"
                disabled={submitButtonState.disabled}
                aria-busy={submitButtonState.busy}
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitButtonState.busy && (
                  <LoaderCircle
                    className="h-4 w-4 animate-spin"
                    aria-hidden="true"
                  />
                )}
                {submitButtonState.label}
              </button>
            </div>
          </form>
        </section>
      </div>
    </dialog>
  );
}
