/** Shared HTTP helpers for the Admin interface. */
function adminApiUrl(path) { return path; }

function adminFetch(url, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const cookie = document.cookie.split("; ").find((part) => part.startsWith("planning_genie_csrf="));
    if (cookie) headers.set("X-CSRF-Token", decodeURIComponent(cookie.slice("planning_genie_csrf=".length)));
  }
  return fetch(url, { ...options, method, headers, credentials: "same-origin", cache: "no-store" });
}

export { adminApiUrl, adminFetch };
