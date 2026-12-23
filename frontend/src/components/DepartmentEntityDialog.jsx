import { useEffect, useRef, useState } from "react";
import { LoaderCircle, X } from "lucide-react";
import {
  buildCategoryPayload,
  buildDepartmentPayload,
  getDepartmentManagementErrorMessage,
  validateCategoryForm,
  validateDepartmentForm,
} from "../utils/departmentManagement";

function getInitialValues(type, record) {
  return {
    name: record?.name || "",
    slug: record?.slug || "",
    description: record?.description || "",
    is_active: record?.is_active ?? true,
  };
}

function getFieldErrors(error) {
  if (!Array.isArray(error?.detail)) return {};
  const fieldErrors = {};
  for (const item of error.detail) {
    const field = Array.isArray(item.loc)
      ? item.loc.find((part) =>
          ["name", "slug", "description", "is_active"].includes(part)
        )
      : null;
    if (field && !fieldErrors[field]) fieldErrors[field] = item.msg;
  }
  return fieldErrors;
}

export default function DepartmentEntityDialog({
  open,
  type,
  record = null,
  onClose,
  onSubmit,
  onSuccess,
  onUnauthorized,
}) {
  const dialogRef = useRef(null);
  const submissionLock = useRef(false);
  const [values, setValues] = useState(() => getInitialValues(type, record));
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [pendingDeactivation, setPendingDeactivation] = useState(null);
  const isCategory = type === "category";
  const isEditing = Boolean(record);
  const title = `${isEditing ? "Edit" : "Create"} ${
    isCategory ? "category" : "department"
  }`;

  useEffect(() => {
    setValues(getInitialValues(type, record));
    setFieldErrors({});
    setFormError("");
    setPendingDeactivation(null);
  }, [open, record, type]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  function changeValue(field, value) {
    setValues((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
    setFormError("");
  }

  async function save(payload) {
    if (submissionLock.current) return;
    submissionLock.current = true;
    setSubmitting(true);
    setFormError("");
    try {
      await onSubmit(payload);
      onSuccess?.();
    } catch (error) {
      if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
        onUnauthorized?.();
      }
      setFieldErrors(getFieldErrors(error));
      setFormError(
        getDepartmentManagementErrorMessage(
          error,
          `Unable to save the ${isCategory ? "category" : "department"}.`
        )
      );
    } finally {
      submissionLock.current = false;
      setSubmitting(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    const errors = isCategory
      ? validateCategoryForm(values)
      : validateDepartmentForm(values);
    setFieldErrors(errors);
    setFormError("");
    if (Object.keys(errors).length > 0) return;

    const payload = isCategory
      ? buildCategoryPayload(values, record)
      : buildDepartmentPayload(values, record);
    if (record && Object.keys(payload).length === 0) {
      onClose?.();
      return;
    }
    if (
      !isCategory &&
      record?.is_active &&
      payload.is_active === false
    ) {
      setPendingDeactivation(payload);
      return;
    }
    void save(payload);
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="department-entity-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!submitting) onClose?.();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
    >
      <div className="flex min-h-full items-start justify-center p-3 sm:items-center sm:p-6">
        <section className="my-auto w-full max-w-xl rounded-xl border border-line bg-white shadow-[0_10px_30px_rgba(0,0,0,0.2)] dark:bg-[#111B21]">
          <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-4 sm:px-6">
            <div>
              <h2
                id="department-entity-dialog-title"
                className="text-lg font-semibold text-ink"
              >
                {title}
              </h2>
              <p className="mt-1 text-sm text-muted">
                {isCategory
                  ? "Maintain the complaint category details and status."
                  : "Maintain the department details and status."}
              </p>
            </div>
            <button
              type="button"
              onClick={onClose}
              disabled={submitting}
              aria-label={`Close ${title.toLowerCase()} dialog`}
              className="rounded-lg p-1.5 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:hover:bg-white/10 dark:hover:text-wa-green"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>

          <form onSubmit={submit} noValidate>
            <div className="space-y-4 p-5 sm:p-6">
              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-body">
                  {isCategory ? "Category name" : "Department name"}
                </span>
                <input
                  type="text"
                  required
                  maxLength={255}
                  value={values.name}
                  onChange={(event) => changeValue("name", event.target.value)}
                  aria-invalid={Boolean(fieldErrors.name)}
                  aria-describedby={
                    fieldErrors.name ? "department-entity-name-error" : undefined
                  }
                  className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
                />
                {fieldErrors.name && (
                  <span
                    id="department-entity-name-error"
                    className="mt-1 block text-xs text-red-700 dark:text-red-300"
                  >
                    {fieldErrors.name}
                  </span>
                )}
              </label>

              {isCategory && (
                <label className="block">
                  <span className="mb-1.5 block text-sm font-medium text-body">
                    Slug
                  </span>
                  <input
                    type="text"
                    required
                    maxLength={100}
                    pattern="[a-z0-9]+(-[a-z0-9]+)*"
                    value={values.slug}
                    onChange={(event) =>
                      changeValue("slug", event.target.value)
                    }
                    aria-invalid={Boolean(fieldErrors.slug)}
                    aria-describedby={
                      fieldErrors.slug
                        ? "department-entity-slug-error"
                        : "department-entity-slug-help"
                    }
                    className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
                  />
                  <span
                    id={
                      fieldErrors.slug
                        ? "department-entity-slug-error"
                        : "department-entity-slug-help"
                    }
                    className={`mt-1 block text-xs ${
                      fieldErrors.slug
                        ? "text-red-700 dark:text-red-300"
                        : "text-muted"
                    }`}
                  >
                    {fieldErrors.slug ||
                      "Use lowercase letters, numbers, and hyphens."}
                  </span>
                </label>
              )}

              <label className="block">
                <span className="mb-1.5 block text-sm font-medium text-body">
                  Description <span className="text-muted">(optional)</span>
                </span>
                <textarea
                  rows={3}
                  value={values.description}
                  onChange={(event) =>
                    changeValue("description", event.target.value)
                  }
                  className="w-full resize-y rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:border-wa-green focus:ring-4 focus:ring-wa-green/25 dark:bg-[#182229]"
                />
              </label>

              {(isCategory || isEditing) && (
                <label className="flex items-center gap-2 text-sm text-body">
                  <input
                    type="checkbox"
                    checked={values.is_active}
                    onChange={(event) =>
                      changeValue("is_active", event.target.checked)
                    }
                    className="h-4 w-4 rounded border-line text-wa-teal focus:ring-wa-green"
                  />
                  Active
                </label>
              )}

              {formError && (
                <p
                  role="alert"
                  className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
                >
                  {formError}
                </p>
              )}

              {pendingDeactivation && (
                <div
                  role="alertdialog"
                  aria-modal="true"
                  aria-labelledby="department-deactivation-title"
                  className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100"
                >
                  <h3
                    id="department-deactivation-title"
                    className="text-sm font-semibold"
                  >
                    Deactivate this department?
                  </h3>
                  <p className="mt-1 text-sm">
                    Existing memberships and category mappings will be
                    retained.
                  </p>
                  <div className="mt-3 flex flex-wrap justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setPendingDeactivation(null)}
                      disabled={submitting}
                      className="rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium text-body focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:bg-[#182229]"
                    >
                      Keep active
                    </button>
                    <button
                      type="button"
                      autoFocus
                      onClick={() => {
                        const payload = pendingDeactivation;
                        setPendingDeactivation(null);
                        void save(payload);
                      }}
                      disabled={submitting}
                      className="rounded-lg bg-wa-teal px-3 py-2 text-sm font-semibold text-white focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:opacity-50"
                    >
                      Deactivate
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="flex flex-col-reverse gap-2 border-t border-line px-5 py-4 sm:flex-row sm:justify-end sm:px-6">
              <button
                type="button"
                onClick={onClose}
                disabled={submitting}
                className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting || Boolean(pendingDeactivation)}
                aria-busy={submitting}
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting && (
                  <LoaderCircle
                    className="h-4 w-4 animate-spin"
                    aria-hidden="true"
                  />
                )}
                {submitting ? "Saving…" : isEditing ? "Save changes" : "Create"}
              </button>
            </div>
          </form>
        </section>
      </div>
    </dialog>
  );
}
