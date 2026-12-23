import { buildApiUrl } from "../apiBase.js";

export async function requestAdminProfile(
  token,
  { isCurrent = () => true, onProfile = () => {}, onUnauthorized = () => {} } = {}
) {
  const response = await fetch(buildApiUrl("/api/admin/auth/me"), {
    headers: { Authorization: `Bearer ${token}` },
  });

  if (!response.ok) {
    const errorBody = await response.json().catch(() => ({}));
    const detail = errorBody?.detail ?? null;
    const error = new Error(
      typeof detail === "string" && detail
        ? detail
        : `Profile request failed (${response.status})`
    );
    error.status = response.status;
    error.detail = detail;

    if (response.status === 401 && isCurrent()) {
      onUnauthorized();
    }
    throw error;
  }

  const profile = await response.json();
  if (!isCurrent()) {
    throw new Error("Admin session changed while refreshing profile");
  }

  onProfile(profile);
  return profile;
}
