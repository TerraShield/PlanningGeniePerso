const ADMIN_LOGIN_STORAGE_KEY = "planning_genie_as_login";
const ADMIN_TABS_PREFS_KEY = "planning_genie_admin_visible_tabs";
const ADMIN_USERS_PAGE_SIZE = 10;
let currentAdminLogin = null;

const DEFAULT_ADMIN_TILES = [
  { id: "sec-users", label: "1. Utilisateurs, Rôles & Flux CSV", visible: true, zone: "grid" },
  { id: "sec-org", label: "2. Organisation Hiérarchique & Workflow (N+1 → N+2)", visible: true, zone: "grid" },
  { id: "sec-positions", label: "3. Saisie/Consultation des Positions & Contraintes Métier", visible: true, zone: "grid" },
  { id: "sec-audit", label: "4. Historique Global & Journal d'Audit", visible: true, zone: "grid" },
];

function captureAsLoginFromUrl() {
  try {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("as_login");
    if (fromUrl && fromUrl.trim()) {
      const clean = fromUrl.trim();
      sessionStorage.setItem(ADMIN_LOGIN_STORAGE_KEY, clean);
      localStorage.setItem(ADMIN_LOGIN_STORAGE_KEY, clean);
      return clean;
    }
    return (
      sessionStorage.getItem(ADMIN_LOGIN_STORAGE_KEY) ||
      localStorage.getItem(ADMIN_LOGIN_STORAGE_KEY) ||
      null
    );
  } catch {
    return null;
  }
}

function getEffectiveAdminLogin() {
  if (currentAdminLogin) return currentAdminLogin;
  currentAdminLogin = captureAsLoginFromUrl();
  return currentAdminLogin;
}

function adminApiUrl(path) {
  const asLogin = getEffectiveAdminLogin();
  if (!asLogin) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}as_login=${encodeURIComponent(asLogin)}`;
}

// Initialisé une fois les fonctions déclarées
currentAdminLogin = getEffectiveAdminLogin();

function escapeHtml(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const adminState = {
  agents: [],
  services: [],
  typesPositions: [],
  absenceRequests: [],
  audit: [],
  selectedAgentId: null,
  tilesConfig: [],
  selectedSection: "",
  usersPage: 1,
};

function getAgentSectionCode(agent) {
  if (!agent) return "";

  const directCode =
    agent.code_section ??
    agent.section ??
    agent.section_code ??
    agent.service?.code_section ??
    agent.section?.code_section ??
    "";
  if (String(directCode).trim()) {
    return String(directCode).trim();
  }

  const idService = agent.id_service ?? agent.service_id ?? agent.service?.id_service;
  if (idService !== null && idService !== undefined && idService !== "") {
    const match = adminState.services.find(
      (s) => Number(s.id_service ?? s.id) === Number(idService)
    );
    if (match?.code_section) {
      return String(match.code_section).trim();
    }
  }

  return "";
}

function setPosFeedback(msg, isError = false) {
  const el = document.getElementById("admin-pos-feedback");
  if (!el) return;
  el.textContent = msg || "";
  el.className = `text-[11px] font-medium min-h-[1rem] ${
    isError ? "text-rose-700" : "text-emerald-700"
  }`;
}

function setPrefsFeedback(msg, isError = false) {
  const fb = document.getElementById("admin-prefs-feedback");
  if (!fb) return;
  fb.textContent = msg || "";
  fb.className = `text-xs font-medium ${isError ? "text-rose-700" : "text-emerald-700"}`;
}

function renderRoleBadge(codeRole) {
  const code = String(codeRole || "AGENT").toUpperCase();
  if (code === "MANAGER") {
    return `<span class="px-2 py-0.5 rounded bg-blue-100 text-blue-800 font-semibold text-[11px]">Responsable N+1</span>`;
  }
  if (code === "SECRETARIAT") {
    return `<span class="px-2 py-0.5 rounded bg-purple-100 text-purple-800 font-semibold text-[11px]">Secrétariat</span>`;
  }
  if (code === "ADMIN") {
    return `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-semibold text-[11px]">Admin</span>`;
  }
  return `<span class="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold text-[11px]">Agent</span>`;
}

function formatStatutBadge(statutRaw) {
  const s = String(statutRaw || "").trim().toUpperCase();
  if (s.startsWith("VALID")) {
    return {
      label: "Validé",
      cls: "bg-emerald-100 text-emerald-800 border border-emerald-200",
    };
  }
  if (s.startsWith("REFUS")) {
    return {
      label: "Refusé",
      cls: "bg-rose-100 text-rose-800 border border-rose-200",
    };
  }
  return {
    label: "En Attente",
    cls: "bg-amber-100 text-amber-800 border border-amber-200",
  };
}

function normalizeTilesConfig(rawList) {
  const mapById = new Map();
  if (Array.isArray(rawList)) {
    rawList.forEach((item, idx) => {
      if (item && item.id) {
        const def = DEFAULT_ADMIN_TILES.find((d) => d.id === item.id);
        if (!def) return;
        mapById.set(item.id, {
          id: item.id,
          label: item.label || def.label || item.id,
          visible: item.visible !== false,
          zone: item.zone === "bottom" ? "bottom" : "grid",
          order: typeof item.order === "number" ? item.order : idx,
        });
      }
    });
  }

  return DEFAULT_ADMIN_TILES.map((def, idx) => {
    const existing = mapById.get(def.id);
    if (existing) return existing;
    return { ...def, order: idx };
  }).sort((a, b) => a.order - b.order);
}

function loadAdminTabPrefs() {
  try {
    const raw = localStorage.getItem(ADMIN_TABS_PREFS_KEY);
    if (!raw) return normalizeTilesConfig([]);
    const parsed = JSON.parse(raw);

    if (parsed && !Array.isArray(parsed) && typeof parsed === "object") {
      return normalizeTilesConfig(
        DEFAULT_ADMIN_TILES.map((def, idx) => ({
          ...def,
          visible: parsed[def.id] !== false,
          order: idx,
        }))
      );
    }

    return normalizeTilesConfig(parsed);
  } catch {
    return normalizeTilesConfig([]);
  }
}

function saveAdminTabPrefs(tiles) {
  try {
    const normalized = normalizeTilesConfig(tiles).map((t, idx) => ({
      id: t.id,
      label: t.label,
      visible: t.visible,
      zone: t.zone,
      order: idx,
    }));
    adminState.tilesConfig = normalized;
    localStorage.setItem(ADMIN_TABS_PREFS_KEY, JSON.stringify(normalized));
  } catch {
    // ignorer si localStorage indisponible
  }
}

function setupAdminTabsAndPreferences() {
  const navButtons = Array.from(document.querySelectorAll("#admin-nav .nav-btn"));
  const adminGrid = document.getElementById("admin-grid");
  const bottomSlot = document.getElementById("admin-bottom-slot");
  const settingsSection = document.getElementById("sec-settings");
  const rowsContainer = document.getElementById("admin-prefs-rows");
  if (!navButtons.length) return;

  adminState.tilesConfig = loadAdminTabPrefs();
  let activeTab = "sec-overview";

  function getTileCfg(id) {
    return (
      adminState.tilesConfig.find((t) => t.id === id) || {
        id,
        visible: true,
        zone: "grid",
      }
    );
  }

  function applyDomOrderAndZones() {
    adminState.tilesConfig.forEach((cfg) => {
      const sec = document.getElementById(cfg.id);
      if (!sec) return;
      if (cfg.zone === "bottom" && bottomSlot) {
        bottomSlot.appendChild(sec);
      } else if (adminGrid) {
        adminGrid.appendChild(sec);
      }
    });
  }

  function renderCurrentView() {
    applyDomOrderAndZones();

    const isOverview = activeTab === "sec-overview";
    const isSettings = activeTab === "sec-settings";

    navButtons.forEach((btn) => {
      const targetId = btn.dataset.target;
      const isCurrent = targetId === activeTab;
      btn.className = isCurrent
        ? "nav-btn w-full text-left px-3 py-2 rounded font-semibold bg-marianne-blue text-white cursor-pointer"
        : "nav-btn w-full text-left px-3 py-2 rounded font-medium text-slate-700 hover:bg-slate-100 cursor-pointer";

      if (targetId !== "sec-overview" && targetId !== "sec-settings" && !getTileCfg(targetId).visible) {
        btn.classList.add("hidden");
      }
    });

    if (settingsSection) {
      settingsSection.classList.toggle("hidden", !isSettings);
    }

    if (adminGrid) {
      const hasVisibleGridTile = adminState.tilesConfig.some(
        (t) => t.zone === "grid" && (isOverview ? t.visible : t.id === activeTab)
      );
      adminGrid.classList.toggle("hidden", isSettings || !hasVisibleGridTile);
      adminGrid.classList.toggle("xl:grid-cols-2", isOverview);
      adminGrid.classList.toggle("grid-cols-1", true);
    }

    if (bottomSlot) {
      const hasVisibleBottomTile = adminState.tilesConfig.some(
        (t) => t.zone === "bottom" && (isOverview ? t.visible : t.id === activeTab)
      );
      bottomSlot.classList.toggle("hidden", isSettings || !hasVisibleBottomTile);
    }

    adminState.tilesConfig.forEach((cfg) => {
      const sec = document.getElementById(cfg.id);
      if (!sec) return;
      if (isSettings) {
        sec.classList.add("hidden");
      } else if (isOverview) {
        sec.classList.toggle("hidden", !cfg.visible);
      } else {
        sec.classList.toggle("hidden", cfg.id !== activeTab);
      }
    });
  }

  function renderSettingsRows() {
    if (!rowsContainer) return;

    rowsContainer.innerHTML = adminState.tilesConfig
      .map((cfg, index) => {
        const isFirst = index === 0;
        const isLast = index === adminState.tilesConfig.length - 1;
        return `
          <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3 px-4 py-3.5 hover:bg-slate-50/60">
            <label class="flex items-center gap-3 cursor-pointer select-none min-w-0">
              <input
                type="checkbox"
                data-pref-id="${escapeHtml(cfg.id)}"
                class="pref-visible-cb h-4 w-4 rounded border-slate-300 text-marianne-blue focus:ring-marianne-blue cursor-pointer"
                ${cfg.visible ? "checked" : ""}
              />
              <span class="text-xs sm:text-sm font-medium text-slate-800 truncate">
                ${escapeHtml(cfg.label)}
              </span>
            </label>

            <div class="flex items-center gap-2 shrink-0 self-end sm:self-auto">
              <select
                data-zone-id="${escapeHtml(cfg.id)}"
                class="pref-zone-select rounded border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 focus:outline-none focus:border-marianne-blue cursor-pointer"
              >
                <option value="grid" ${cfg.zone === "grid" ? "selected" : ""}>Zone principale (Grille)</option>
                <option value="bottom" ${cfg.zone === "bottom" ? "selected" : ""}>Zone basse (Pleine largeur)</option>
              </select>

              <button
                type="button"
                data-move-id="${escapeHtml(cfg.id)}"
                data-dir="-1"
                ${isFirst ? "disabled" : ""}
                title="Monter"
                class="pref-move-btn w-8 h-8 rounded border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-35 disabled:pointer-events-none text-xs font-bold cursor-pointer"
              >
                &uarr;
              </button>

              <button
                type="button"
                data-move-id="${escapeHtml(cfg.id)}"
                data-dir="1"
                ${isLast ? "disabled" : ""}
                title="Descendre"
                class="pref-move-btn w-8 h-8 rounded border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-35 disabled:pointer-events-none text-xs font-bold cursor-pointer"
              >
                &darr;
              </button>
            </div>
          </div>
        `;
      })
      .join("");

    rowsContainer.querySelectorAll(".pref-visible-cb").forEach((cb) => {
      cb.addEventListener("change", () => {
        const id = cb.dataset.prefId;
        const target = adminState.tilesConfig.find((t) => t.id === id);
        if (!target) return;
        target.visible = cb.checked;
        saveAdminTabPrefs(adminState.tilesConfig);

        if (!target.visible && activeTab === id) {
          activeTab = "sec-overview";
        }
        renderSettingsRows();
        renderCurrentView();
        setPrefsFeedback("Préférences d'affichage enregistrées.");
      });
    });

    rowsContainer.querySelectorAll(".pref-zone-select").forEach((sel) => {
      sel.addEventListener("change", () => {
        const id = sel.dataset.zoneId;
        const target = adminState.tilesConfig.find((t) => t.id === id);
        if (!target) return;
        target.zone = sel.value === "bottom" ? "bottom" : "grid";
        saveAdminTabPrefs(adminState.tilesConfig);
        renderCurrentView();
        setPrefsFeedback("Zone d'emplacement mise à jour.");
      });
    });

    rowsContainer.querySelectorAll(".pref-move-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.dataset.moveId;
        const delta = Number(btn.dataset.dir || 0);
        const idx = adminState.tilesConfig.findIndex((t) => t.id === id);
        const nextIdx = idx + delta;
        if (idx < 0 || nextIdx < 0 || nextIdx >= adminState.tilesConfig.length) return;

        const [moved] = adminState.tilesConfig.splice(idx, 1);
        adminState.tilesConfig.splice(nextIdx, 0, moved);
        saveAdminTabPrefs(adminState.tilesConfig);
        renderSettingsRows();
        renderCurrentView();
        setPrefsFeedback("Ordre d'apparition mis à jour.");
      });
    });
  }

  navButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.target || "sec-overview";
      renderCurrentView();
    });
  });

  document.getElementById("admin-reset-prefs-btn")?.addEventListener("click", () => {
    localStorage.removeItem(ADMIN_TABS_PREFS_KEY);
    adminState.tilesConfig = normalizeTilesConfig([]);
    activeTab = "sec-overview";
    renderSettingsRows();
    renderCurrentView();
    setPrefsFeedback("Paramètres réinitialisés par défaut.");
  });

  renderSettingsRows();
  renderCurrentView();
}

function ensureUsersControlsDom() {
  const usersSection = document.getElementById("sec-users");
  if (!usersSection) return;

  const pagers = Array.from(usersSection.querySelectorAll("#admin-users-pagination"));
  if (pagers.length > 1) {
    pagers.slice(1).forEach((el) => el.remove());
  }

  if (!document.getElementById("admin-user-section-filter")) {
    const headerBar = usersSection.querySelector("div.flex.flex-wrap");
    if (headerBar) {
      const select = document.createElement("select");
      select.id = "admin-user-section-filter";
      select.setAttribute("aria-label", "Filtrer par code section");
      select.className =
        "rounded border border-marianne-border bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 cursor-pointer";
      select.innerHTML = `<option value="">Toutes les sections</option>`;
      headerBar.appendChild(select);
    }
  }
}

function populateUserSectionFilter(agents) {
  ensureUsersControlsDom();
  const select = document.getElementById("admin-user-section-filter");
  if (!select) return;

  const codes = Array.from(
    new Set(agents.map((a) => getAgentSectionCode(a)).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b, "fr", { numeric: true }));

  const currentVal = codes.includes(adminState.selectedSection)
    ? adminState.selectedSection
    : "";
  adminState.selectedSection = currentVal;

  select.innerHTML = `<option value="">Toutes les sections</option>`;
  for (const code of codes) {
    const opt = document.createElement("option");
    opt.value = code;
    opt.textContent = code;
    select.appendChild(opt);
  }
  select.value = currentVal;
}

function getFilteredAgents() {
  if (!adminState.selectedSection) return adminState.agents;
  return adminState.agents.filter(
    (a) => getAgentSectionCode(a) === adminState.selectedSection
  );
}

function renderUsersTable(agents) {
  ensureUsersControlsDom();
  const tbody = document.getElementById("admin-users-tbody");
  const pageIndicator = document.getElementById("admin-users-page-indicator");
  const totalInfo = document.getElementById("admin-users-total-info");
  const prevBtn = document.getElementById("admin-users-prev-page");
  const nextBtn = document.getElementById("admin-users-next-page");
  if (!tbody) return;

  const filtered = getFilteredAgents();
  const totalCount = filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalCount / ADMIN_USERS_PAGE_SIZE));

  if (adminState.usersPage > totalPages) adminState.usersPage = totalPages;
  if (adminState.usersPage < 1) adminState.usersPage = 1;

  if (pageIndicator) {
    pageIndicator.textContent = `${adminState.usersPage}/${totalPages}`;
  }
  if (totalInfo) {
    totalInfo.textContent = `${totalCount} agent(s)${
      adminState.selectedSection ? ` — Section ${adminState.selectedSection}` : ""
    }`;
  }
  if (prevBtn) {
    prevBtn.disabled = adminState.usersPage <= 1;
  }
  if (nextBtn) {
    nextBtn.disabled = adminState.usersPage >= totalPages;
  }

  if (!totalCount) {
    tbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-slate-400">Aucun agent trouvé.</td></tr>`;
    return;
  }

  const startIdx = (adminState.usersPage - 1) * ADMIN_USERS_PAGE_SIZE;
  const pageItems = filtered.slice(startIdx, startIdx + ADMIN_USERS_PAGE_SIZE);

  tbody.innerHTML = pageItems
    .map((a) => {
      const fullName = `${a.nom || ""} ${a.prenom || ""}`.trim();
      const sectionCode = getAgentSectionCode(a) || "—";
      return `
        <tr class="hover:bg-slate-50/70">
          <td class="py-2 pr-3 font-mono text-slate-700 whitespace-nowrap">${escapeHtml(a.login_windows || "—")}</td>
          <td class="py-2 pr-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(fullName)}</td>
          <td class="py-2 pr-3 font-mono text-slate-600 whitespace-nowrap">${escapeHtml(sectionCode)}</td>
          <td class="py-2 pr-3 whitespace-nowrap">${renderRoleBadge(a.code_role)}</td>
          <td class="py-2 pr-3 text-slate-600">${escapeHtml(a.superieur_n1 || "—")}</td>
          <td class="py-2 text-right whitespace-nowrap">
            <button
              type="button"
              data-edit-role-id="${a.id_agent}"
              class="btn-edit-role text-marianne-blue hover:underline font-medium cursor-pointer"
            >
              Éditer rôle
            </button>
          </td>
        </tr>
      `;
    })
    .join("");

  tbody.querySelectorAll(".btn-edit-role").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idAgent = Number(btn.dataset.editRoleId);
      const target = adminState.agents.find((x) => Number(x.id_agent) === idAgent);
      if (!target) return;

      adminState.selectedAgentId = idAgent;
      const modal = document.getElementById("admin-role-modal");
      const nameEl = document.getElementById("admin-role-target-name");
      const selEl = document.getElementById("admin-role-select");

      if (nameEl) {
        nameEl.textContent = `${target.nom || ""} ${target.prenom || ""} (${target.login_windows || ""})`.trim();
      }
      if (selEl) {
        selEl.value = String(target.code_role || "AGENT").toUpperCase();
      }
      if (modal) {
        modal.classList.remove("hidden");
        modal.classList.add("flex");
      }
    });
  });
}

function bindUsersFilterAndPagination() {
  ensureUsersControlsDom();

  document.getElementById("admin-user-section-filter")?.addEventListener("change", (e) => {
    adminState.selectedSection = e.target.value || "";
    adminState.usersPage = 1;
    renderUsersTable(adminState.agents);
  });

  document.getElementById("admin-users-prev-page")?.addEventListener("click", () => {
    if (adminState.usersPage > 1) {
      adminState.usersPage -= 1;
      renderUsersTable(adminState.agents);
    }
  });

  document.getElementById("admin-users-next-page")?.addEventListener("click", () => {
    const totalPages = Math.max(1, Math.ceil(getFilteredAgents().length / ADMIN_USERS_PAGE_SIZE));
    if (adminState.usersPage < totalPages) {
      adminState.usersPage += 1;
      renderUsersTable(adminState.agents);
    }
  });
}

function renderPositionSelects(agents, typesPositions) {
  const agentSel = document.getElementById("admin-pos-agent");
  const typeSel = document.getElementById("admin-pos-type");

  if (agentSel) {
    const prev = agentSel.value;
    agentSel.innerHTML = `<option value="">Sélectionner un agent...</option>`;
    for (const a of agents) {
      const opt = document.createElement("option");
      opt.value = String(a.id_agent);
      opt.textContent = `${a.nom || ""} ${a.prenom || ""}`.trim();
      agentSel.appendChild(opt);
    }
    if (prev) agentSel.value = prev;
  }

  if (typeSel) {
    const prev = typeSel.value;
    typeSel.innerHTML = `<option value="">Permission (Congé)</option>`;
    for (const tp of typesPositions) {
      const opt = document.createElement("option");
      opt.value = String(tp.id_type_position);
      opt.textContent = tp.libelle || tp.code_type;
      typeSel.appendChild(opt);
    }
    if (prev) typeSel.value = prev;
  }
}

function renderAuditTable(auditRows, absenceRequests = []) {
  const tbody = document.getElementById("admin-audit-tbody");
  if (!tbody) return;

  const filterVal = (document.getElementById("admin-audit-filter")?.value || "")
    .trim()
    .toLowerCase();

  const absenceItems = absenceRequests.map((req) => {
    const agentNom =
      `${req.agent_nom || ""} ${req.agent_prenom || ""}`.trim() ||
      req.login_windows ||
      "Agent";
    const periode =
      req.date_debut === req.date_fin
        ? req.date_debut
        : `${req.date_debut} → ${req.date_fin}`;
    const libellePos = req.type_libelle || req.code_type || "Absence";
    const operation = `${libellePos} (${periode})${req.motif ? ` — ${req.motif}` : ""}`;
    const badge = formatStatutBadge(req.statut_global);
    const valideur = `${req.valideur_prenom || ""} ${req.valideur_nom || ""}`.trim();
    const decisionText = valideur ? `${badge.label} (${valideur})` : badge.label;

    return {
      horodatage: req.date_derniere_modif || req.date_saisie || req.date_debut || "",
      agent: agentNom,
      operation,
      decisionText,
      badgeCls: badge.cls,
      searchBlob: `${agentNom} ${operation} ${decisionText} ${req.statut_global || ""}`.toLowerCase(),
    };
  });

  const auditItems = auditRows.map((r) => {
    const auteur = `${r.auteur_prenom || ""} ${r.auteur_nom || ""}`.trim() || "Système";
    const operation = r.details || r.type_action || "";
    const act = String(r.type_action || "").toUpperCase();
    let badgeCls = "bg-slate-100 text-slate-700 border border-slate-200";
    if (act.includes("VALID")) {
      badgeCls = "bg-emerald-100 text-emerald-800 border border-emerald-200";
    } else if (act.includes("REFUS")) {
      badgeCls = "bg-rose-100 text-rose-800 border border-rose-200";
    } else if (act.includes("ATTENTE")) {
      badgeCls = "bg-amber-100 text-amber-800 border border-amber-200";
    }

    return {
      horodatage: r.date_action || "",
      agent: auteur,
      operation,
      decisionText: r.type_action || "Modifié par Admin",
      badgeCls,
      searchBlob: `${auteur} ${operation} ${r.type_action || ""} ${r.date_action || ""}`.toLowerCase(),
    };
  });

  const combined = [...absenceItems, ...auditItems];
  const filtered = filterVal
    ? combined.filter((item) => item.searchBlob.includes(filterVal))
    : combined;

  if (!filtered.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="py-4 text-center text-slate-400">Aucune demande d'absence ou entrée d'audit.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered
    .slice(0, 15)
    .map(
      (item) => `
      <tr class="hover:bg-slate-50/70">
        <td class="py-2 pr-3 text-slate-500 whitespace-nowrap">${escapeHtml(item.horodatage)}</td>
        <td class="py-2 pr-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(item.agent)}</td>
        <td class="py-2 pr-3 text-slate-700">${escapeHtml(item.operation)}</td>
        <td class="py-2 whitespace-nowrap">
          <span class="px-2 py-0.5 rounded font-semibold text-[11px] ${item.badgeCls}">
            ${escapeHtml(item.decisionText)}
          </span>
        </td>
      </tr>
    `
    )
    .join("");
}

function formatFrNumber(num) {
  return Number(num || 0).toLocaleString("fr-FR");
}

function renderAdminKpisAndRationnaire(kpis = {}, rationnaireRows = []) {
  const elEffectifs = document.getElementById("admin-kpi-effectifs");
  const elConges = document.getElementById("admin-kpi-conges");
  const elMission = document.getElementById("admin-kpi-mission");
  const elAbsentExcep = document.getElementById("admin-kpi-absent-excep");
  const tbody = document.getElementById("admin-rationnaire-tbody");

  if (elEffectifs) elEffectifs.textContent = formatFrNumber(kpis.vue_globale_effectifs);
  if (elConges) elConges.textContent = formatFrNumber(kpis.en_conges);
  if (elMission) elMission.textContent = formatFrNumber(kpis.en_mission);
  if (elAbsentExcep) elAbsentExcep.textContent = formatFrNumber(kpis.absent_exceptionnel);

  if (!tbody) return;
  if (!Array.isArray(rationnaireRows) || !rationnaireRows.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="py-4 text-center text-slate-400">Aucune donnée prévisionnelle disponible.</td></tr>`;
    return;
  }

  tbody.innerHTML = rationnaireRows
    .map(
      (row) => `
      <tr class="hover:bg-slate-50/70">
        <td class="py-2 pr-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(row.jour || "")}</td>
        <td class="py-2 pr-3 text-slate-700 whitespace-nowrap">${formatFrNumber(row.effectif_total)}</td>
        <td class="py-2 pr-3 text-slate-700 whitespace-nowrap">${escapeHtml(String(row.taux_presence ?? 0))}%</td>
        <td class="py-2 font-medium text-slate-800 whitespace-nowrap">${formatFrNumber(row.repas_prevus)}</td>
      </tr>
    `
    )
    .join("");
}

async function loadAdminData() {
  const usersTbody = document.getElementById("admin-users-tbody");
  const auditTbody = document.getElementById("admin-audit-tbody");

  try {
    const resp = await fetch(adminApiUrl("/api/admin/dashboard"));
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      const msg =
        typeof err.detail === "string"
          ? err.detail
          : err.detail?.message || `Accès admin refusé ou erreur (${resp.status}).`;

      if (usersTbody) {
        usersTbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-rose-600">${escapeHtml(msg)}</td></tr>`;
      }
      if (auditTbody) {
        auditTbody.innerHTML = `<tr><td colspan="4" class="py-4 text-center text-rose-600">${escapeHtml(msg)}</td></tr>`;
      }
      return;
    }

    const data = await resp.json();
    renderAdminKpisAndRationnaire(data.kpis, data.rationnaire_s1);
    adminState.agents = data.agents || [];
    adminState.services = data.services || data.organisation?.services || [];
    adminState.typesPositions = data.types_positions || [];
    adminState.absenceRequests = data.absence_requests || [];
    adminState.audit = data.audit || [];

    const countEl = document.getElementById("admin-agents-count");
    if (countEl) {
      countEl.textContent = String(adminState.agents.length);
    }

    populateUserSectionFilter(adminState.agents);
    renderUsersTable(adminState.agents);
    renderPositionSelects(adminState.agents, adminState.typesPositions);
    renderAuditTable(adminState.audit, adminState.absenceRequests);
  } catch (err) {
    const msg = `Erreur réseau lors du chargement : ${err.message}`;
    if (auditTbody) {
      auditTbody.innerHTML = `<tr><td colspan="4" class="py-4 text-center text-rose-600">${escapeHtml(msg)}</td></tr>`;
    }
  }
}

function bindRoleModal() {
  const modal = document.getElementById("admin-role-modal");
  const closeFn = () => {
    modal?.classList.add("hidden");
    modal?.classList.remove("flex");
    adminState.selectedAgentId = null;
  };

  document.getElementById("admin-role-close")?.addEventListener("click", closeFn);
  document.getElementById("admin-role-cancel")?.addEventListener("click", closeFn);

  document.getElementById("admin-role-save")?.addEventListener("click", async () => {
    if (!adminState.selectedAgentId) return;
    const codeRole = document.getElementById("admin-role-select")?.value;
    const resp = await fetch(adminApiUrl(`/api/admin/agents/${adminState.selectedAgentId}/role`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code_role: codeRole }),
    });
    if (resp.ok) {
      closeFn();
      await loadAdminData();
    }
  });
}

async function initAdminPage() {
  const statusBadge = document.getElementById("admin-status-badge");
  const sessionLoginEl = document.getElementById("admin-session-login");
  const sessionRoleEl = document.getElementById("admin-session-role");

  setupAdminTabsAndPreferences();
  bindUsersFilterAndPagination();

  const todayStr = new Date().toISOString().slice(0, 10);
  const startInput = document.getElementById("admin-pos-start");
  const endInput = document.getElementById("admin-pos-end");
  if (startInput && !startInput.value) startInput.value = todayStr;
  if (endInput && !endInput.value) endInput.value = todayStr;

  try {
    const resp = await fetch(adminApiUrl("/api/auth/session"));
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const data = await resp.json();
    const user = data.user || {};

    if (sessionLoginEl) {
      sessionLoginEl.textContent = `Session Windows : ${user.login_windows || "INCONNU"}`;
    }
    if (sessionRoleEl) {
      sessionRoleEl.textContent = `Profil : ${user.role?.libelle || user.role?.code_role || "Administrateur"}`;
    }
    if (statusBadge) {
      statusBadge.textContent = "Connecté";
    }
  } catch (err) {
    if (statusBadge) {
      statusBadge.textContent = "Session non vérifiée";
    }
    console.warn("Session admin non chargée :", err);
  }

  document.getElementById("admin-audit-filter")?.addEventListener("input", () => {
    renderAuditTable(adminState.audit, adminState.absenceRequests);
  });

  document.getElementById("admin-force-position-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const idAgent = Number(document.getElementById("admin-pos-agent")?.value || 0);
    const idType = Number(document.getElementById("admin-pos-type")?.value || 0);
    const dStart = document.getElementById("admin-pos-start")?.value;
    const dEnd = document.getElementById("admin-pos-end")?.value;

    if (!idAgent || !idType || !dStart || !dEnd) {
      setPosFeedback("Complétez l'agent, le type et les dates.", true);
      return;
    }

    const resp = await fetch(adminApiUrl("/api/admin/positions/force"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        id_agent: idAgent,
        id_type_position: idType,
        date_debut: dStart,
        date_fin: dEnd,
        motif: "Saisie / forçage Administrateur",
      }),
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      setPosFeedback(data.detail || `Erreur (${resp.status}).`, true);
      return;
    }
    setPosFeedback("Position enregistrée.");
    await loadAdminData();
  });

  bindImportAgentsCsv();
  bindRoleModal();
  await loadAdminData();
}

document.addEventListener("DOMContentLoaded", initAdminPage);

function bindImportAgentsCsv() {
  const btnImport = document.getElementById("btn-import-csv");
  if (!btnImport) return;

  let fileInput = document.getElementById("admin-csv-file-input");
  if (!fileInput) {
    fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.id = "admin-csv-file-input";
    fileInput.accept = ".csv,text/csv";
    fileInput.className = "hidden";
    document.body.appendChild(fileInput);
  }

  btnImport.addEventListener("click", () => {
    fileInput.value = "";
    fileInput.click();
  });

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files?.[0];
    if (!file) return;

    const formData = new FormData();
    formData.append("file", file);

    btnImport.disabled = true;
    const originalText = btnImport.textContent;
    btnImport.textContent = "Import en cours...";

    try {
      const resp = await fetch(adminApiUrl("/api/admin/agents/import-csv"), {
        method: "POST",
        body: formData,
      });
      const data = await resp.json().catch(() => ({}));

      if (!resp.ok) {
        const msg =
          typeof data.detail === "string"
            ? data.detail
            : data.detail?.message || `Erreur import CSV (${resp.status}).`;
        alert(msg);
        return;
      }

      const created = data.created ?? 0;
      const updated = data.updated ?? 0;
      const errors = Array.isArray(data.errors) ? data.errors : [];

      await loadAdminData();

      if (errors.length) {
        alert(
          `Import terminé : ${created} ajouté(s), ${updated} mis à jour.\nAvertissements (${errors.length}) :\n- ${errors.slice(0, 8).join("\n- ")}`
        );
      } else {
        alert(`Import CSV réussi : ${created} agent(s) ajouté(s), ${updated} mis à jour.`);
      }
    } catch (err) {
      alert(`Erreur réseau pendant l'import CSV : ${err.message}`);
    } finally {
      btnImport.disabled = false;
      btnImport.textContent = originalText;
    }
  });
}