export class AgentApiClient {
  constructor(overrideLogin = null) {
    this.overrideLogin = overrideLogin;
  }

  buildUrl(path) {
    if (!this.overrideLogin) return path;
    const sep = path.includes("?") ? "&" : "?";
    return `${path}${sep}as_login=${encodeURIComponent(this.overrideLogin)}`;
  }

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

    return fetch(this.buildUrl(path), {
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
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async createPlanningPosition(payload) {
    const res = await this.request("/api/agent/planning/position", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async updatePlanningPosition(idPosition, payload) {
    const res = await this.request(
      `/api/agent/planning/position/${encodeURIComponent(idPosition)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }
    );
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async deletePlanningPosition(idPosition) {
    const res = await this.request(
      `/api/agent/planning/position/${encodeURIComponent(idPosition)}`,
      { method: "DELETE" }
    );
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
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

  async fetchMealExclusions(yearMonth) {
    const res = await this.request(
      `/api/agent/repas?month=${encodeURIComponent(yearMonth)}`
    );
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async setMealExclusion(payload) {
    const res = await this.request("/api/agent/repas/non-mangeant", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async fetchManagerDashboard() {
    return this.request("/api/manager/dashboard", { cache: "no-store" });
  }

  async logout() {
    return this.request("/api/auth/logout", { method: "POST" });
  }
}