const ADMIN_TABS_PREFS_KEY = "planning_genie_admin_visible_tabs";

const DEFAULT_ADMIN_TILES = [
  { id: "sec-users", label: "Utilisateurs & Rôles", visible: true, zone: "grid", order: 0 },
  { id: "sec-org", label: "Organigramme & Workflows", visible: true, zone: "grid", order: 1 },
  { id: "sec-positions", label: "Positions & Contraintes", visible: true, zone: "grid", order: 2 },
  { id: "sec-cities", label: "Villes & Lieux Autorisés", visible: true, zone: "bottom", order: 3 },
  { id: "sec-audit", label: "Historique & Logs", visible: true, zone: "grid", order: 4 },
];

export function setupAdminTabsAndPreferences({ adminState, escapeHtml, setPrefsFeedback }) {
  function normalizeTilesConfig(rawList) {
    const mapById = new Map();
    if (Array.isArray(rawList)) {
      rawList.forEach((item, idx) => {
        if (item && item.id) {
          const def = DEFAULT_ADMIN_TILES.find((d) => d.id === item.id);
          mapById.set(item.id, {
            id: item.id,
            label: item.label || def?.label || item.id,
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
          zone: id === "sec-cities" ? "bottom" : "grid",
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

  setupAdminTabsAndPreferences();
}
