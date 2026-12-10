export const TILE_CATALOG = [
  { key: "planning", label: "Tile Planning (Calendrier complet)", defaultZone: "main", defaultOrder: 0 },
  { key: "demandes", label: "Tile Mes Demandes d'Absence", defaultZone: "main", defaultOrder: 1 },
  { key: "situation", label: "Tile Ma Situation Administrative", defaultZone: "main", defaultOrder: 2 },
  { key: "affectation", label: "Tile Affectation & Identité", defaultZone: "aside", defaultOrder: 0 }
];

export class TileManager {
  constructor(loginKey) {
    this.loginKey = loginKey || "default";
    this.storageKey = `planning_genie_tiles_v2_${this.loginKey}`;
  }

  setLoginKey(newLoginKey) {
    if (!newLoginKey || newLoginKey === this.loginKey) return;
    const oldKey = this.storageKey;
    this.loginKey = newLoginKey;
    this.storageKey = `planning_genie_tiles_v2_${this.loginKey}`;

    // Migre d'éventuelles préférences enregistrées sous l'ancienne clé vers la clé définitive
    if (!localStorage.getItem(this.storageKey) && localStorage.getItem(oldKey)) {
      localStorage.setItem(this.storageKey, localStorage.getItem(oldKey));
    }
  }

  getDefaultConfig() {
    const cfg = {};
    for (const item of TILE_CATALOG) {
      cfg[item.key] = {
        visible: true,
        zone: item.defaultZone,
        order: item.defaultOrder
      };
    }
    return cfg;
  }

  getConfig() {
    const defaults = this.getDefaultConfig();
    try {
      const saved = JSON.parse(localStorage.getItem(this.storageKey) || "null");
      if (!saved) return defaults;
      const merged = { ...defaults };
      for (const key of Object.keys(defaults)) {
        if (saved[key]) {
          merged[key] = { ...defaults[key], ...saved[key] };
        }
      }
      return merged;
    } catch {
      return defaults;
    }
  }

  saveConfig(cfg) {
    localStorage.setItem(this.storageKey, JSON.stringify(cfg));
    this.applyLayout();
  }

  resetAll() {
    this.saveConfig(this.getDefaultConfig());
  }

  moveTile(key, delta) {
    const cfg = this.getConfig();
    const zone = cfg[key]?.zone || "main";
    const sameZone = Object.entries(cfg)
      .filter(([, v]) => v.visible !== false && v.zone === zone)
      .sort((a, b) => a[1].order - b[1].order);

    const idx = sameZone.findIndex(([k]) => k === key);
    const targetIdx = idx + delta;
    if (idx < 0 || targetIdx < 0 || targetIdx >= sameZone.length) return;

    const currentOrder = sameZone[idx][1].order;
    const targetOrder = sameZone[targetIdx][1].order;
    cfg[sameZone[idx][0]].order = targetOrder;
    cfg[sameZone[targetIdx][0]].order = currentOrder;

    this.saveConfig(cfg);
  }

  applyLayout() {
    const cfg = this.getConfig();
    const mainZone = document.getElementById("tiles-zone-main");
    const asideZone = document.getElementById("tiles-zone-aside");
    const pool = document.getElementById("tiles-source-pool");
    if (!mainZone || !asideZone || !pool) return;

    const entries = Object.entries(cfg).sort((a, b) => a[1].order - b[1].order);
    for (const [key, itemCfg] of entries) {
      const tileEl = document.querySelector(`.dashboard-tile[data-tile="${key}"]`);
      if (!tileEl) continue;

      if (itemCfg.visible === false) {
        tileEl.classList.add("hidden");
        pool.appendChild(tileEl);
      } else {
        tileEl.classList.remove("hidden");
        if (itemCfg.zone === "aside") {
          asideZone.appendChild(tileEl);
        } else {
          mainZone.appendChild(tileEl);
        }
      }
    }
  }

  renderSettings(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    const cfg = this.getConfig();
    container.innerHTML = "";

    const orderedKeys = Object.keys(cfg).sort((a, b) => cfg[a].order - cfg[b].order);

    for (const key of orderedKeys) {
      const meta = TILE_CATALOG.find((t) => t.key === key);
      const itemCfg = cfg[key];
      if (!meta || !itemCfg) continue;

      const row = document.createElement("div");
      row.className = "py-3 flex flex-wrap items-center justify-between gap-3";
      row.innerHTML = `
        <label class="flex items-center gap-2.5 cursor-pointer">
          <input
            type="checkbox"
            ${itemCfg.visible !== false ? "checked" : ""}
            class="tile-vis-check h-4 w-4 rounded border-slate-300 text-marianne-blue"
          />
          <span class="text-sm font-medium">${meta.label}</span>
        </label>

        <div class="flex items-center gap-2 text-xs">
          <select class="tile-zone-select rounded border border-marianne-border px-2 py-1 bg-white">
            <option value="main" ${itemCfg.zone === "main" ? "selected" : ""}>Zone principale</option>
            <option value="aside" ${itemCfg.zone === "aside" ? "selected" : ""}>Colonne latérale</option>
          </select>
          <button type="button" data-move="-1" class="tile-move-btn px-2 py-1 border border-marianne-border rounded hover:bg-slate-100" title="Monter">↑</button>
          <button type="button" data-move="1" class="tile-move-btn px-2 py-1 border border-marianne-border rounded hover:bg-slate-100" title="Descendre">↓</button>
        </div>
      `;

      row.querySelector(".tile-vis-check").addEventListener("change", (e) => {
        const updated = this.getConfig();
        updated[key].visible = e.target.checked;
        this.saveConfig(updated);
        this.renderSettings(containerId);
      });

      row.querySelector(".tile-zone-select").addEventListener("change", (e) => {
        const updated = this.getConfig();
        updated[key].zone = e.target.value;
        updated[key].order = Date.now();
        this.saveConfig(updated);
        this.renderSettings(containerId);
      });

      row.querySelectorAll(".tile-move-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          this.moveTile(key, Number(btn.dataset.move));
          this.renderSettings(containerId);
        });
      });

      container.appendChild(row);
    }
  }
}