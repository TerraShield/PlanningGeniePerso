const params = new URLSearchParams(window.location.search);

export function getEffectiveLogin() {
  const fromUrl = params.get("as_login");
  if (fromUrl) return fromUrl;
  try {
    const raw = sessionStorage.getItem("planning_genie_session");
    if (!raw) return null;
    const sess = JSON.parse(raw);
    if (sess?.auth_mode === "override_dev") {
      return sess.user?.login_windows || sess.as_login || null;
    }
    return sess?.user?.login_windows || null;
  } catch {
    return null;
  }
}

export const asLogin = getEffectiveLogin();

export function apiUrl(path, loginOverride = asLogin) {
  if (!loginOverride) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}as_login=${encodeURIComponent(loginOverride)}`;
}

export function csrfCookie() {
  const item = document.cookie.split("; ").find((part) => part.startsWith("planning_genie_csrf="));
  return item ? decodeURIComponent(item.slice("planning_genie_csrf=".length)) : "";
}

export function apiFetch(url, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const token = csrfCookie();
    if (token) headers.set("X-CSRF-Token", token);
  }
  return fetch(url, {
    ...options,
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
}

export function toLocalIsoDate(dt) {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function getMondayIso(isoStr) {
  const [y, m, d] = isoStr.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const diffToMonday = (dt.getDay() + 6) % 7;
  dt.setDate(dt.getDate() - diffToMonday);
  return toLocalIsoDate(dt);
}

export function shiftDaysIso(isoStr, deltaDays) {
  const [y, m, d] = isoStr.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  dt.setDate(dt.getDate() + deltaDays);
  return toLocalIsoDate(dt);
}

export function formatDayShort(isoStr) {
  const [y, m, d] = isoStr.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const days = ["Dim", "Lun", "Mar", "Mer", "Jeu", "Ven", "Sam"];
  return `${days[dt.getDay()]} ${String(d).padStart(2, "0")}/${String(m).padStart(2, "0")}`;
}

export function formatDateFr(isoDate) {
  if (!isoDate) return "";
  const parts = String(isoDate).slice(0, 10).split("-");
  if (parts.length !== 3) return String(isoDate);
  return `${parts[2]}/${parts[1]}/${parts[0]}`;
}

export function escapeHtml(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export const DEFAULT_TILES = [
  { id: "kpi_cards", label: "Indicateurs clés (KPI : Présents, Demandes, Suppléance)", zone: "center", visible: true },
  { id: "team_planning", label: "Planning d'équipe interactif", zone: "center", visible: true },
  { id: "pending_requests", label: "Demandes en attente et Actions", zone: "center", visible: true },
  { id: "rationnaire", label: "Restauration Collective : Effectifs Rationnaires (S+1)", zone: "center", visible: true },
  { id: "delegation_tool", label: "Outil Suppléance et Délégation", zone: "right", visible: true },
  { id: "bulk_planning_tool", label: "Outil Modification de Planning rapide", zone: "right", visible: true },
];

export function getTilesStorageKey(currentLogin = null) {
  const userKey = asLogin || currentLogin || "default";
  return `planning_genie_manager_tiles_${userKey}`;
}

export function loadTilesConfig(currentLogin = null) {
  try {
    const raw = localStorage.getItem(getTilesStorageKey(currentLogin));
    if (!raw) return DEFAULT_TILES.map((t) => ({ ...t }));
    const saved = JSON.parse(raw);
    if (!Array.isArray(saved)) return DEFAULT_TILES.map((t) => ({ ...t }));

    const byId = new Map(saved.map((item) => [item.id, item]));
    const merged = [];
    for (const item of saved) {
      const def = DEFAULT_TILES.find((d) => d.id === item.id);
      if (def) {
        merged.push({
          id: def.id,
          label: def.label,
          zone: item.zone === "right" ? "right" : "center",
          visible: item.visible !== false,
        });
      }
    }
    for (const def of DEFAULT_TILES) {
      if (!byId.has(def.id)) {
        merged.push({ ...def });
      }
    }
    return merged;
  } catch {
    return DEFAULT_TILES.map((t) => ({ ...t }));
  }
}

export function saveTilesConfig(tiles, currentLogin = null) {
  localStorage.setItem(getTilesStorageKey(currentLogin), JSON.stringify(tiles));
}