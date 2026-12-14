import { AgentApiClient } from "./agent-api.js?v=7";
import { MonthCalendarView } from "./agent-calendar.js?v=7";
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

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function getLocalTodayIso() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
    now.getDate()
  ).padStart(2, "0")}`;
}

const effectiveLogin = getEffectiveLogin();

const apiClient = new AgentApiClient(effectiveLogin);
const calendarView = new MonthCalendarView();
const tableView = new PositionsTableView();
const tileManager = new TileManager(effectiveLogin);

let latestDashboardData = null;
let currentYearMonth = getLocalTodayIso().slice(0, 7);

function showRepasFeedback(type, msg) {
  const el = document.getElementById("repas-feedback");
  if (!el) return;
  el.classList.remove(
    "hidden",
    "bg-red-50", "border-red-300", "text-red-800",
    "bg-emerald-50", "border-emerald-300", "text-emerald-800"
  );
  if (type === "error") {
    el.classList.add("bg-red-50", "border-red-300", "text-red-800");
  } else {
    el.classList.add("bg-emerald-50", "border-emerald-300", "text-emerald-800");
  }
  el.textContent = msg;
}

async function loadRepasExclusions() {
  const dateInput = document.getElementById("agent-repas-date");
  const listEl = document.getElementById("agent-repas-list");
  if (!listEl) return;

  const refDate = dateInput?.value || `${currentYearMonth}-01`;
  const monthParam = refDate.slice(0, 7);

  try {
    const { ok, status, data } = await apiClient.fetchMealExclusions(monthParam);
    if (!ok) {
      listEl.innerHTML = `<span class="text-red-700">Impossible de charger les déclarations (${status}).</span>`;
      return;
    }

    const exclusions = Array.isArray(data?.exclusions) ? data.exclusions : [];
    if (!exclusions.length) {
      listEl.innerHTML = `<span class="text-marianne-muted">Aucun jour déclaré « non mangeant » sur ${escapeHtml(monthParam)}.</span>`;
      return;
    }

    listEl.innerHTML = exclusions
      .map(
        (item) => `
        <span class="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-amber-50 text-amber-900 border border-amber-200">
          <strong class="font-semibold">${escapeHtml(item.date_jour)}</strong>
          ${item.motif ? `<span class="text-amber-700">(${escapeHtml(item.motif)})</span>` : ""}
          <button
            type="button"
            data-delete-repas-date="${escapeHtml(item.date_jour)}"
            title="Retirer pour ce jour"
            class="text-amber-800 hover:text-red-700 font-bold cursor-pointer"
          >
            ×
          </button>
        </span>
      `
      )
      .join("");

    listEl.querySelectorAll("[data-delete-repas-date]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const targetDate = btn.getAttribute("data-delete-repas-date");
        if (targetDate) {
          await submitMealExclusion(targetDate, false, null);
        }
      });
    });
  } catch (err) {
    listEl.innerHTML = `<span class="text-red-700">Erreur réseau : ${escapeHtml(err.message)}</span>`;
  }
}

async function submitMealExclusion(dateJour, nonMangeant, motif) {
  if (!dateJour) {
    showRepasFeedback("error", "Veuillez sélectionner un jour.");
    return;
  }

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
          : `Erreur (${status}) lors de l'enregistrement.`;
      showRepasFeedback("error", detail);
      return;
    }

    showRepasFeedback(
      "success",
      nonMangeant
        ? `Enregistré : vous êtes marqué « non mangeant » le ${dateJour}.`
        : `Indication retirée pour le ${dateJour}.`
    );

    if (!nonMangeant) {
      const motifEl = document.getElementById("agent-repas-motif");
      if (motifEl) motifEl.value = "";
    }

    await loadRepasExclusions();
  } catch (err) {
    showRepasFeedback("error", `Erreur réseau : ${err.message}`);
  }
}

function bindRepasControls() {
  const dateEl = document.getElementById("agent-repas-date");
  const motifEl = document.getElementById("agent-repas-motif");
  const formEl = document.getElementById("agent-repas-form");
  const clearBtn = document.getElementById("btn-agent-retirer-non-mangeant");

  if (dateEl && !dateEl.value) {
    dateEl.value = getLocalTodayIso();
  }

  dateEl?.addEventListener("change", () => {
    loadRepasExclusions();
  });

  formEl?.addEventListener("submit", async (e) => {
    e.preventDefault();
    await submitMealExclusion(dateEl?.value, true, motifEl?.value);
  });

  clearBtn?.addEventListener("click", async () => {
    await submitMealExclusion(dateEl?.value, false, null);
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

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function updateManagerSwitchButton(data) {
  const switchManagerBtn = document.getElementById("btn-switch-manager");
  if (!switchManagerBtn) return;

  const user = data?.user || {};
  const sup = data?.suppleance_en_cours || null;
  const roleCode = String(user?.role?.code_role || user?.code_role || "").toUpperCase();

  const canAccessManager =
    roleCode === "ADMIN" ||
    roleCode === "MANAGER" ||
    Boolean(user?.role?.permissions?.peut_valider) ||
    Boolean(user?.role?.permissions?.acces_admin) ||
    Boolean(user?.peut_valider) ||
    Boolean(user?.acces_admin) ||
    Boolean(sup);

  if (!canAccessManager) {
    switchManagerBtn.classList.add("hidden");
    return;
  }

  const loginParam = effectiveLogin || user?.login_windows || "";
  switchManagerBtn.href = loginParam
    ? `/manager?as_login=${encodeURIComponent(loginParam)}`
    : "/manager";

  if (sup && roleCode === "AGENT") {
    const titulaire = sup.titulaire_nom_complet || `Responsable #${sup.id_titulaire}`;
    switchManagerBtn.textContent = `Espace Manager (Suppléant de ${titulaire})`;
  } else {
    switchManagerBtn.textContent = "Espace Manager";
  }

  switchManagerBtn.classList.remove("hidden");
}

function bindColorSettings(data) {
  calendarView.renderColorSettings(
    "settings-colors-list",
    data.types_positions,
    (idType, codeType, newColor) => {
      for (const tp of data.types_positions || []) {
        if (tp.id_type_position === idType || tp.code_type === codeType) {
          tp.couleur_hex = newColor;
        }
      }
      for (const p of data.planning || []) {
        if (p.id_type_position === idType || p.code_type === codeType) {
          p.couleur_hex = newColor;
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
  } catch (err) {
    console.error("Erreur chargement dashboard agent:", err);
    const container = document.getElementById("agent-tabs-container");
    if (container) {
      container.innerHTML = `<div class="p-4 rounded border border-rose-200 bg-rose-50 text-rose-800 text-sm">Impossible de charger les données de l'agent. Vérifiez la session ou la connexion.</div>`;
    }
    return;
  }

  latestDashboardData = data;
  const u = data.user || {};
  tileManager.setLoginKey(u.login_windows);
  updateManagerSwitchButton(data);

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

  document.getElementById("btn-reset-tiles")?.addEventListener("click", () => {
    tileManager.resetAll();
    tileManager.renderSettings("tiles-settings-list");
  });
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