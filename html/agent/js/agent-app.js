import { AgentApiClient } from "./agent-api.js?v=12";
import { formatDateFr, MonthCalendarView } from "./agent-calendar.js?v=12";
import { PositionFormController } from "./agent-form.js?v=8";
import { PositionsTableView } from "./agent-positions-table.js?v=8";
import { TabNavigator } from "./agent-tabs.js?v=6";
import { TileManager } from "./agent-tiles.js?v=6";

const PARTIALS = [
  "/html/agent/partials/tab-tableau-de-bord.html",
  "/html/agent/partials/tab-situation.html",
  "/html/agent/partials/tab-infos.html",
  "/html/agent/partials/tab-planning.html",
  "/html/agent/partials/tab-demandes.html",
  "/html/agent/partials/tab-repas.html",
  "/html/agent/partials/tab-parametres.html"
];

function getEffectiveLogin() {
  const fromUrl = new URLSearchParams(window.location.search).get("as_login");
  if (fromUrl) return fromUrl;
  try {
    const stored = JSON.parse(sessionStorage.getItem("planning_genie_session") || "null");
    if (stored?.auth_mode === "override_dev") {
      return stored.user?.login_windows || stored.as_login || null;
    }
    return stored?.user?.login_windows || null;
  } catch {
    return null;
  }
}

function getLocalTodayIso() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
    now.getDate()
  ).padStart(2, "0")}`;
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

const effectiveLogin = getEffectiveLogin();
const apiClient = new AgentApiClient(effectiveLogin);
const calendarView = new MonthCalendarView(apiClient, {
  onPlanningUpdated: async () => {
    await loadDashboard();
  }
});
const tableView = new PositionsTableView();
const tileManager = new TileManager(effectiveLogin);

let latestDashboardData = null;
let currentYearMonth = getLocalTodayIso().slice(0, 7);

function showRepasFeedback(type, message) {
  const element = document.getElementById("repas-feedback");
  if (!element) return;
  element.classList.remove(
    "hidden",
    "bg-red-50", "border-red-300", "text-red-800",
    "bg-emerald-50", "border-emerald-300", "text-emerald-800"
  );
  if (type === "error") {
    element.classList.add("bg-red-50", "border-red-300", "text-red-800");
  } else {
    element.classList.add("bg-emerald-50", "border-emerald-300", "text-emerald-800");
  }
  element.textContent = message;
}

async function loadRepasExclusions() {
  const dateInput = document.getElementById("agent-repas-date");
  const listElement = document.getElementById("agent-repas-list");
  if (!listElement) return;

  const referenceDate = dateInput?.value || `${currentYearMonth}-01`;
  const month = referenceDate.slice(0, 7);

  try {
    const { ok, status, data } = await apiClient.fetchMealExclusions(month);
    if (!ok) {
      listElement.textContent = `Impossible de charger les déclarations (HTTP ${status}).`;
      return;
    }

    const exclusions = Array.isArray(data?.exclusions) ? data.exclusions : [];
    if (!exclusions.length) {
      listElement.textContent = `Aucun jour déclaré « non mangeant » sur ${month}.`;
      return;
    }

    listElement.innerHTML = exclusions
      .map((item) => {
        const rawDate = escapeHtml(item.date_jour);
        const safeDateFr = escapeHtml(formatDateFr(item.date_jour));
        const safeMotif = escapeHtml(item.motif);
        return `
          <span class="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-amber-50 text-amber-900 border border-amber-200">
            <strong class="font-semibold">${safeDateFr}</strong>
            ${safeMotif ? `<span class="text-amber-700">(${safeMotif})</span>` : ""}
            <button
              type="button"
              data-delete-repas-date="${rawDate}"
              title="Retirer pour ce jour"
              class="text-amber-800 hover:text-red-700 font-bold cursor-pointer"
            >×</button>
          </span>
        `;
      })
      .join("");

    listElement.querySelectorAll("[data-delete-repas-date]").forEach((button) => {
      button.addEventListener("click", async () => {
        const targetDate = button.getAttribute("data-delete-repas-date");
        if (targetDate) await submitMealExclusion(targetDate, false, null);
      });
    });
  } catch (err) {
    listElement.textContent = `Erreur réseau lors du chargement des déclarations (${err.message}).`;
  }
}

async function submitMealExclusion(dateJour, nonMangeant, motif) {
  if (!dateJour) {
    showRepasFeedback("error", "Veuillez sélectionner un jour.");
    return;
  }

  const dateFr = formatDateFr(dateJour);

  try {
    const { ok, status, data } = await apiClient.setMealExclusion({
      date_jour: dateJour,
      non_mangeant: Boolean(nonMangeant),
      motif: nonMangeant ? (motif || "").trim() || null : null
    });

    if (!ok) {
      const detail =
        typeof data?.detail === "string"
          ? data.detail
          : `Erreur HTTP ${status} lors de l'enregistrement.`;
      showRepasFeedback("error", detail);
      return;
    }

    showRepasFeedback(
      "success",
      nonMangeant
        ? `Enregistré : vous êtes marqué « non mangeant » le ${dateFr}.`
        : `Indication retirée pour le ${dateFr}.`
    );

    if (!nonMangeant) {
      const motifInput = document.getElementById("agent-repas-motif");
      if (motifInput) motifInput.value = "";
    }
    await loadRepasExclusions();
  } catch (err) {
    showRepasFeedback("error", `Erreur réseau lors de l'enregistrement (${err.message}).`);
  }
}

function bindRepasControls() {
  const dateInput = document.getElementById("agent-repas-date");
  const motifInput = document.getElementById("agent-repas-motif");
  const form = document.getElementById("agent-repas-form");
  const clearButton = document.getElementById("btn-agent-retirer-non-mangeant");

  if (dateInput && !dateInput.value) dateInput.value = getLocalTodayIso();
  dateInput?.addEventListener("change", loadRepasExclusions);

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    await submitMealExclusion(dateInput?.value, true, motifInput?.value);
  });

  clearButton?.addEventListener("click", async () => {
    await submitMealExclusion(dateInput?.value, false, null);
  });
}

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
  } else if (tabName === "repas") {
    loadRepasExclusions();
  }
});

const formController = new PositionFormController(apiClient, async () => {
  await loadDashboard();
});

async function updateManagerSwitchButton(agentData) {
  const button = document.getElementById("btn-switch-manager");
  if (!button) return;

  // Vérification autoritative côté serveur
  try {
    const response = await apiClient.fetchManagerDashboard();
    if (!response.ok) {
      button.classList.add("hidden");
      return;
    }

    const mgrData = await response.json();
    if (!mgrData.permissions?.validation && !mgrData.permissions?.planning) {
      button.classList.add("hidden");
      return;
    }

    const delegation = mgrData.suppleance_en_cours || agentData?.suppleance_en_cours;
    if (delegation) {
      const titulaire = delegation.titulaire_nom_complet
        ? ` de ${delegation.titulaire_nom_complet}`
        : "";
      button.textContent = `Espace Manager (Suppléance${titulaire})`;
    } else {
      button.textContent = "Espace Manager";
    }

    const loginParam = effectiveLogin || agentData?.user?.login_windows || "";
    button.href = loginParam
      ? `/manager?as_login=${encodeURIComponent(loginParam)}`
      : "/manager";
    button.classList.remove("hidden");
  } catch {
    button.classList.add("hidden");
  }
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
        <div class="font-medium truncate">${escapeHtml(pos.type_libelle || pos.libelle || pos.code_type)}</div>
        <div class="font-mono text-[11px] text-marianne-muted">${escapeHtml(formatDateFr(pos.date_debut))} → ${escapeHtml(formatDateFr(pos.date_fin))}</div>
      </div>
      <span class="shrink-0 px-2 py-0.5 rounded text-[11px] font-semibold bg-white border border-marianne-border">
        ${escapeHtml(pos.statut_global)}
      </span>
    `;
    listEl.appendChild(item);
  }
}

async function loadDashboard() {
  let data;
  try {
    data = await apiClient.fetchDashboard(currentYearMonth);
  } catch (err) {
    if (String(err.message) === "HTTP_401" || String(err.message) === "HTTP_403") {
      window.location.href = "/";
      return;
    }
    const container = document.getElementById("agent-tabs-container");
    if (container) {
      container.innerHTML = `<div class="p-4 rounded border border-rose-200 bg-rose-50 text-rose-800 text-sm">Impossible de charger les données de l'agent. Vérifiez la session ou la connexion.</div>`;
    }
    return;
  }

  latestDashboardData = data;
  const u = data.user || {};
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
  await updateManagerSwitchButton(data);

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
  bindRepasControls();
  bindControls();

  tileManager.applyLayout();
  tabNavigator.switchTo("tableau-de-bord");
  await loadDashboard();
}

init();