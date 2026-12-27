const COMPLAINT_DETAIL_PATH =
  /^\/complaints\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;

export function getValidAdminComplaintPath(value) {
  if (typeof value !== "string" || !value) return null;
  if (value.includes("?") || value.includes("#")) return null;
  if (value.startsWith("//")) return null;

  const match = COMPLAINT_DETAIL_PATH.exec(value);
  if (!match) return null;
  return `/complaints/${match[1].toLowerCase()}`;
}

export function getAdminLoginRedirect(pathname, search = "") {
  const currentPath = getValidAdminComplaintPath(pathname);
  if (currentPath) return currentPath;

  const next = new URLSearchParams(search).get("next");
  if (!next) return null;
  if (next.includes("%") || next.includes("\\")) return null;

  let decoded = next;
  try {
    decoded = decodeURIComponent(next);
  } catch {
    return null;
  }
  if (decoded.includes("\\") || decoded.includes("%")) return null;
  return getValidAdminComplaintPath(decoded);
}
