import { AgentApiClient } from "./agent-api.js?v=8";
import { MonthCalendarView } from "./agent-calendar.js?v=10";
import { PositionFormController } from "./agent-form.js?v=6";
import { PositionsTableView } from "./agent-positions-table.js?v=6";
import { TabNavigator } from "./agent-tabs.js?v=6";
import { TileManager } from "./agent-tiles.js?v=6";

const PARTIALS = [
  "/html/agent/partials/tab-tableau-de-bord.html",
  "/html/agent/partials/tab-situation.html",
  "/html/agent/partials/tab-infos.html",
  "/html/agent/partials/tab-planning.html",
  "/html/agent/partials/tab-demandes.html",
  "/html/agent/partials/tab-parametres.html"
];

const apiClient = new AgentApiClient();
const calendarView = new MonthCalendarView(apiClient);
const tableView = new PositionsTableView();
const tileManager = new TileManager();

let latestDashboardData = null;

const tabNavigator = new TabNavigator((tabName) => {
  calendarView.removeLogoutNavItems();
  if (tabName === "tableau-de-bord") {
    tileManager.applyLayout();
    if (latestDashboardData) {
      calendarView.renderSituationTable("situation-table-body", latestDashboardData.positions);
    }
  } else if (tabName === "parametres") {
    tileManager.renderSettings("tiles-settings-list");
    if (latestDashboardData) {
      bindColorSettings(latestDashboardData);
    }
  }
});

const formController = new PositionFormController(apiClient, async () => {
  await loadDashboard();
});

let currentYearMonth = new Date().toISOString().slice(0, 7);

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function bindColorSettings(data) {
  calendarView.renderColorSettings(
    "settings-colors-list",
    data.types_positions,
    (idType, codeType, newColor, isPersonalized) => {
      for (const tp of data.types_positions || []) {
        if (tp.id_type_position === idType || tp.code_type === codeType) {
          tp.couleur_hex = newColor;
          tp.couleur_personnalisee = isPersonalized;
        }
      }
      for (const collection of [data.positions, data.planning, data.absence_requests]) {
        for (const item of collection || []) {
          if (item.id_type_position === idType || item.code_type === codeType) {
            item.couleur_hex = newColor;
          }
        }
      }
      calendarView.renderAllLegends(data.types_positions);
      calendarView.renderAllCalendars(data.month || currentYearMonth, data.planning);
    }
  );
}

async function stepMonth(delta) {
  const [y, m] = currentYearMonth.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  currentYearMonth = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
  await loadDashboard();
}

function renderTileDemandesList(positions) {
  const countEl = document.getElementById("tile-demandes-count");
  const listEl = document.getElementById("tile-demandes-list");
  if (!listEl) return;

  const filtered = (positions || []).filter(
    (p) =>
      calendarView.isAbsencePosition(p) &&
      !calendarView.isHiddenType(p) &&
      !calendarView.isExcludedStatus(p?.statut_global)
  );

  if (countEl) countEl.textContent = String(filtered.length);

  if (!filtered.length) {
    listEl.innerHTML = `<p class="text-marianne-muted py-2">Aucune demande d'absence enregistrée.</p>`;
    return;
  }

  listEl.innerHTML = "";
  for (const pos of filtered.slice(0, 5)) {
    const item = document.createElement("div");
    item.className = "flex items-center justify-between gap-2 p-2 rounded bg-marianne-bg border border-slate-100";
    item.innerHTML = `
      <div class="min-w-0">
        <div class="font-medium truncate">${pos.type_libelle || pos.libelle || pos.code_type}</div>
        <div class="font-mono text-[11px] text-marianne-muted">${pos.date_debut} → ${pos.date_fin}</div>
      </div>
      <span class="shrink-0 px-2 py-0.5 rounded text-[11px] font-semibold bg-white border border-marianne-border">
        ${pos.statut_global}
      </span>
    `;
    listEl.appendChild(item);
  }
}

async function loadDashboard() {
  let data;
  try {
    data = await apiClient.fetchDashboard(currentYearMonth);
  } catch {
    window.location.href = "/";
    return;
  }

  latestDashboardData = data;
  const u = data.user;
  tileManager.setLoginKey(u.login_windows);

  const fullName = `${u.prenom || ""} ${u.nom || ""}`.trim() || "—";
  const serviceName = u.service?.nom_service || u.nom_service || "Non affecté";
  const codeSection = u.service?.code_section || u.code_section || "—";
  const roleLabel = u.role?.libelle || u.libelle_role || "";
  const responsableN1Nom =
    `${u.n1_prenom || ""} ${u.n1_nom || ""}`.trim() ||
    u.responsable_n1?.nom_complet ||
    u.responsable_n1_nom ||
    "Aucun";

  setText("agent-identity", `${fullName} (${u.login_windows}) — ${roleLabel}`);

  // Tile Affectation & Identité
  setText("tile-nom-complet", fullName);
  setText("tile-service", serviceName);
  setText("tile-role", roleLabel);
  setText("tile-responsable-n1", responsableN1Nom);
  setText("tile-matricule", u.matricule || "—");
  setText("tile-login", u.login_windows || "—");
  setText("tile-email", u.email || "—");

  // Onglet Informations personnelles
  setText("info-nom", u.nom || "—");
  setText("info-prenom", u.prenom || "—");
  setText("info-matricule", u.matricule || "—");
  setText("info-login", u.login_windows || "—");
  setText("info-email", u.email || "—");
  setText("info-service", serviceName);
  setText("info-code-section", codeSection);
  setText("info-role", roleLabel);
  setText("info-responsable-n1", responsableN1Nom);

  renderTileDemandesList(data.positions);
  calendarView.renderSituationTable("situation-table-body", data.positions);
  calendarView.renderSituationTable("tab-situation-table-body", data.positions);

  formController.setExistingPositions(data.positions);
  formController.populateTypes(data.types_positions);
  calendarView.renderAllLegends(data.types_positions);
  calendarView.renderAllCalendars(data.month, data.planning);
  tableView.render(data.positions);

  tileManager.applyLayout();
  bindColorSettings(data);
  calendarView.removeLogoutNavItems();
}

function bindControls() {
  document.getElementById("prev-month")?.addEventListener("click", () => stepMonth(-1));
  document.getElementById("next-month")?.addEventListener("click", () => stepMonth(1));

  document.querySelectorAll("[data-month-step]").forEach((btn) => {
    btn.addEventListener("click", () => stepMonth(Number(btn.dataset.monthStep)));
  });

  document.getElementById("btn-logout")?.addEventListener("click", handleLogout);

  document.getElementById("btn-reset-tiles")?.addEventListener("click", () => {
    tileManager.resetAll();
    tileManager.renderSettings("tiles-settings-list");
  });
}

async function handleLogout() {
  const button = document.getElementById("btn-logout");
  if (button) {
    button.disabled = true;
    button.textContent = "Déconnexion...";
  }

  try {
    const response = await apiClient.logout();
    if (!response.ok) {
      throw new Error(`HTTP_${response.status}`);
    }
    window.location.assign("/");
  } catch {
    if (button) {
      button.disabled = false;
      button.textContent = "Déconnexion";
    }
    window.alert("La déconnexion a échoué. Vérifiez votre connexion puis réessayez.");
  }
}

async function init() {
  const container = document.getElementById("agent-tabs-container");
  const fragments = await Promise.all(
    PARTIALS.map(async (url) => {
      const r = await fetch(`${url}?v=${Date.now()}`);
      if (!r.ok) throw new Error(`Échec chargement fragment ${url} (${r.status})`);
      return r.text();
    })
  );
  container.innerHTML = fragments.join("\n");

  calendarView.removeLogoutNavItems();
  tabNavigator.bind();
  formController.bind();
  bindControls();

  tileManager.applyLayout();
  tabNavigator.switchTo("tableau-de-bord");
  await loadDashboard();
}

init();