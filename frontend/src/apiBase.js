function readApiBaseUrl() {
  try {
    const viteValue = import.meta.env?.VITE_API_BASE_URL;
    if (viteValue) return viteValue;
  } catch {
    // Direct Node tests do not provide import.meta.env.
  }
  return typeof process !== "undefined"
    ? process.env?.VITE_API_BASE_URL
    : undefined;
}

export function normalizeApiBaseUrl(value) {
  if (typeof value !== "string" || !value.trim()) return "";

  let origin = value.trim().replace(/\/+$/, "");
  if (/\/api$/i.test(origin)) {
    origin = origin.replace(/\/api$/i, "");
  }
  return origin;
}

export function buildApiUrl(path, configuredOrigin = readApiBaseUrl()) {
  if (typeof path !== "string" || !path) return path;
  const origin = normalizeApiBaseUrl(configuredOrigin);
  if (!origin) return path;

  const apiPath = path.startsWith("/") ? path : `/${path}`;
  if (apiPath === origin || apiPath.startsWith(`${origin}/`)) return apiPath;
  return `${origin}${apiPath}`;
}
