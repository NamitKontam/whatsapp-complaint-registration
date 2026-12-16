import { useEffect, useReducer, useRef, useState } from "react";
import { Eye, EyeOff, X } from "lucide-react";
import {
  createAdminAccount,
  fetchAdminAccount,
  updateAdminProfile,
} from "../services/adminApi";

const EMPTY_ADMIN_FORM = {
  name: "",
  email: "",
  initialPassword: "",
};

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const EMPTY_PROFILE_VALUES = { name: "", email: "" };

function createAdminProfileState(adminId = null, status = "idle") {
  return {
    adminId,
    status,
    values: EMPTY_PROFILE_VALUES,
    original: null,
    fieldErrors: {},
    formError: "",
  };
}

export function adminProfileStateReducer(state, action) {
  if (action.type === "begin") {
    return createAdminProfileState(action.adminId, "loading");
  }
  if (action.type === "reset") {
    return createAdminProfileState();
  }
  if (action.adminId !== state.adminId) return state;

  if (action.type === "loaded") {
    const values = { name: action.admin.name, email: action.admin.email };
    return {
      ...state,
      status: "ready",
      values,
      original: values,
      fieldErrors: {},
      formError: "",
    };
  }
  if (action.type === "load-error") {
    return { ...state, status: "error", formError: action.message };
  }
  if (action.type === "change") {
    return {
      ...state,
      values: { ...state.values, [action.field]: action.value },
      fieldErrors: { ...state.fieldErrors, [action.field]: undefined },
      formError: "",
    };
  }
  if (action.type === "validation-error") {
    return { ...state, fieldErrors: action.errors };
  }
  if (action.type === "submit-error") {
    return {
      ...state,
      fieldErrors: action.fieldErrors || {},
      formError: action.message,
    };
  }
  return state;
}

export function validateAdminProfileForm(values) {
  const errors = {};
  const name = typeof values.name === "string" ? values.name.trim() : "";
  const email = typeof values.email === "string" ? values.email.trim() : "";

  if (!name) {
    errors.name = "Name is required.";
  } else if (name.length > 255) {
    errors.name = "Name must be 255 characters or fewer.";
  }

  if (!email) {
    errors.email = "Email is required.";
  } else if (email.length > 255) {
    errors.email = "Email must be 255 characters or fewer.";
  } else if (!EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  return errors;
}

export function buildAdminProfilePayload(values, original) {
  const name = values.name.trim();
  const email = values.email.trim();
  const payload = {};

  if (name !== original.name) payload.name = name;
  if (email.toLowerCase() !== original.email.trim().toLowerCase()) {
    payload.email = email;
  }
  return Object.keys(payload).length ? payload : null;
}

export async function loadAdminProfile({
  adminId,
  token,
  isCurrent = () => true,
  fetchAccount = fetchAdminAccount,
}) {
  try {
    const admin = await fetchAccount(token, adminId);
    return isCurrent()
      ? { status: "success", admin }
      : { status: "stale" };
  } catch (error) {
    return isCurrent() ? { status: "error", error } : { status: "stale" };
  }
}

function getValidationFieldErrors(error) {
  if (!Array.isArray(error?.detail)) return {};
  const fieldErrors = {};
  for (const item of error.detail) {
    const field = Array.isArray(item.loc)
      ? item.loc.find((part) => part === "name" || part === "email")
      : null;
    if (field && !fieldErrors[field]) fieldErrors[field] = item.msg;
  }
  return fieldErrors;
}

export function getAdminProfileErrorMessage(error) {
  if (error?.status === 409) {
    return error.message || "An Admin with this email already exists";
  }
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to edit this profile.";
  }
  if (error?.status === 403 || error?.status === 404) {
    return error.message || "Unable to find or access this admin account.";
  }
  if (error?.status === 422) {
    return typeof error.detail === "string"
      ? error.detail
      : "Please check the name and email and try again.";
  }
  return error?.message || "Unable to update the admin profile. Please try again.";
}

export async function submitAdminProfileUpdate({
  token,
  adminId,
  values,
  original,
  submissionLock,
  updateProfile = updateAdminProfile,
  onSuccess,
}) {
  if (submissionLock.current) return { status: "duplicate" };

  const errors = validateAdminProfileForm(values);
  if (Object.keys(errors).length) return { status: "invalid", errors };

  const payload = buildAdminProfilePayload(values, original);
  if (!payload) return { status: "unchanged" };

  submissionLock.current = true;
  try {
    const admin = await updateProfile(token, adminId, payload);
    onSuccess?.(admin);
    return { status: "success", admin };
  } catch (error) {
    return {
      status: "error",
      error,
      fieldErrors: getValidationFieldErrors(error),
    };
  } finally {
    submissionLock.current = false;
  }
}

export function validateAdminCreateForm(values) {
  const errors = {};
  const name = typeof values.name === "string" ? values.name.trim() : "";
  const email = typeof values.email === "string" ? values.email.trim() : "";
  const password =
    typeof values.initialPassword === "string" ? values.initialPassword : "";

  if (!name) {
    errors.name = "Full name is required.";
  } else if (name.length > 255) {
    errors.name = "Full name must be 255 characters or fewer.";
  }

  if (!email) {
    errors.email = "Email is required.";
  } else if (email.length > 255) {
    errors.email = "Email must be 255 characters or fewer.";
  } else if (!EMAIL_PATTERN.test(email)) {
    errors.email = "Enter a valid email address.";
  }

  if (!password) {
    errors.initialPassword = "Initial password is required.";
  } else if (!password.trim()) {
    errors.initialPassword = "Initial password cannot be blank.";
  } else if (Array.from(password).length < 12) {
    errors.initialPassword = "Initial password must be at least 12 characters.";
  }

  return errors;
}

export function buildAdminCreatePayload(values) {
  return {
    name: values.name.trim(),
    email: values.email.trim(),
    initial_password: values.initialPassword,
  };
}

export async function submitAdminCreation({
  token,
  values,
  submissionLock,
  createAccount = createAdminAccount,
  onSuccess,
}) {
  if (submissionLock.current) {
    return { status: "duplicate" };
  }

  const errors = validateAdminCreateForm(values);
  if (Object.keys(errors).length > 0) {
    return { status: "invalid", errors };
  }

  submissionLock.current = true;
  try {
    const admin = await createAccount(token, buildAdminCreatePayload(values));
    onSuccess?.(admin);
    return { status: "success", admin };
  } catch (error) {
    return { status: "error", error };
  } finally {
    submissionLock.current = false;
  }
}

export function getAdminCreateErrorMessage(error) {
  if (error?.status === 409) {
    return "An admin account with this email already exists. Use a different email.";
  }
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to create an admin account.";
  }
  if (error?.status === 403) {
    return error.message || "You do not have permission to create admin accounts.";
  }
  if (error?.status === 422) {
    return "Please check the name, email, and password and try again.";
  }
  return error?.message || "Unable to create the admin account. Please try again.";
}

export default function AdminAccountFormDialog({
  open,
  mode = "create",
  adminId = null,
  token,
  onClose,
  onUnauthorized,
  onSuccess,
}) {
  const dialogRef = useRef(null);
  const nameInputRef = useRef(null);
  const submissionLock = useRef(false);
  const [values, setValues] = useState(EMPTY_ADMIN_FORM);
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [profileState, dispatchProfileState] = useReducer(
    adminProfileStateReducer,
    undefined,
    () => createAdminProfileState()
  );
  const [profileLoadAttempt, setProfileLoadAttempt] = useState(0);
  const isEditing = mode === "edit";
  const displayedValues = isEditing ? profileState.values : values;
  const displayedFieldErrors = isEditing
    ? profileState.fieldErrors
    : fieldErrors;
  const displayedFormError = isEditing ? profileState.formError : formError;
  const profileLoading =
    isEditing &&
    (profileState.adminId !== adminId ||
      profileState.status === "idle" ||
      profileState.status === "loading");
  const profileFailed = isEditing && profileState.status === "error";

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;

    if (!open) {
      if (dialog.open) dialog.close();
      setValues(EMPTY_ADMIN_FORM);
      setFieldErrors({});
      setFormError("");
      setShowPassword(false);
      dispatchProfileState({ type: "reset" });
      return undefined;
    }

    if (!dialog.open) dialog.showModal();
    if (isEditing && adminId) {
      dispatchProfileState({ type: "begin", adminId });
      let active = true;
      loadAdminProfile({
        adminId,
        token,
        isCurrent: () => active,
      }).then((result) => {
        if (!active || result.status === "stale") return;
        if (result.status === "success") {
          dispatchProfileState({
            type: "loaded",
            adminId,
            admin: result.admin,
          });
          nameInputRef.current?.focus();
          return;
        }
        if (
          result.error.status === 401 ||
          result.error.message === "UNAUTHORIZED"
        ) {
          onUnauthorized?.();
        }
        dispatchProfileState({
          type: "load-error",
          adminId,
          message: getAdminProfileErrorMessage(result.error),
        });
      });
      return () => {
        active = false;
      };
    }

    if (!isEditing) {
      nameInputRef.current?.focus();
    }
    return undefined;
  }, [open, isEditing, adminId, token, profileLoadAttempt, onUnauthorized]);

  function requestClose() {
    if (submissionLock.current) return;
    onClose?.();
  }

  function handleCancel(event) {
    if (submissionLock.current) {
      event.preventDefault();
      return;
    }
    onClose?.();
  }

  function handleChange(field, value) {
    if (isEditing) {
      dispatchProfileState({
        type: "change",
        adminId,
        field,
        value,
      });
      return;
    }
    setValues((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => {
      if (!current[field]) return current;
      const next = { ...current };
      delete next[field];
      return next;
    });
    setFormError("");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submissionLock.current) return;

    if (isEditing) {
      setSubmitting(true);
      try {
        const result = await submitAdminProfileUpdate({
          token,
          adminId,
          values: profileState.values,
          original: profileState.original || EMPTY_PROFILE_VALUES,
          submissionLock,
          onSuccess,
        });
        if (result.status === "invalid") {
          dispatchProfileState({
            type: "validation-error",
            adminId,
            errors: result.errors,
          });
        } else if (result.status === "error") {
          if (
            result.error.status === 401 ||
            result.error.message === "UNAUTHORIZED"
          ) {
            onUnauthorized?.();
          }
          dispatchProfileState({
            type: "submit-error",
            adminId,
            fieldErrors: result.fieldErrors,
            message: getAdminProfileErrorMessage(result.error),
          });
        }
      } finally {
        setSubmitting(false);
      }
      return;
    }

    setFormError("");
    setFieldErrors({});
    setShowPassword(false);
    setSubmitting(true);

    try {
      const result = await submitAdminCreation({
        token,
        values,
        submissionLock,
        onSuccess: (admin) => {
          setValues(EMPTY_ADMIN_FORM);
          setFieldErrors({});
          setFormError("");
          onSuccess?.(admin);
        },
      });

      if (result.status === "invalid") {
        setFieldErrors(result.errors);
      } else if (result.status === "error") {
        if (
          result.error.status === 401 ||
          result.error.message === "UNAUTHORIZED"
        ) {
          onUnauthorized?.();
        }
        setFormError(getAdminCreateErrorMessage(result.error));
      }
    } finally {
      setSubmitting(false);
    }
  }

  function renderFieldError(field) {
    const message = displayedFieldErrors[field];
    if (!message) return null;

    return (
      <p
        id={`${field}-error`}
        className="mt-1 text-xs text-red-700 dark:text-red-300"
      >
        {message}
      </p>
    );
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby="admin-account-dialog-title"
      aria-describedby="admin-account-dialog-description"
      onCancel={handleCancel}
      onClose={() => {
        if (submissionLock.current) return;
        onClose?.();
      }}
      className="fixed inset-0 m-0 h-dvh max-h-dvh w-screen max-w-none overflow-y-auto border-0 bg-transparent p-0 text-ink backdrop:bg-slate-950/60"
    >
      <div className="flex min-h-full items-start justify-center p-3 sm:items-center sm:p-6">
        <section className="my-auto max-h-[calc(100dvh-1.5rem)] w-full max-w-lg overflow-y-auto rounded-xl border border-line bg-white p-5 shadow-[0_10px_30px_rgba(0,0,0,0.2)] dark:bg-[#111B21] sm:p-6">
          <div className="mb-5 flex items-start justify-between gap-4">
            <div>
              <h2
                id="admin-account-dialog-title"
                className="text-lg font-semibold text-ink"
              >
                {isEditing ? "Edit Admin Profile" : "Create Admin"}
              </h2>
              <p
                id="admin-account-dialog-description"
                className="mt-1 text-sm text-muted"
              >
                {isEditing
                  ? "Update this admin's name and email address."
                  : "Create an active Admin account. The initial password is never included in account details."}
              </p>
            </div>
            <button
              type="button"
              onClick={requestClose}
              disabled={submitting}
              aria-label={`Close ${isEditing ? "Edit Admin Profile" : "Create Admin"} dialog`}
              className="shrink-0 rounded-lg p-2 text-muted transition hover:bg-wa-tint hover:text-wa-teal-dark focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:hover:bg-white/10 dark:hover:text-white"
            >
              <X className="h-5 w-5" aria-hidden="true" />
            </button>
          </div>

          {profileLoading ? (
            <p
              role="status"
              aria-live="polite"
              className="py-8 text-center text-sm text-muted"
            >
              Loading admin details…
            </p>
          ) : (
            <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <div>
              <label
                htmlFor={isEditing ? "admin-edit-name" : "admin-create-name"}
                className="mb-1.5 block text-sm font-medium text-body"
              >
                {isEditing ? "Name" : "Full name"}
              </label>
              <input
                ref={nameInputRef}
                id={isEditing ? "admin-edit-name" : "admin-create-name"}
                name="name"
                type="text"
                autoComplete="name"
                required
                maxLength={255}
                value={displayedValues.name}
                disabled={submitting || profileFailed}
                onChange={(event) => handleChange("name", event.target.value)}
                aria-invalid={Boolean(displayedFieldErrors.name)}
                aria-describedby={displayedFieldErrors.name ? "name-error" : undefined}
                className={`w-full rounded-lg border bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:ring-4 dark:bg-[#182229] ${
                  displayedFieldErrors.name
                    ? "border-red-500 focus:border-red-500 focus:ring-red-500/20"
                    : "border-line focus:border-wa-green focus:ring-wa-green/25"
                }`}
              />
              {renderFieldError("name")}
            </div>

            <div>
              <label
                htmlFor={isEditing ? "admin-edit-email" : "admin-create-email"}
                className="mb-1.5 block text-sm font-medium text-body"
              >
                Email
              </label>
              <input
                id={isEditing ? "admin-edit-email" : "admin-create-email"}
                name="email"
                type="email"
                autoComplete="email"
                required
                maxLength={255}
                value={displayedValues.email}
                disabled={submitting || profileFailed}
                onChange={(event) => handleChange("email", event.target.value)}
                aria-invalid={Boolean(displayedFieldErrors.email)}
                aria-describedby={displayedFieldErrors.email ? "email-error" : undefined}
                className={`w-full rounded-lg border bg-white px-3 py-2.5 text-sm text-ink outline-none transition focus:ring-4 dark:bg-[#182229] ${
                  displayedFieldErrors.email
                    ? "border-red-500 focus:border-red-500 focus:ring-red-500/20"
                    : "border-line focus:border-wa-green focus:ring-wa-green/25"
                }`}
              />
              {renderFieldError("email")}
            </div>

            {!isEditing && (
              <div>
              <label
                htmlFor="admin-create-password"
                className="mb-1.5 block text-sm font-medium text-body"
              >
                Initial password
              </label>
              <div className="flex rounded-lg border border-line bg-white focus-within:border-wa-green focus-within:ring-4 focus-within:ring-wa-green/25 dark:bg-[#182229]">
                <input
                  id="admin-create-password"
                  name="initial_password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  required
                  minLength={12}
                  value={values.initialPassword}
                  onChange={(event) =>
                    handleChange("initialPassword", event.target.value)
                  }
                  aria-invalid={Boolean(fieldErrors.initialPassword)}
                  aria-describedby={
                    fieldErrors.initialPassword
                      ? "initialPassword-error"
                      : "admin-password-hint"
                  }
                  className="min-w-0 flex-1 rounded-lg bg-transparent px-3 py-2.5 text-sm text-ink outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((visible) => !visible)}
                  disabled={submitting}
                  aria-label={
                    showPassword ? "Hide initial password" : "Show initial password"
                  }
                  aria-pressed={showPassword}
                  className="shrink-0 rounded-r-lg px-3 text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
              {renderFieldError("initialPassword")}
              {!fieldErrors.initialPassword && (
                <p id="admin-password-hint" className="mt-1 text-xs text-muted">
                  Use at least 12 characters.
                </p>
              )}
              </div>
            )}

            {displayedFormError && (
              <p
                role="alert"
                className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-200"
              >
                {displayedFormError}
              </p>
            )}

            {profileFailed && (
              <button
                type="button"
                onClick={() => setProfileLoadAttempt((attempt) => attempt + 1)}
                className="rounded-lg px-1 py-1 text-sm font-semibold text-wa-teal underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal dark:text-wa-green"
              >
                Retry loading admin details
              </button>
            )}

            <div className="flex flex-col-reverse gap-2 border-t border-line pt-4 sm:flex-row sm:justify-end">
              <button
                type="button"
                onClick={requestClose}
                disabled={submitting}
                className="rounded-lg border border-line bg-white px-4 py-2.5 text-sm font-medium text-body transition hover:bg-gray-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50 dark:bg-[#182229] dark:hover:bg-white/10"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={
                  submitting ||
                  (isEditing &&
                    (profileState.status !== "ready" ||
                      !buildAdminProfilePayload(
                        profileState.values,
                        profileState.original || EMPTY_PROFILE_VALUES
                      )))
                }
                aria-busy={submitting}
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting && (
                  <span
                    aria-hidden="true"
                    className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
                  />
                )}
                {submitting
                  ? isEditing
                    ? "Saving…"
                    : "Creating…"
                  : isEditing
                    ? "Save changes"
                    : "Create Admin"}
              </button>
            </div>
            </form>
          )}
        </section>
      </div>
    </dialog>
  );
}
