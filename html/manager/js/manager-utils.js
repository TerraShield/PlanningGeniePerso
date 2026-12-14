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
  { id: "kpi_cards", label: "Indicateurs clés", zone: "center", visible: true },
  { id: "team_planning", label: "Planning d'équipe interactif", zone: "center", visible: true },
  { id: "pending_requests", label: "Demandes en attente", zone: "center", visible: true },
  { id: "rationnaire", label: "Prévisionnel restauration (à raccorder)", zone: "center", visible: false },
  { id: "delegation_tool", label: "Gestion des suppléances", zone: "right", visible: true },
  { id: "bulk_planning_tool", label: "Modification rapide du planning", zone: "right", visible: true },
];

function getTilesStorageKey(login = "default") {
  return `planning_genie_manager_tiles_${login}`;
}

export function loadTilesConfig(login = "default") {
  try {
    const saved = JSON.parse(localStorage.getItem(getTilesStorageKey(login)) || "null");
    if (!Array.isArray(saved)) return DEFAULT_TILES.map((item) => ({ ...item }));
    const byId = new Map(saved.map((item) => [item.id, item]));
    return DEFAULT_TILES.map((item) => {
      const current = byId.get(item.id);
      return current ? {
        ...item,
        zone: current.zone === "right" ? "right" : "center",
        visible: current.visible !== false,
      } : { ...item };
    });
  } catch {
    return DEFAULT_TILES.map((item) => ({ ...item }));
  }
}

export function saveTilesConfig(tiles, login = "default") {
  localStorage.setItem(getTilesStorageKey(login), JSON.stringify(tiles));
}
