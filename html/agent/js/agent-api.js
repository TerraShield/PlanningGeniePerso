export class AgentApiClient {
  getCsrfToken() {
    const cookie = document.cookie
      .split("; ")
      .find((entry) => entry.startsWith("planning_genie_csrf="));

    if (!cookie) return null;

    try {
      return decodeURIComponent(cookie.slice("planning_genie_csrf=".length));
    } catch {
      return null;
    }
  }

  async request(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const headers = new Headers(options.headers || {});

    if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
      const csrfToken = this.getCsrfToken();
      if (csrfToken) {
        headers.set("X-CSRF-Token", csrfToken);
      }
    }

    return fetch(path, {
      ...options,
      method,
      headers,
      credentials: "same-origin"
    });
  }

  async fetchDashboard(yearMonth) {
    const res = await this.request(
      `/api/agent/dashboard?month=${encodeURIComponent(yearMonth)}`
    );
    if (!res.ok) {
      throw new Error(`HTTP_${res.status}`);
    }
    return res.json();
  }

  async createPosition(payload) {
    const res = await this.request("/api/positions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    return { ok: res.ok, data };
  }

  async updateColor(payload) {
    return this.request("/api/agent/settings/colors", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  }

  async resetColor(idTypePosition) {
    return this.request(
      `/api/agent/settings/colors/${encodeURIComponent(idTypePosition)}`,
      { method: "DELETE" }
    );
  }

  async logout() {
    return this.request("/api/auth/logout", { method: "POST" });
  }
}
