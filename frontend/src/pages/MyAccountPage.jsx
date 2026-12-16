import { useEffect, useRef, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { changeCurrentAdminPassword } from "../services/adminApi";
import {
  buildAdminProfilePayload,
  validateAdminProfileForm,
} from "../utils/adminProfileForm";
import { getAdminRoleLabel } from "../utils/adminRoleLabel";

const EMPTY_PASSWORD_VALUES = {
  currentPassword: "",
  newPassword: "",
  confirmPassword: "",
};

export const MAX_ADMIN_PASSWORD_LENGTH = 1024;

export const PASSWORD_CHANGE_SUCCESS_NOTICE =
  "Password changed successfully. Please sign in with your new password.";
export const PASSWORD_CHANGE_SESSION_EXPIRED_NOTICE =
  "Your session has expired. Please sign in again.";

export default function MyAccountPage() {
  const { admin, token, updateAdminProfile, logout } = useAuth();
  return (
    <MyAccountPageView
      admin={admin}
      token={token}
      onUpdateProfile={updateAdminProfile}
      onLogout={logout}
    />
  );
}

export function MyAccountPageView({
  admin,
  token,
  onUpdateProfile,
  onLogout,
}) {
  const [editing, setEditing] = useState(false);
  const [values, setValues] = useState(() => getProfileValues(admin));
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const submissionLock = useRef(false);
  const mountedRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    if (!editing) setValues(getProfileValues(admin));
  }, [admin, editing]);

  function beginEdit() {
    setValues(getProfileValues(admin));
    setFieldErrors({});
    setFormError("");
    setSuccessMessage("");
    setEditing(true);
  }

  function cancelEdit() {
    setValues(getProfileValues(admin));
    setFieldErrors({});
    setFormError("");
    setEditing(false);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submissionLock.current || !admin) return;

    setFieldErrors({});
    setFormError("");
    setSuccessMessage("");
    const isCurrent = () => mountedRef.current;
    const result = await submitCurrentAdminProfile({
      values,
      original: admin,
      submissionLock,
      updateProfile: onUpdateProfile,
      isCurrent,
      onSubmitting: (isSubmitting) => {
        if (isCurrent()) setSubmitting(isSubmitting);
      },
      onSuccess: () => {
        if (!isCurrent()) return;
        setEditing(false);
        setSuccessMessage("Your profile has been updated.");
      },
    });

    if (!isCurrent()) return;
    if (result.status === "invalid") {
      setFieldErrors(result.errors);
    } else if (result.status === "unchanged") {
      setEditing(false);
      setSuccessMessage("Your profile is up to date.");
    } else if (result.status === "error") {
      setFieldErrors(result.fieldErrors);
      setFormError(getMyAccountProfileErrorMessage(result.error));
    } else if (result.status === "duplicate") {
      return;
    }
  }

  function handleChange(field, value) {
    setValues((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
    setFormError("");
    setSuccessMessage("");
  }

  if (!admin) {
    return (
      <section className="rounded-2xl border border-line bg-white p-6 text-sm text-muted shadow-sm dark:bg-[#111B21]">
        Your account profile is not available.
      </section>
    );
  }

  return (
    <div className="mx-auto w-full max-w-3xl space-y-6">
      <section
        aria-labelledby="my-account-title"
        className="rounded-2xl border border-line bg-white shadow-sm dark:bg-[#111B21]"
      >
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-line p-5 sm:p-7">
          <div>
            <h2 id="my-account-title" className="text-xl font-semibold text-ink">
              My Account
            </h2>
            <p className="mt-1 text-sm text-muted">
              View your account details and update your profile.
            </p>
          </div>
          {!editing && (
            <button
              type="button"
              onClick={beginEdit}
              className="rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-wa-green/30"
            >
              Edit Profile
            </button>
          )}
        </div>

        <div className="p-5 sm:p-7">
          {successMessage && (
            <p
              role="status"
              aria-live="polite"
              className="mb-5 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200"
            >
              {successMessage}
            </p>
          )}
          {formError && (
            <p
              role="alert"
              className="mb-5 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200"
            >
              {formError}
            </p>
          )}

          {editing ? (
            <form onSubmit={handleSubmit} noValidate>
              <div className="grid gap-5 sm:grid-cols-2">
                <ProfileField
                  label="Full name"
                  name="name"
                  value={values.name}
                  error={fieldErrors.name}
                  disabled={submitting}
                  onChange={(value) => handleChange("name", value)}
                />
                <ProfileField
                  label="Email"
                  name="email"
                  type="email"
                  value={values.email}
                  error={fieldErrors.email}
                  disabled={submitting}
                  onChange={(value) => handleChange("email", value)}
                />
                <ReadOnlyField
                  label="Role"
                  value={getAdminRoleLabel(admin.role)}
                />
                <ReadOnlyField
                  label="Account status"
                  value={admin.is_active ? "Active" : "Inactive"}
                />
              </div>
              <div className="mt-6 flex flex-wrap justify-end gap-3">
                <button
                  type="button"
                  onClick={cancelEdit}
                  disabled={submitting}
                  className="rounded-lg border border-line px-4 py-2.5 text-sm font-semibold text-body transition hover:bg-wa-tint disabled:cursor-not-allowed disabled:opacity-60"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {submitting ? "Saving..." : "Save changes"}
                </button>
              </div>
            </form>
          ) : (
            <dl className="grid gap-5 sm:grid-cols-2">
              <ReadOnlyField label="Full name" value={admin.name} />
              <ReadOnlyField label="Email" value={admin.email} />
              <ReadOnlyField
                label="Role"
                value={getAdminRoleLabel(admin.role)}
              />
              <ReadOnlyField
                label="Account status"
                value={admin.is_active ? "Active" : "Inactive"}
              />
            </dl>
          )}
        </div>
      </section>
      <PasswordChangeSection token={token} onLogout={onLogout} />
    </div>
  );
}

function PasswordChangeSection({ token, onLogout }) {
  const [values, setValues] = useState(EMPTY_PASSWORD_VALUES);
  const [fieldErrors, setFieldErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [visibleFields, setVisibleFields] = useState({});
  const submissionLock = useRef(false);
  const mountedRef = useRef(false);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  function handleChange(field, value) {
    setValues((current) => ({ ...current, [field]: value }));
    setFieldErrors((current) => ({ ...current, [field]: undefined }));
    setFormError("");
  }

  function toggleVisibility(field) {
    setVisibleFields((current) => ({
      ...current,
      [field]: !current[field],
    }));
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submissionLock.current) return;
    setFieldErrors({});
    setFormError("");
    const isCurrent = () => mountedRef.current;

    const result = await submitAdminPasswordChange({
      values,
      submissionLock,
      changePassword: (payload) => changeCurrentAdminPassword(token, payload),
      isCurrent,
      onSubmitting: (isSubmitting) => {
        if (isCurrent()) setSubmitting(isSubmitting);
      },
      onSuccess: () => {
        if (!isCurrent()) return;
        completeAdminPasswordChange({
          clearFields: () => {
            setValues(EMPTY_PASSWORD_VALUES);
            setFieldErrors({});
            setVisibleFields({});
          },
          logout: onLogout,
        });
      },
    });

    if (!mountedRef.current) return;
    if (result.status === "invalid") {
      setFieldErrors(result.errors);
    } else if (result.status === "error") {
      handleAdminPasswordChangeError(result.error, {
        logout: onLogout,
        onError: setFormError,
      });
    }
  }

  return (
    <section
      aria-labelledby="password-change-title"
      className="rounded-2xl border border-line bg-white shadow-sm dark:bg-[#111B21]"
    >
      <div className="border-b border-line p-5 sm:p-7">
        <h2
          id="password-change-title"
          className="text-xl font-semibold text-ink"
        >
          Change Password
        </h2>
        <p className="mt-1 text-sm text-muted">
          Changing your password will sign you out of this account.
        </p>
      </div>
      <form
        onSubmit={handleSubmit}
        noValidate
        aria-busy={submitting}
        className="space-y-5 p-5 sm:p-7"
      >
        <PasswordField
          label="Current password"
          name="currentPassword"
          value={values.currentPassword}
          error={fieldErrors.currentPassword}
          visible={Boolean(visibleFields.currentPassword)}
          disabled={submitting}
          onChange={handleChange}
          onToggleVisibility={toggleVisibility}
        />
        <PasswordField
          label="New password"
          name="newPassword"
          value={values.newPassword}
          error={fieldErrors.newPassword}
          visible={Boolean(visibleFields.newPassword)}
          disabled={submitting}
          onChange={handleChange}
          onToggleVisibility={toggleVisibility}
          minLength={12}
          hint="Use at least 12 characters. Your new password must differ from your current password."
        />
        <PasswordField
          label="Confirm new password"
          name="confirmPassword"
          value={values.confirmPassword}
          error={fieldErrors.confirmPassword}
          visible={Boolean(visibleFields.confirmPassword)}
          disabled={submitting}
          onChange={handleChange}
          onToggleVisibility={toggleVisibility}
        />
        {formError && (
          <p
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-200"
          >
            {formError}
          </p>
        )}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-wa-teal px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-wa-teal-dark disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? "Changing password..." : "Change password"}
          </button>
        </div>
      </form>
    </section>
  );
}

function PasswordField({
  label,
  name,
  value,
  error,
  visible,
  disabled,
  onChange,
  onToggleVisibility,
  minLength,
  hint,
}) {
  const errorId = `${name}-error`;
  const hintId = `${name}-hint`;
  return (
    <div>
      <label
        htmlFor={`my-account-${name}`}
        className="mb-1.5 block text-sm font-medium text-body"
      >
        {label}
      </label>
      <div className="flex rounded-lg border border-line bg-white focus-within:border-wa-teal focus-within:ring-2 focus-within:ring-wa-green/20 dark:bg-[#202C33]">
        <input
          id={`my-account-${name}`}
          name={name}
          type={visible ? "text" : "password"}
          value={value}
          onChange={(event) => onChange(name, event.target.value)}
          autoComplete={
            name === "currentPassword" ? "current-password" : "new-password"
          }
          required
          minLength={minLength}
          maxLength={MAX_ADMIN_PASSWORD_LENGTH}
          aria-invalid={Boolean(error)}
          aria-describedby={
            error ? errorId : hint ? hintId : undefined
          }
          disabled={disabled}
          className="min-w-0 flex-1 rounded-l-lg bg-transparent px-3 py-2.5 text-sm text-body outline-none disabled:cursor-not-allowed"
        />
        <button
          type="button"
          onClick={() => onToggleVisibility(name)}
          disabled={disabled}
          aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
          aria-pressed={visible}
          className="shrink-0 rounded-r-lg px-3 text-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-wa-teal disabled:cursor-not-allowed disabled:opacity-50"
        >
          {visible ? (
            <EyeOff className="h-4 w-4" aria-hidden="true" />
          ) : (
            <Eye className="h-4 w-4" aria-hidden="true" />
          )}
        </button>
      </div>
      {error ? (
        <p id={errorId} className="mt-1 text-sm text-red-600 dark:text-red-300">
          {error}
        </p>
      ) : (
        hint && (
          <p id={hintId} className="mt-1 text-xs text-muted">
            {hint}
          </p>
        )
      )}
    </div>
  );
}

function ProfileField({
  label,
  name,
  type = "text",
  value,
  error,
  disabled,
  onChange,
}) {
  const errorId = `${name}-error`;
  return (
    <div>
      <label
        htmlFor={`my-account-${name}`}
        className="mb-1.5 block text-sm font-medium text-body"
      >
        {label}
      </label>
      <input
        id={`my-account-${name}`}
        name={name}
        type={type}
        value={value}
        maxLength={255}
        autoComplete={name === "email" ? "email" : "name"}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : undefined}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-lg border border-line bg-white px-3 py-2.5 text-sm text-body outline-none transition focus:border-wa-teal focus:ring-2 focus:ring-wa-green/20 disabled:cursor-not-allowed disabled:bg-wa-tint/50 dark:bg-[#202C33]"
      />
      {error && (
        <p id={errorId} className="mt-1 text-sm text-red-600 dark:text-red-300">
          {error}
        </p>
      )}
    </div>
  );
}

function ReadOnlyField({ label, value }) {
  return (
    <div>
      <dt className="text-sm font-medium text-muted">{label}</dt>
      <dd className="mt-1 break-words text-sm text-body">{value || "—"}</dd>
    </div>
  );
}

function getProfileValues(admin) {
  return { name: admin?.name || "", email: admin?.email || "" };
}

export function getBackendFieldErrors(error) {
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

export function getMyAccountProfileErrorMessage(error) {
  if (error?.status === 409) {
    return typeof error.detail === "string" && error.detail
      ? error.detail
      : error.message || "An account with this email already exists.";
  }
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    return "Your session has expired. Sign in again to update your profile.";
  }
  if (error?.status === 403) {
    return "You are not permitted to update this profile.";
  }
  if (error?.status === 404) {
    return "Your admin account could not be found.";
  }
  if (error?.status === 422) {
    return (
      (typeof error.detail === "string" && error.detail) ||
      "Please check the name and email and try again."
    );
  }
  return error?.message || "Unable to update your profile. Please try again.";
}

export async function submitCurrentAdminProfile({
  values,
  original,
  submissionLock,
  updateProfile,
  isCurrent = () => true,
  onSubmitting,
  onSuccess,
}) {
  if (!isCurrent()) return { status: "stale" };
  if (submissionLock.current) return { status: "duplicate" };

  const errors = validateAdminProfileForm(values);
  if (Object.keys(errors).length) return { status: "invalid", errors };

  const payload = buildAdminProfilePayload(values, original);
  if (!payload) return { status: "unchanged" };

  submissionLock.current = true;
  try {
    if (isCurrent()) onSubmitting?.(true);
    let admin;
    try {
      admin = await updateProfile(payload);
    } catch (error) {
      if (!isCurrent()) return { status: "stale" };
      return {
        status: "error",
        error,
        fieldErrors: getBackendFieldErrors(error),
      };
    }

    if (!isCurrent()) return { status: "stale" };
    onSuccess?.(admin);
    return { status: "success", admin };
  } finally {
    submissionLock.current = false;
    if (isCurrent()) onSubmitting?.(false);
  }
}

export function validateAdminPasswordChange(values) {
  const errors = {};
  const currentPassword =
    typeof values.currentPassword === "string" ? values.currentPassword : "";
  const newPassword =
    typeof values.newPassword === "string" ? values.newPassword : "";
  const confirmPassword =
    typeof values.confirmPassword === "string" ? values.confirmPassword : "";

  if (!currentPassword) {
    errors.currentPassword = "Current password is required.";
  } else if (Array.from(currentPassword).length > MAX_ADMIN_PASSWORD_LENGTH) {
    errors.currentPassword =
      `Current password must be ${MAX_ADMIN_PASSWORD_LENGTH} characters or fewer.`;
  }
  if (!newPassword) {
    errors.newPassword = "New password is required.";
  } else if (!newPassword.trim()) {
    errors.newPassword = "New password cannot be blank.";
  } else if (Array.from(newPassword).length > MAX_ADMIN_PASSWORD_LENGTH) {
    errors.newPassword =
      `New password must be ${MAX_ADMIN_PASSWORD_LENGTH} characters or fewer.`;
  } else if (Array.from(newPassword).length < 12) {
    errors.newPassword = "New password must be at least 12 characters.";
  } else if (newPassword === currentPassword) {
    errors.newPassword =
      "New password must differ from your current password.";
  }
  if (!confirmPassword) {
    errors.confirmPassword = "Please confirm your new password.";
  } else if (newPassword !== confirmPassword) {
    errors.confirmPassword = "Passwords do not match.";
  }
  return errors;
}

export function buildAdminPasswordChangePayload(values) {
  return {
    current_password: values.currentPassword,
    new_password: values.newPassword,
  };
}

export function getAdminPasswordChangeErrorMessage(error) {
  if (error?.status === 400) {
    return "The current password is incorrect. Check it and try again.";
  }
  if (error?.status === 422) {
    return "The password change was rejected. Check the password requirements and try again.";
  }
  return "Unable to change your password right now. Please try again.";
}

export function completeAdminPasswordChange({ clearFields, logout }) {
  clearFields();
  logout?.(PASSWORD_CHANGE_SUCCESS_NOTICE);
}

export function handleAdminPasswordChangeError(
  error,
  { logout, onError }
) {
  if (error?.status === 401 || error?.message === "UNAUTHORIZED") {
    logout?.(PASSWORD_CHANGE_SESSION_EXPIRED_NOTICE);
    return "unauthorized";
  }
  onError?.(getAdminPasswordChangeErrorMessage(error));
  return "error";
}

export async function submitAdminPasswordChange({
  values,
  submissionLock,
  changePassword,
  isCurrent = () => true,
  onSuccess,
  onSubmitting,
}) {
  if (!isCurrent()) return { status: "stale" };
  if (submissionLock.current) return { status: "duplicate" };

  const errors = validateAdminPasswordChange(values);
  if (Object.keys(errors).length) return { status: "invalid", errors };

  submissionLock.current = true;
  try {
    if (isCurrent()) onSubmitting?.(true);
    try {
      await changePassword(buildAdminPasswordChangePayload(values));
    } catch (error) {
      if (!isCurrent()) return { status: "stale" };
      return { status: "error", error };
    }
    if (!isCurrent()) return { status: "stale" };
    onSuccess?.();
    return { status: "success" };
  } finally {
    submissionLock.current = false;
    if (isCurrent()) onSubmitting?.(false);
  }
}
