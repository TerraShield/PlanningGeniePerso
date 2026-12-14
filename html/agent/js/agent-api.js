export class AgentApiClient {
  constructor(overrideLogin = null) {
    this.overrideLogin = overrideLogin;
  }

  buildUrl(path) {
    if (!this.overrideLogin) return path;
    const sep = path.includes("?") ? "&" : "?";
    return `${path}${sep}as_login=${encodeURIComponent(this.overrideLogin)}`;
  }

  async fetchDashboard(yearMonth) {
    const res = await fetch(this.buildUrl(`/api/agent/dashboard?month=${encodeURIComponent(yearMonth)}`));
    if (!res.ok) {
      throw new Error(`HTTP_${res.status}`);
    }
    return res.json();
  }

  async createPosition(payload) {
    const res = await fetch(this.buildUrl("/api/positions"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    return { ok: res.ok, data };
  }

  async fetchMealExclusions(yearMonth) {
    const res = await fetch(
      this.buildUrl(`/api/agent/repas?month=${encodeURIComponent(yearMonth)}`)
    );
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async setMealExclusion(payload) {
    const res = await fetch(this.buildUrl("/api/agent/repas/non-mangeant"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }
}