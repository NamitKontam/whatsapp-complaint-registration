import { fetchAdminApiResponse } from "./adminApi.js";

export async function requestAdminProfile(
  token,
  { isCurrent = () => true, onProfile = () => {}, onUnauthorized = () => {} } = {}
) {
  let response;
  try {
    response = await fetchAdminApiResponse("/api/admin/auth/me", token);
  } catch (error) {
    if (error.status === 401 && isCurrent()) {
      onUnauthorized();
    }
    if (error.status === 401 && typeof error.detail === "string") {
      error.message = error.detail;
    }
    if (!error.detail && error.status) {
      error.message = `Profile request failed (${error.status})`;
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
