import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  buildWorkerCreatePayload,
  buildWorkerUpdatePayload,
  getWorkerManagementErrorMessage,
} from "../utils/workerManagement";

const useIsomorphicLayoutEffect =
  typeof window === "undefined" ? useEffect : useLayoutEffect;

const INPUT_CLASS =
  "w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]";
const LABEL_CLASS = "mb-1.5 block text-sm font-medium text-body";
const BUTTON_CLASS =
  "inline-flex items-center justify-center rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50";

function getDialogIdentity(dialog) {
  if (!dialog) return null;
  return JSON.stringify([
    dialog.type,
    dialog.worker?.id || null,
    dialog.nextIsActive ?? null,
  ]);
}

function initialForm(dialog) {
  if (dialog?.type === "create") {
    return {
      name: "",
      phone_number: "",
      email: "",
      department_id: "",
      whatsapp_notification_consent: false,
      consentConfirmed: false,
    };
  }
  if (dialog?.type === "edit" && dialog.worker) {
    return {
      name: dialog.worker.name,
      phone_number: dialog.worker.phone_number,
      email: dialog.worker.email || "",
      department_id: dialog.worker.department_id,
      consentConfirmed: false,
    };
  }
  return { consentConfirmed: false };
}

function getDialogTitle(dialog) {
  if (dialog?.type === "create") return "Create Worker";
  if (dialog?.type === "edit") return "Edit Worker";
  if (dialog?.type === "consent") {
    return dialog.grantConsent
      ? "Record WhatsApp consent"
      : "Revoke WhatsApp consent";
  }
  if (dialog?.type === "status") {
    return dialog.nextIsActive ? "Activate Worker" : "Deactivate Worker";
  }
  return "";
}

export default function WorkerManagementDialog({
  dialog,
  departments,
  isSuperAdmin,
  onClose,
  onSubmit,
  onSaved,
  onUnauthorized,
}) {
  const dialogRef = useRef(null);
  const submitLock = useRef(false);
  const dialogIdentity = getDialogIdentity(dialog);
  const [form, setForm] = useState(() => initialForm(dialog));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  useIsomorphicLayoutEffect(() => {
    const element = dialogRef.current;
    if (!element) return undefined;

    setForm(initialForm(dialog));
    setError("");
    if (!dialog) {
      if (element.open) element.close();
      return undefined;
    }

    if (!element.open) element.showModal();
    return undefined;
  }, [dialogIdentity]);

  function requestClose() {
    if (submitLock.current) return;
    onClose?.();
  }

  function handleCancel(event) {
    if (submitLock.current) {
      event.preventDefault();
      return;
    }
    onClose?.();
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (!dialog || submitLock.current) return;

    submitLock.current = true;
    setSubmitting(true);
    setError("");
    let payload;
    if (dialog.type === "create") {
      payload = buildWorkerCreatePayload(form);
    } else if (dialog.type === "edit") {
      payload = buildWorkerUpdatePayload(form, dialog.worker, isSuperAdmin);
      if (Object.keys(payload).length === 0) {
        setError("Change at least one supported field before saving.");
        submitLock.current = false;
        setSubmitting(false);
        return;
      }
    } else if (dialog.type === "consent") {
      payload = {
        whatsapp_notification_consent: dialog.grantConsent,
        ...(dialog.grantConsent
          ? { whatsapp_notification_consent_source: "ADMIN_RECORDED" }
          : {}),
      };
    } else {
      payload = { is_active: dialog.nextIsActive };
    }

    try {
      const result = await onSubmit(dialog, payload);
      onSaved?.(dialog, result);
      onClose?.();
    } catch (requestError) {
      if (
        requestError.status === 401 ||
        requestError.message === "UNAUTHORIZED"
      ) {
        onUnauthorized?.();
      }
      setError(getWorkerManagementErrorMessage(requestError));
    } finally {
      submitLock.current = false;
      setSubmitting(false);
    }
  }

  const activeDepartments = departments.filter(
    (department) => department.is_active
  );
  const currentDepartment = departments.find(
    (department) => department.id === dialog?.worker?.department_id
  );
  const isConsentGrant = dialog?.type === "consent" && dialog.grantConsent;
  const workerName = dialog?.worker?.name || "this Worker";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="worker-management-dialog-title"
      onCancel={handleCancel}
      onClose={() => {
        if (!submitLock.current && dialog) onClose?.();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
    >
      {dialog && (
        <div className="flex min-h-full items-start justify-center p-3 sm:items-center sm:p-6">
          <section className="my-auto w-full max-w-lg rounded-xl border border-line bg-white p-5 shadow-[0_10px_30px_rgba(0,0,0,0.2)] dark:bg-[#111B21] sm:p-6">
            <h2
              id="worker-management-dialog-title"
              className="text-lg font-semibold text-ink"
            >
              {getDialogTitle(dialog)}
            </h2>

            {dialog.type === "create" || dialog.type === "edit" ? (
              <form className="mt-5 space-y-4" onSubmit={handleSubmit}>
                <div>
                  <label className={LABEL_CLASS} htmlFor="worker-name">
                    Name
                  </label>
                  <input
                    id="worker-name"
                    className={INPUT_CLASS}
                    value={form.name}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        name: event.target.value,
                      }))
                    }
                    maxLength={255}
                    required
                    autoComplete="name"
                  />
                </div>
                <div>
                  <label className={LABEL_CLASS} htmlFor="worker-phone">
                    Phone number
                  </label>
                  <input
                    id="worker-phone"
                    className={INPUT_CLASS}
                    type="tel"
                    value={form.phone_number}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        phone_number: event.target.value,
                      }))
                    }
                    maxLength={32}
                    required
                    autoComplete="tel"
                  />
                </div>
                <div>
                  <label className={LABEL_CLASS} htmlFor="worker-email">
                    Email <span className="font-normal text-muted">(optional)</span>
                  </label>
                  <input
                    id="worker-email"
                    className={INPUT_CLASS}
                    type="email"
                    value={form.email}
                    onChange={(event) =>
                      setForm((current) => ({
                        ...current,
                        email: event.target.value,
                      }))
                    }
                    maxLength={255}
                    autoComplete="email"
                  />
                </div>
                {(dialog.type === "create" || isSuperAdmin) && (
                  <div>
                    <label className={LABEL_CLASS} htmlFor="worker-department">
                      Department
                    </label>
                    <select
                      id="worker-department"
                      className={INPUT_CLASS}
                      value={form.department_id}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          department_id: event.target.value,
                        }))
                      }
                      required={dialog.type === "create"}
                    >
                      <option value="">Select a department</option>
                      {dialog.type === "edit" &&
                        currentDepartment &&
                        !currentDepartment.is_active && (
                          <option
                            value={currentDepartment.id}
                            disabled
                          >
                            {currentDepartment.name} (Inactive)
                          </option>
                        )}
                      {activeDepartments.map((department) => (
                        <option key={department.id} value={department.id}>
                          {department.name}
                        </option>
                      ))}
                    </select>
                    {activeDepartments.length === 0 && (
                      <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
                        No active authorized departments are available.
                      </p>
                    )}
                  </div>
                )}
                {dialog.type === "create" && (
                  <div className="rounded-lg border border-line p-3">
                    <label className="flex items-start gap-3 text-sm text-body">
                      <input
                        type="checkbox"
                        checked={form.whatsapp_notification_consent}
                        onChange={(event) =>
                          setForm((current) => ({
                            ...current,
                            whatsapp_notification_consent:
                              event.target.checked,
                          }))
                        }
                        className="mt-0.5 h-4 w-4 accent-wa-teal"
                      />
                      <span>
                        The Worker has explicitly consented to WhatsApp
                        notifications.
                      </span>
                    </label>
                    {form.whatsapp_notification_consent && (
                      <p className="mt-2 pl-7 text-xs text-muted">
                        Consent will be recorded and an invitation request may
                        be queued. Delivery status is not available here.
                      </p>
                    )}
                  </div>
                )}
                {dialog.type === "edit" &&
                  form.phone_number !== dialog.worker.phone_number && (
                    <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
                      Changing the phone number invalidates existing Worker
                      sessions and revokes existing WhatsApp consent. Record
                      consent separately if the Worker has explicitly agreed
                      for the new number.
                    </p>
                  )}
                <DialogError message={error} />
                <DialogActions
                  submitting={submitting}
                  onClose={requestClose}
                  submitLabel={dialog.type === "create" ? "Create Worker" : "Save changes"}
                />
              </form>
            ) : dialog.type === "consent" ? (
              <form className="mt-4 space-y-4" onSubmit={handleSubmit}>
                <p className="text-sm text-body">
                  {dialog.grantConsent
                    ? `Granting consent can enqueue a WhatsApp invitation for ${workerName}. Delivery status is not exposed by the API.`
                    : `Revoke WhatsApp notification consent for ${workerName}? No new invitation notifications will be requested.`}
                </p>
                {dialog.grantConsent && (
                  <label className="flex items-start gap-3 rounded-lg border border-line p-3 text-sm text-body">
                    <input
                      type="checkbox"
                      checked={form.consentConfirmed}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          consentConfirmed: event.target.checked,
                        }))
                      }
                      className="mt-0.5 h-4 w-4 accent-wa-teal"
                      required
                    />
                    <span>
                      I have recorded this Worker's explicit consent to
                      WhatsApp notifications.
                    </span>
                  </label>
                )}
                <DialogError message={error} />
                <DialogActions
                  submitting={submitting}
                  onClose={requestClose}
                  submitDisabled={isConsentGrant && !form.consentConfirmed}
                  submitLabel={dialog.grantConsent ? "Record consent" : "Revoke consent"}
                  destructive={!dialog.grantConsent}
                />
              </form>
            ) : (
              <form className="mt-4 space-y-4" onSubmit={handleSubmit}>
                <p className="text-sm text-body">
                  {dialog.nextIsActive
                    ? `Activate ${workerName}. The Worker will be able to sign in again, but previously revoked sessions are not restored.`
                    : `Deactivate ${workerName}? This prevents Worker sign-in and revokes existing sessions. Reactivation will not restore those sessions.`}
                </p>
                <DialogError message={error} />
                <DialogActions
                  submitting={submitting}
                  onClose={requestClose}
                  submitLabel={dialog.nextIsActive ? "Activate Worker" : "Deactivate Worker"}
                  destructive={!dialog.nextIsActive}
                />
              </form>
            )}
          </section>
        </div>
      )}
    </dialog>
  );
}

function DialogError({ message }) {
  if (!message) return null;
  return (
    <p
      role="alert"
      className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
    >
      {message}
    </p>
  );
}

function DialogActions({
  submitting,
  onClose,
  submitLabel,
  submitDisabled = false,
  destructive = false,
}) {
  return (
    <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
      <button
        type="button"
        onClick={onClose}
        disabled={submitting}
        className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
      >
        Cancel
      </button>
      <button
        type="submit"
        disabled={submitting || submitDisabled}
        aria-busy={submitting}
        className={`${BUTTON_CLASS} ${
          destructive ? "bg-red-700 hover:bg-red-800" : ""
        }`}
      >
        {submitting ? "Saving..." : submitLabel}
      </button>
    </div>
  );
}
