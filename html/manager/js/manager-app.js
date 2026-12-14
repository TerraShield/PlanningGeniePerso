import {
  apiUrl,
  DEFAULT_TILES,
  getMondayIso,
  loadTilesConfig,
  saveTilesConfig,
  shiftDaysIso,
  toLocalIsoDate,
} from "./manager-utils.js";
import {
  applyTilesLayout,
  canEditPlanningInCurrentContext,
  handleAuthOrAccessError,
  isActingAsSuppleant,
  renderIdentityBanner,
  renderKpis,
  renderPendingRequests,
  renderPlanningTable,
  renderSelects,
  renderTeamList,
  renderTilesSettings,
  switchNav,
} from "./manager-views.js";

const initialToday = toLocalIsoDate(new Date());

const state = {
  startDate: getMondayIso(initialToday),
  data: null,
  session: null,
  contextTarget: null,
  modalMode: "edit",
  activeNav: "dashboard",
  currentLogin: null,
  tiles: [],
};

let ctxMenu = null;
let editModal = null;

function hideContextMenu() {
  ctxMenu?.classList.add("hidden");
}

function closeEditModal() {
  editModal?.classList.add("hidden");
  editModal?.classList.remove("flex");
}

function getActiveLoginParam() {
  return state.currentLogin || undefined;
}

function scopedUrl(path) {
  return apiUrl(path, getActiveLoginParam());
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function isRationnaireTileVisible() {
  const cfg = Array.isArray(state.tiles)
    ? state.tiles.find((t) => t.id === "rationnaire")
    : null;
  return cfg ? cfg.visible !== false : true;
}

function updateRationnaireVisibility() {
  const slot = document.getElementById("mgr-rationnaire-slot");
  if (!slot) return;

  const tileVisible = isRationnaireTileVisible();
  const shouldShow =
    state.activeNav === "rationnaire" ||
    (state.activeNav === "dashboard" && tileVisible);

  slot.classList.toggle("hidden", !shouldShow);
}

function renderManagerRationnaire(rationnaireRows = []) {
  const slot = document.getElementById("mgr-rationnaire-slot");
  if (!slot) return;

  const rowsHtml =
    Array.isArray(rationnaireRows) && rationnaireRows.length
      ? rationnaireRows
          .map(
            (row) => `
            <tr class="hover:bg-slate-50/70">
              <td class="py-2 pr-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(row.jour || "")}</td>
              <td class="py-2 pr-3 text-slate-700 whitespace-nowrap">${Number(row.effectif_total || 0).toLocaleString("fr-FR")}</td>
              <td class="py-2 pr-3 text-slate-700 whitespace-nowrap">${escapeHtml(String(row.taux_presence ?? 0))}%</td>
              <td class="py-2 font-medium text-slate-800 whitespace-nowrap">${Number(row.repas_prevus || 0).toLocaleString("fr-FR")}</td>
            </tr>
          `
          )
          .join("")
      : `<tr><td colspan="4" class="py-4 text-center text-slate-400">Aucune donnée prévisionnelle disponible.</td></tr>`;

  slot.innerHTML = `
    <section id="sec-rationnaire" class="bg-marianne-surface rounded-lg border border-marianne-border shadow-xs p-4">
      <div class="flex flex-wrap items-center justify-between gap-2 pb-3 mb-3 border-b border-slate-200">
        <h3 class="text-sm font-bold text-marianne-blue">
          Restauration Collective : Effectifs Rationnaires Prévisionnels Semaine S+1
        </h3>
      </div>

      <div class="overflow-x-auto">
        <table class="w-full text-left border-collapse text-xs">
          <thead>
            <tr class="border-b border-slate-200 text-marianne-muted">
              <th class="py-2 pr-3 font-semibold">Jour</th>
              <th class="py-2 pr-3 font-semibold">Effectif Total Agents</th>
              <th class="py-2 pr-3 font-semibold">Taux de Présence Estimé</th>
              <th class="py-2 font-semibold">Nombre de Repas Prévus</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            ${rowsHtml}
          </tbody>
        </table>
      </div>
    </section>
  `;

  updateRationnaireVisibility();
}

async function loadManagerPartials() {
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

  await Promise.all(
    partials.map(async ([selector, url]) => {
      const target = document.querySelector(selector);
      if (!target) return;
      const resp = await fetch(url, { cache: "no-store" });
      if (!resp.ok) {
        throw new Error(`Erreur chargement partial ${url} (${resp.status})`);
      }
      target.innerHTML = await resp.text();
    })
  );

  ctxMenu = document.getElementById("planning-context-menu");
  editModal = document.getElementById("mgr-edit-modal");
}

async function loadSessionHeader() {
  const resp = await fetch(scopedUrl("/api/auth/session"));
  if (handleAuthOrAccessError(resp.status, state)) return;
  if (!resp.ok) return;
  const payload = await resp.json();
  state.session = payload;
  const u = payload.user || {};

  state.currentLogin = u.login_windows || null;
  state.tiles = loadTilesConfig(state.currentLogin);
  applyTilesLayout(state);
  updateRationnaireVisibility();
  renderIdentityBanner(state);

  const targetLogin = state.currentLogin || "";
  const switchAgentBtn = document.getElementById("btn-switch-agent");
  if (switchAgentBtn) {
    switchAgentBtn.href = targetLogin
      ? `/dashboard/agent?as_login=${encodeURIComponent(targetLogin)}`
      : "/dashboard/agent";
  }
}

async function loadManagerDashboard() {
  const resp = await fetch(
    scopedUrl(`/api/manager/dashboard?start_date=${encodeURIComponent(state.startDate)}`)
  );
  if (handleAuthOrAccessError(resp.status, state)) return;
  if (!resp.ok) {
    console.error("Erreur chargement dashboard manager:", resp.status, await resp.text());
    return;
  }
  const data = await resp.json();
  state.data = data;

  renderIdentityBanner(state);
  renderKpis(data.kpis);
  renderSelects(data, state);
  renderPlanningTable(data, state, ctxMenu, (ctx) => {
    state.contextTarget = ctx;
  });
  renderPendingRequests(data.pending_requests, state, loadManagerDashboard);
  renderManagerRationnaire(data.rationnaire_s1 || []);
  if (state.activeNav === "team") {
    renderTeamList(data.team_members || []);
  }
}

function bindEvents() {
  document.querySelectorAll(".mgr-nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.nav || "dashboard";
      switchNav(key, state);
      updateRationnaireVisibility();
    });
  });

  document.getElementById("btn-save-tiles")?.addEventListener("click", () => {
    saveTilesConfig(state.tiles, state.currentLogin);
    applyTilesLayout(state);
    updateRationnaireVisibility();
    const fb = document.getElementById("tiles-settings-feedback");
    if (fb) {
      fb.textContent = "Disposition des tuiles enregistrée.";
      setTimeout(() => {
        fb.textContent = "";
      }, 3000);
    }
  });

  document.getElementById("btn-reset-tiles")?.addEventListener("click", () => {
    state.tiles = DEFAULT_TILES.map((t) => ({ ...t }));
    saveTilesConfig(state.tiles, state.currentLogin);
    renderTilesSettings(state);
    applyTilesLayout(state);
    updateRationnaireVisibility();
    const fb = document.getElementById("tiles-settings-feedback");
    if (fb) {
      fb.textContent = "Disposition par défaut restaurée.";
      setTimeout(() => {
        fb.textContent = "";
      }, 3000);
    }
  });

  document.addEventListener("click", (e) => {
    if (ctxMenu && !ctxMenu.contains(e.target)) {
      hideContextMenu();
    }
  });

  document.getElementById("btn-prev-week")?.addEventListener("click", () => {
    state.startDate = shiftDaysIso(state.startDate, -7);
    loadManagerDashboard();
  });

  document.getElementById("btn-next-week")?.addEventListener("click", () => {
    state.startDate = shiftDaysIso(state.startDate, 7);
    loadManagerDashboard();
  });

  document.getElementById("ctx-edit-position")?.addEventListener("click", () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const tgt = state.contextTarget;
    if (!tgt?.position) return;

    state.modalMode = "edit";
    document.getElementById("mgr-modal-title").textContent = "Modifier la position";
    document.getElementById("mgr-field-type").classList.remove("hidden");
    document.getElementById("mgr-field-agent").classList.add("hidden");
    document.getElementById("mgr-field-dates").classList.remove("hidden");

    document.getElementById("mgr-modal-type").value = tgt.position.code_type || "";
    document.getElementById("mgr-modal-start").value = tgt.position.date_debut || tgt.dayIso;
    document.getElementById("mgr-modal-end").value = tgt.position.date_fin || tgt.dayIso;
    document.getElementById("mgr-modal-motif").value = tgt.position.motif || "";

    editModal.classList.remove("hidden");
    editModal.classList.add("flex");
  });

  document.getElementById("ctx-delete-absence")?.addEventListener("click", async () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const pos = state.contextTarget?.position;
    if (!pos?.id_position) return;

    const resp = await fetch(scopedUrl(`/api/manager/planning/position/${pos.id_position}`), {
      method: "DELETE",
    });
    if (handleAuthOrAccessError(resp.status, state)) return;
    if (resp.ok) {
      await loadManagerDashboard();
    }
  });

  document.getElementById("ctx-transfer-mgmt")?.addEventListener("click", () => {
    hideContextMenu();
    if (!canEditPlanningInCurrentContext(state)) return;
    const tgt = state.contextTarget;
    if (!tgt?.position) return;

    state.modalMode = "transfer";
    document.getElementById("mgr-modal-title").textContent = "Transférer la gestion";
    document.getElementById("mgr-field-type").classList.add("hidden");
    document.getElementById("mgr-field-agent").classList.remove("hidden");
    document.getElementById("mgr-field-dates").classList.add("hidden");

    document.getElementById("mgr-modal-agent").value = String(tgt.position.id_agent);
    document.getElementById("mgr-modal-motif").value = tgt.position.motif || "";

    editModal.classList.remove("hidden");
    editModal.classList.add("flex");
  });

  document.getElementById("mgr-modal-cancel")?.addEventListener("click", closeEditModal);

  document.getElementById("mgr-modal-save")?.addEventListener("click", async () => {
    if (!canEditPlanningInCurrentContext(state)) return;
    const pos = state.contextTarget?.position;
    if (!pos?.id_position) return;

    const body = {
      id_position: pos.id_position,
      motif: document.getElementById("mgr-modal-motif").value,
    };

    if (state.modalMode === "edit") {
      body.code_type = document.getElementById("mgr-modal-type").value || pos.code_type;
      body.date_debut = document.getElementById("mgr-modal-start").value;
      body.date_fin = document.getElementById("mgr-modal-end").value;
    } else {
      body.nouvel_agent_id = Number(document.getElementById("mgr-modal-agent").value);
    }

    const resp = await fetch(scopedUrl("/api/manager/planning/position"), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (handleAuthOrAccessError(resp.status, state)) return;

    if (resp.ok) {
      closeEditModal();
      await loadManagerDashboard();
    }
  });

  document.getElementById("btn-activate-delegation")?.addEventListener("click", async () => {
    if (isActingAsSuppleant(state)) return;
    const idSuppleant = Number(document.getElementById("select-suppleant")?.value || 0);
    const dStart = document.getElementById("delegation-start")?.value || state.startDate;
    const dEnd = document.getElementById("delegation-end")?.value || dStart;
    const deleguerDroits = Boolean(document.getElementById("delegation-rights")?.checked);
    const fb = document.getElementById("delegation-feedback");

    if (!idSuppleant) {
      if (fb) fb.textContent = "Sélectionnez un suppléant.";
      return;
    }

    const resp = await fetch(scopedUrl("/api/manager/delegation"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id_suppleant: idSuppleant,
        date_debut: dStart,
        date_fin: dEnd,
        deleguer_droits: deleguerDroits,
      }),
    });
    if (handleAuthOrAccessError(resp.status, state)) return;

    if (resp.ok) {
      if (fb) fb.textContent = "Suppléance activée.";
      await loadManagerDashboard();
    } else if (fb) {
      fb.textContent = `Erreur (${resp.status}) lors de l'activation.`;
    }
  });

  document.getElementById("btn-apply-bulk")?.addEventListener("click", async () => {
    if (!canEditPlanningInCurrentContext(state)) return;
    const dStart = document.getElementById("bulk-date-start")?.value || state.startDate;
    const dEnd = document.getElementById("bulk-date-end")?.value || dStart;
    const codeType = document.getElementById("bulk-position-type")?.value || "";
    const fb = document.getElementById("bulk-feedback");

    if (!codeType) {
      if (fb) fb.textContent = "Sélectionnez une position.";
      return;
    }

    const resp = await fetch(scopedUrl("/api/manager/planning/bulk"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        date_debut: dStart,
        date_fin: dEnd,
        code_type: codeType,
      }),
    });
    if (handleAuthOrAccessError(resp.status, state)) return;

    if (resp.ok) {
      if (fb) fb.textContent = "Modifications appliquées.";
      await loadManagerDashboard();
    } else if (fb) {
      const errData = await resp.json().catch(() => ({}));
      fb.textContent = errData.detail || `Erreur (${resp.status}).`;
    }
  });
}

async function init() {
  await loadManagerPartials();

  const today = toLocalIsoDate(new Date());
  state.startDate = getMondayIso(today);

  const dStartEl = document.getElementById("delegation-start");
  const dEndEl = document.getElementById("delegation-end");
  const bStartEl = document.getElementById("bulk-date-start");
  const bEndEl = document.getElementById("bulk-date-end");
  if (dStartEl) dStartEl.value = today;
  if (dEndEl) dEndEl.value = today;
  if (bStartEl) bStartEl.value = today;
  if (bEndEl) bEndEl.value = today;

  state.tiles = loadTilesConfig();
  applyTilesLayout(state);
  updateRationnaireVisibility();

  bindEvents();
  await loadSessionHeader();
  await loadManagerDashboard();
}

init();