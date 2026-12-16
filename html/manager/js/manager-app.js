import {
  DEFAULT_TILES,
  getMondayIso,
  loadTilesConfig,
  saveTilesConfig,
  shiftDaysIso,
  toLocalIsoDate,
} from "./manager-utils.js?v=2";
import {
  applyTilesLayout,
  canEditPlanningInCurrentContext,
  renderIdentityBanner,
  renderKpis,
  renderPendingRequests,
  renderPlanningTable,
  renderRationnaire,
  renderSelects,
  renderTeamList,
  renderTilesSettings,
  switchNav,
} from "./manager-views.js?v=6";

const today = toLocalIsoDate(new Date());
const state = {
  startDate: getMondayIso(today),
  data: null,
  session: null,
  contextTarget: null,
  modalMode: "edit",
  activeNav: "dashboard",
  currentLogin: "default",
  tiles: [],
};
let contextMenu = null;
let editModal = null;

function csrfCookie() {
  const item = document.cookie.split("; ").find((part) => part.startsWith("planning_genie_csrf="));
  return item ? decodeURIComponent(item.slice("planning_genie_csrf=".length)) : "";
}

async function api(path, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const token = csrfCookie();
    if (token) headers.set("X-CSRF-Token", token);
  }
  const response = await fetch(path, {
    ...options,
    method,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401) {
    window.location.assign("/");
    throw new Error("Session expirée. Veuillez vous reconnecter.");
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || `Erreur HTTP ${response.status}`);
  return payload;
}

function feedback(message, isError = false, target = "#manager-feedback") {
  const element = document.querySelector(target);
  if (!element) return;
  element.textContent = message;
  element.classList.remove("hidden", "text-rose-700", "text-emerald-700", "border-rose-200", "border-emerald-200", "bg-rose-50", "bg-emerald-50");
  element.classList.add("border", isError ? "text-rose-700" : "text-emerald-700", isError ? "border-rose-200" : "border-emerald-200", isError ? "bg-rose-50" : "bg-emerald-50");
}

function clearFeedback(target = "#manager-feedback") {
  const element = document.querySelector(target);
  if (!element) return;
  element.textContent = "";
  element.classList.add("hidden");
}

function hideContextMenu() {
  contextMenu?.classList.add("hidden");
}

function closeEditModal() {
  editModal?.classList.add("hidden");
  editModal?.classList.remove("flex");
}

async function loadPartials() {
  const partials = [
    ["#mgr-header-slot", "/html/manager/partials/header.html"],
    ["#mgr-sidebar-slot", "/html/manager/partials/sidebar.html"],
    ["#mgr-kpis-slot", "/html/manager/partials/kpis.html"],
    ["#mgr-planning-slot", "/html/manager/partials/planning.html"],
    ["#mgr-requests-slot", "/html/manager/partials/requests.html"],
    ["#mgr-team-slot", "/html/manager/partials/team-and-settings.html"],
    ["#mgr-tools-slot", "/html/manager/partials/tools.html"],
    ["#mgr-modals-slot", "/html/manager/partials/modals.html"],
  ];
  await Promise.all(partials.map(async ([selector, url]) => {
    const response = await fetch(url, { credentials: "same-origin", cache: "no-store" });
    if (!response.ok) throw new Error(`Chargement impossible : ${url} (${response.status})`);
    document.querySelector(selector).innerHTML = await response.text();
  }));
  contextMenu = document.getElementById("planning-context-menu");
  editModal = document.getElementById("mgr-edit-modal");
}

async function loadSession() {
  const payload = await api("/api/auth/session");
  state.session = payload;
  const user = payload.user || {};
  state.currentLogin = user.login_windows || "default";
  state.tiles = loadTilesConfig(state.currentLogin);
  const switchButton = document.getElementById("btn-switch-agent");
  if (switchButton) switchButton.href = "/dashboard/agent";
  renderIdentityBanner(state);
  applyTilesLayout(state);
}

async function loadPlaces() {
  if (!state.data?.permissions?.planning) return;
  const payload = await api("/api/manager/places");
  for (const selector of ["#bulk-location", "#mgr-modal-location"]) {
    const select = document.querySelector(selector);
    if (!select) continue;
    const previous = select.value;
    select.replaceChildren(new Option("Choisir un lieu autorisé", ""));
    for (const place of payload.places || []) select.add(new Option(place.libelle, place.libelle));
    if (previous) select.value = previous;
  }
}

async function decideRequest(idPosition, action) {
  const commentaire = window.prompt(action === "VALIDER" ? "Commentaire éventuel (facultatif) :" : "Motif du refus (facultatif) :");
  if (commentaire === null) return;
  try {
    await api(`/api/manager/requests/${idPosition}/decision`, {
      method: "POST",
      body: JSON.stringify({ action, commentaire: commentaire.trim() || null }),
    });
    await loadDashboard();
    feedback(action === "VALIDER" ? "Demande validée." : "Demande refusée.");
  } catch (error) {
    feedback(error.message, true);
  }
}

async function loadDashboard() {
  clearFeedback();
  try {
    const data = await api(`/api/manager/dashboard?start_date=${encodeURIComponent(state.startDate)}`);
    state.data = data;
    renderIdentityBanner(state);
    renderKpis(data.kpis, data);
    renderSelects(data, state);
    renderPlanningTable(data, state, contextMenu, (target) => {
      state.contextTarget = target;
    });
    renderPendingRequests(data.pending_requests, state, decideRequest);
    renderRationnaire(data.rationnaire_s1 || []);
    if (state.activeNav === "team") renderTeamList(data.team_members || []);
    await loadPlaces();
    if (data.suppleance_en_cours?.delegated) {
      feedback(`Accès en suppléance — titulaire #${data.suppleance_en_cours.id_titulaire}. Les droits sont limités à ceux délégués.`);
    }
  } catch (error) {
    feedback(error.message, true);
  }
}

function bindEvents() {
  document.querySelectorAll(".mgr-nav-btn").forEach((button) => {
    button.addEventListener("click", () => {
      switchNav(button.dataset.nav || "dashboard", state);
    });
  });

  document.getElementById("btn-save-tiles")?.addEventListener("click", () => {
    saveTilesConfig(state.tiles, state.currentLogin);
    applyTilesLayout(state);
    feedback("Disposition enregistrée.");
  });

  document.getElementById("btn-reset-tiles")?.addEventListener("click", () => {
    state.tiles = DEFAULT_TILES.map((tile) => ({ ...tile }));
    saveTilesConfig(state.tiles, state.currentLogin);
    renderTilesSettings(state);
    applyTilesLayout(state);
    feedback("Disposition par défaut restaurée.");
  });

  document.addEventListener("click", (event) => {
    if (contextMenu && !contextMenu.contains(event.target)) hideContextMenu();
  });

  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-manager-rationnaire-export]");
    if (!button) return;
    const format = button.dataset.managerRationnaireExport;
    const status = document.getElementById("manager-rationnaire-export-feedback");
    button.disabled = true;
    try {
      const response = await fetch(`/api/manager/rationnaire/export?format=${encodeURIComponent(format)}`, {
        credentials: "same-origin", cache: "no-store",
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || `Erreur HTTP ${response.status}`);
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `effectif-rationnaire.${format}`;
      link.click();
      URL.revokeObjectURL(url);
      if (status) {
        status.textContent = "Export rationnaire téléchargé.";
        status.className = "mb-2 min-h-[1rem] text-[11px] text-emerald-700";
      }
    } catch (error) {
      if (status) {
        status.textContent = error.message;
        status.className = "mb-2 min-h-[1rem] text-[11px] text-rose-700";
      }
    } finally {
      button.disabled = false;
    }
  });

  document.getElementById("btn-prev-week")?.addEventListener("click", async () => {
    state.startDate = shiftDaysIso(state.startDate, -7);
    await loadDashboard();
  });
  document.getElementById("btn-next-week")?.addEventListener("click", async () => {
    state.startDate = shiftDaysIso(state.startDate, 7);
    await loadDashboard();
  });

  document.getElementById("ctx-edit-position")?.addEventListener("click", () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const position = state.contextTarget?.position;
    if (!position) return;
    state.modalMode = "edit";
    document.getElementById("mgr-modal-title").textContent = "Modifier la position";
    document.getElementById("mgr-field-type").classList.remove("hidden");
    document.getElementById("mgr-field-agent").classList.add("hidden");
    document.getElementById("mgr-modal-agent-label").textContent = "Transférer à l'agent";
    document.getElementById("mgr-field-location").classList.remove("hidden");
    document.getElementById("mgr-field-dates").classList.remove("hidden");
    document.getElementById("mgr-modal-type").value = position.code_type || "";
    document.getElementById("mgr-modal-start").value = position.date_debut || state.contextTarget.dayIso;
    document.getElementById("mgr-modal-end").value = position.date_fin || state.contextTarget.dayIso;
    const locationSelect = document.getElementById("mgr-modal-location");
    if (position.emplacement && !Array.from(locationSelect.options).some((option) => option.value === position.emplacement)) {
      locationSelect.add(new Option(`${position.emplacement} (lieu inactif)`, position.emplacement));
    }
    locationSelect.value = position.emplacement || "";
    document.getElementById("mgr-modal-motif").value = position.motif || "";
    editModal.classList.remove("hidden");
    editModal.classList.add("flex");
  });

  document.getElementById("ctx-create-position")?.addEventListener("click", () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const target = state.contextTarget;
    if (!target?.member?.id_agent || target.position) return;
    state.modalMode = "create";
    document.getElementById("mgr-modal-title").textContent = "Créer une position";
    document.getElementById("mgr-field-type").classList.remove("hidden");
    document.getElementById("mgr-field-agent").classList.remove("hidden");
    document.getElementById("mgr-modal-agent-label").textContent = "Agent";
    document.getElementById("mgr-field-dates").classList.remove("hidden");
    document.getElementById("mgr-field-location").classList.remove("hidden");
    document.getElementById("mgr-modal-agent").value = String(target.member.id_agent);
    const typeSelect = document.getElementById("mgr-modal-type");
    typeSelect.value = Array.from(typeSelect.options).some((option) => option.value === "PRESENT")
      ? "PRESENT"
      : (typeSelect.options[1]?.value || "");
    document.getElementById("mgr-modal-start").value = target.dayIso;
    document.getElementById("mgr-modal-end").value = target.dayIso;
    document.getElementById("mgr-modal-location").value = "";
    document.getElementById("mgr-modal-motif").value = "";
    editModal.classList.remove("hidden");
    editModal.classList.add("flex");
  });

  document.getElementById("ctx-delete-absence")?.addEventListener("click", async () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const position = state.contextTarget?.position;
    if (!position?.id_position) return;
    if (!window.confirm("Annuler cette position ? Elle restera dans l'historique.")) return;
    try {
      await api(`/api/manager/planning/position/${position.id_position}?version=${encodeURIComponent(position.version)}`, { method: "DELETE" });
      await loadDashboard();
      feedback("Position annulée. Elle reste dans l'historique.");
    } catch (error) {
      feedback(error.message, true);
    }
  });

  document.getElementById("ctx-transfer-mgmt")?.addEventListener("click", () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const position = state.contextTarget?.position;
    if (!position) return;
    state.modalMode = "transfer";
    document.getElementById("mgr-modal-title").textContent = "Transférer la position à un agent de l'équipe";
    document.getElementById("mgr-field-type").classList.add("hidden");
    document.getElementById("mgr-field-agent").classList.remove("hidden");
    document.getElementById("mgr-modal-agent-label").textContent = "Transférer à l'agent";
    document.getElementById("mgr-field-dates").classList.add("hidden");
    document.getElementById("mgr-field-location").classList.add("hidden");
    document.getElementById("mgr-modal-agent").value = String(position.id_agent);
    document.getElementById("mgr-modal-motif").value = position.motif || "";
    editModal.classList.remove("hidden");
    editModal.classList.add("flex");
  });

  document.getElementById("mgr-modal-cancel")?.addEventListener("click", closeEditModal);
  document.getElementById("mgr-modal-save")?.addEventListener("click", async () => {
    if (!canEditPlanningInCurrentContext(state)) return;
    const position = state.contextTarget?.position;
    if (!position?.id_position) return;
    const body = { motif: document.getElementById("mgr-modal-motif").value };
    let path = "/api/manager/planning/position";
    let method = "PATCH";
    let successMessage = "Position mise à jour.";
    if (state.modalMode === "edit") {
      body.id_position = position.id_position;
      body.version = position.version;
      body.code_type = document.getElementById("mgr-modal-type").value || position.code_type;
      body.date_debut = document.getElementById("mgr-modal-start").value;
      body.date_fin = document.getElementById("mgr-modal-end").value;
      const chosenLocation = document.getElementById("mgr-modal-location").value;
      if (chosenLocation !== (position.emplacement || "")) body.emplacement = chosenLocation;
    } else if (state.modalMode === "transfer") {
      body.id_position = position.id_position;
      body.version = position.version;
      body.nouvel_agent_id = Number(document.getElementById("mgr-modal-agent").value);
    } else {
      body.id_agent = Number(document.getElementById("mgr-modal-agent").value);
      body.code_type = document.getElementById("mgr-modal-type").value;
      body.date_debut = document.getElementById("mgr-modal-start").value;
      body.date_fin = document.getElementById("mgr-modal-end").value;
      body.emplacement = document.getElementById("mgr-modal-location").value || null;
      if (!body.code_type) return feedback("Choisissez un type de position.", true);
      if (!body.date_debut || !body.date_fin || body.date_fin < body.date_debut) {
        return feedback("Vérifiez les dates de début et de fin.", true);
      }
      if (["MISSION", "STAGE"].includes(body.code_type) && !body.emplacement) {
        return feedback("Choisissez un lieu autorisé.", true);
      }
      path = "/api/manager/planning/position";
      method = "POST";
      successMessage = "Position créée.";
    }
    try {
      await api(path, { method, body: JSON.stringify(body) });
      closeEditModal();
      await loadDashboard();
      feedback(successMessage);
    } catch (error) {
      feedback(error.message, true);
    }
  });

  document.getElementById("bulk-position-type")?.addEventListener("change", (event) => {
    const location = document.getElementById("bulk-location");
    const needsLocation = ["MISSION", "STAGE"].includes(event.target.value);
    if (location) location.disabled = !needsLocation;
  });

  document.getElementById("btn-apply-bulk")?.addEventListener("click", async () => {
    if (!canEditPlanningInCurrentContext(state)) return;
    const start = document.getElementById("bulk-date-start").value || state.startDate;
    const end = document.getElementById("bulk-date-end").value || start;
    const code = document.getElementById("bulk-position-type").value;
    const location = document.getElementById("bulk-location").value;
    const target = "#bulk-feedback";
    if (!code) return feedback("Choisissez une position.", true, target);
    if (end < start) return feedback("La date de fin doit être postérieure ou égale au début.", true, target);
    if (["MISSION", "STAGE"].includes(code) && !location) return feedback("Choisissez un lieu autorisé.", true, target);
    const button = document.getElementById("btn-apply-bulk");
    button.disabled = true;
    try {
      const result = await api("/api/manager/planning/bulk", {
        method: "POST",
        body: JSON.stringify({ date_debut: start, date_fin: end, code_type: code, emplacement: location || null }),
      });
      const createdCount = Number(result.count || 0);
      const cancelledCount = Number(result.cancelled_count || 0);
      const cancelledMessage = cancelledCount
        ? ` ${cancelledCount} position(s) chevauchante(s) annulée(s), historique conservé.`
        : " Aucune position existante à annuler.";
      feedback(`${createdCount} position(s) créée(s) pour l'équipe.${cancelledMessage}`, false, target);
      await loadDashboard();
    } catch (error) {
      feedback(error.message, true, target);
    } finally {
      button.disabled = !state.data?.permissions?.planning;
    }
  });
}

async function init() {
  try {
    await loadPartials();
    const dateStart = document.getElementById("bulk-date-start");
    const dateEnd = document.getElementById("bulk-date-end");
    if (dateStart) dateStart.value = today;
    if (dateEnd) dateEnd.value = today;
    await loadSession();
    for (const format of ["csv", "xlsx"]) {
      document.getElementById(`btn-manager-spa-${format}`)?.addEventListener("click", async (event) => {
        const button = event.currentTarget;
        const status = document.getElementById("manager-spa-feedback");
        button.disabled = true;
        try {
          const response = await fetch(`/api/manager/spa/export?format=${format}`, { credentials: "same-origin", cache: "no-store" });
          if (!response.ok) {
            const body = await response.json().catch(() => ({}));
            throw new Error(body.detail || `Erreur HTTP ${response.status}`);
          }
          const url = URL.createObjectURL(await response.blob());
          const link = document.createElement("a");
          link.href = url;
          link.download = `planning-spa.${format}`;
          link.click();
          URL.revokeObjectURL(url);
          if (status) { status.textContent = "Export SPA téléchargé."; status.className = "text-[11px] min-h-[1rem] text-emerald-700"; }
        } catch (error) {
          if (status) { status.textContent = error.message; status.className = "text-[11px] min-h-[1rem] text-rose-700"; }
        } finally { button.disabled = false; }
      });
    }
    bindEvents();
    await loadDashboard();
  } catch (error) {
    feedback(error.message, true);
  }
}

init();
