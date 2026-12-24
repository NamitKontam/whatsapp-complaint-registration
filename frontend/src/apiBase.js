const SUPPORTED_NGROK_HOSTS = [
  "ngrok-free.dev",
  "ngrok-free.app",
  "ngrok.app",
  "ngrok.io",
];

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

export function shouldAddNgrokWarningHeader(
  configuredOrigin = readApiBaseUrl()
) {
  const origin = normalizeApiBaseUrl(configuredOrigin);
  if (!origin) return false;

  try {
    const url = new URL(origin);
    if (url.protocol !== "https:") return false;

    const hostname = url.hostname.toLowerCase();
    return SUPPORTED_NGROK_HOSTS.some(
      (domain) =>
        hostname.length > domain.length && hostname.endsWith(`.${domain}`)
    );
  } catch {
    return false;
  }
}

export function buildApiUrl(path, configuredOrigin = readApiBaseUrl()) {
  if (typeof path !== "string" || !path) return path;
  const origin = normalizeApiBaseUrl(configuredOrigin);
  if (!origin) return path;

  const apiPath = path.startsWith("/") ? path : `/${path}`;
  if (apiPath === origin || apiPath.startsWith(`${origin}/`)) return apiPath;
  return `${origin}${apiPath}`;
}

export function fetchApi(
  path,
  options = {},
  configuredOrigin = readApiBaseUrl()
) {
  const requestOptions = {
    ...options,
    credentials: options.credentials ?? "same-origin",
  };
  if (!shouldAddNgrokWarningHeader(configuredOrigin)) {
    return fetch(buildApiUrl(path, configuredOrigin), requestOptions);
  }

  const headers = new Headers(requestOptions.headers || {});
  headers.set("ngrok-skip-browser-warning", "true");
  return fetch(buildApiUrl(path, configuredOrigin), {
    ...requestOptions,
    headers,
  });
}
