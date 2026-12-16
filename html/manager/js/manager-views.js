import { escapeHtml, formatDateFr, formatDayShort } from "./manager-utils.js?v=2";

export function getActiveSuppleanceEnCours(state) {
  return state.data?.suppleance_en_cours || state.session?.suppleance_en_cours || null;
}

export function isActingAsSuppleant(state) {
  const sup = getActiveSuppleanceEnCours(state);
  const roleCode = String(
    state.session?.user?.role?.code_role || state.session?.user?.code_role || ""
  ).toUpperCase();
  return Boolean(sup?.delegated && roleCode === "AGENT");
}

export function canValidateInCurrentContext(state) {
  return state.data?.permissions?.validation === true;
}

export function canEditPlanningInCurrentContext(state) {
  return state.data?.permissions?.planning === true;
}

export function handleAuthOrAccessError(status, state) {
  if (status === 401) {
    window.location.href = "/";
    return true;
  }
  return false;
}

export function renderIdentityBanner(state) {
  const identityEl = document.getElementById("manager-identity");
  const u = state.session?.user;
  if (!identityEl || !u) return;

  const fullName = `${u.prenom || ""} ${u.nom || ""}`.trim() || u.login_windows || "Utilisateur";
  const sup = getActiveSuppleanceEnCours(state);

  if (sup && isActingAsSuppleant(state)) {
    const titulaire = sup.titulaire_nom_complet || `Responsable #${sup.id_titulaire}`;
    identityEl.textContent = `${fullName} — Suppléant de ${titulaire} (${formatDateFr(sup.date_debut)} → ${formatDateFr(sup.date_fin)})`;
  } else {
    identityEl.textContent = `${fullName} — ${u.role?.libelle || u.code_role || "Manager"}`;
  }
}

export function applyTilesLayout(state) {
  const centerContainer = document.getElementById("mgr-center-tiles");
  const rightContainer = document.getElementById("mgr-right-tiles");
  const rightCol = document.getElementById("mgr-right-col");
  const mainCol = document.getElementById("mgr-main-col");

  if (!centerContainer || !rightContainer) return;

  const isDashboardView =
    state.activeNav === "dashboard" ||
    state.activeNav === "planning" ||
    state.activeNav === "requests" ||
    state.activeNav === "replacements" ||
    state.activeNav === "rationnaire";

  let visibleRightCount = 0;

  for (const tile of state.tiles) {
    const el = document.querySelector(`[data-tile-id="${tile.id}"]`);
    if (!el) continue;

    // The rationnaire has its own navigation view and must always occupy
    // the main column, regardless of the user's saved tile-zone preference.
    const placeInRightColumn = tile.zone === "right" && state.activeNav !== "rationnaire";
    if (placeInRightColumn) {
      rightContainer.appendChild(el);
    } else {
      centerContainer.appendChild(el);
    }

    const showInCurrentNav =
      state.activeNav === "dashboard" ||
      (state.activeNav === "rationnaire" && tile.id === "rationnaire") ||
      (state.activeNav === "planning" &&
        (tile.id === "team_planning" || tile.id === "bulk_planning_tool")) ||
      (state.activeNav === "requests" && tile.id === "pending_requests") ||
      (state.activeNav === "replacements" && tile.id === "delegation_tool");

    const shouldDisplay = showInCurrentNav &&
      (state.activeNav === "rationnaire" || tile.visible);
    el.classList.toggle("hidden", !shouldDisplay);

    if (placeInRightColumn && shouldDisplay) {
      visibleRightCount += 1;
    }
  }

  if (rightCol && mainCol) {
    const showRightCol = isDashboardView && visibleRightCount > 0;
    rightCol.classList.toggle("hidden", !showRightCol);
    mainCol.classList.toggle("xl:col-span-8", showRightCol);
    mainCol.classList.toggle("xl:col-span-12", !showRightCol);
  }
}

export function renderTilesSettings(state) {
  const listEl = document.getElementById("tiles-config-list");
  if (!listEl) return;

  listEl.innerHTML = state.tiles
    .map(
      (tile, idx) => `
      <div class="p-3 flex flex-wrap items-center justify-between gap-3 bg-white hover:bg-slate-50/70">
        <label class="flex items-center gap-2.5 cursor-pointer flex-1 min-w-[210px]">
          <input
            type="checkbox"
            data-tile-toggle="${tile.id}"
            ${tile.visible ? "checked" : ""}
            class="rounded border-marianne-border text-[#1e3a6e]"
          />
          <span class="font-medium text-slate-800">${escapeHtml(tile.label)}</span>
        </label>

        <div class="flex items-center gap-2">
          <select
            data-tile-zone="${tile.id}"
            class="rounded border border-marianne-border bg-white px-2 py-1 text-xs text-slate-700"
          >
            <option value="center" ${tile.zone === "center" ? "selected" : ""}>Zone centrale</option>
            <option value="right" ${tile.zone === "right" ? "selected" : ""}>Colonne droite (Outils N+1)</option>
          </select>

          <button
            type="button"
            data-tile-move="up"
            data-tile-idx="${idx}"
            ${idx === 0 ? "disabled" : ""}
            title="Monter"
            class="px-2 py-1 rounded border border-marianne-border hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
          >
            ↑
          </button>
          <button
            type="button"
            data-tile-move="down"
            data-tile-idx="${idx}"
            ${idx === state.tiles.length - 1 ? "disabled" : ""}
            title="Descendre"
            class="px-2 py-1 rounded border border-marianne-border hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
          >
            ↓
          </button>
        </div>
      </div>
    `
    )
    .join("");

  listEl.querySelectorAll("[data-tile-toggle]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const id = cb.dataset.tileToggle;
      const t = state.tiles.find((item) => item.id === id);
      if (t) {
        t.visible = cb.checked;
        applyTilesLayout(state);
      }
    });
  });

  listEl.querySelectorAll("[data-tile-zone]").forEach((sel) => {
    sel.addEventListener("change", () => {
      const id = sel.dataset.tileZone;
      const t = state.tiles.find((item) => item.id === id);
      if (t) {
        t.zone = sel.value === "right" ? "right" : "center";
        applyTilesLayout(state);
      }
    });
  });

  listEl.querySelectorAll("[data-tile-move]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.tileIdx);
      const dir = btn.dataset.tileMove;
      const targetIdx = dir === "up" ? idx - 1 : idx + 1;
      if (targetIdx < 0 || targetIdx >= state.tiles.length) return;

      const copy = [...state.tiles];
      const [moved] = copy.splice(idx, 1);
      copy.splice(targetIdx, 0, moved);
      state.tiles = copy;
      renderTilesSettings(state);
      applyTilesLayout(state);
    });
  });
}

export function renderRationnaire(rows = []) {
  const slot = document.getElementById("mgr-rationnaire-slot");
  if (!slot) return;

  const safeRows = Array.isArray(rows) ? rows : [];
  const body = safeRows.length
    ? safeRows.map((row) => {
        const meals = Number(row.repas_prevus || 0);
        const total = Number(row.effectif_total || 0);
        const rate = Number(row.taux_presence || 0);
        return `
          <tr class="border-b border-slate-100 last:border-0">
            <td class="py-2.5 pr-3 font-medium text-slate-800">${escapeHtml(row.jour || "")}</td>
            <td class="py-2.5 pr-3 text-slate-600">${escapeHtml(formatDateFr(row.date || ""))}</td>
            <td class="py-2.5 pr-3 text-slate-700">${total.toLocaleString("fr-FR")}</td>
            <td class="py-2.5 pr-3 text-slate-700">${rate.toLocaleString("fr-FR")} %</td>
            <td class="py-2.5 font-semibold text-slate-800">${meals.toLocaleString("fr-FR")}</td>
          </tr>`;
      }).join("")
    : '<tr><td colspan="5" class="py-4 text-center text-slate-500">Aucune donnée prévisionnelle disponible.</td></tr>';

  slot.innerHTML = `
    <section class="rounded-lg border border-marianne-border bg-white p-4 shadow-xs">
      <div class="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
        <div>
          <h2 class="text-sm font-bold text-marianne-blue">Restauration collective — effectifs prévisionnels S+1</h2>
          <p class="mt-1 text-xs text-slate-500">Prévision du lundi au vendredi, selon les positions de l'équipe et les déclarations « non mangeant ».</p>
        </div>
        <div class="flex gap-2">
          <button type="button" data-manager-rationnaire-export="csv" class="rounded border border-emerald-300 px-2.5 py-1.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-50">Exporter CSV (2 semaines)</button>
          <button type="button" data-manager-rationnaire-export="xlsx" class="rounded bg-emerald-700 px-2.5 py-1.5 text-[11px] font-semibold text-white hover:bg-emerald-800">Exporter XLSX</button>
        </div>
      </div>
      <p id="manager-rationnaire-export-feedback" role="status" class="mb-2 min-h-[1rem] text-[11px]"></p>
      <div class="overflow-x-auto">
        <table class="w-full border-collapse text-left text-xs">
          <thead>
            <tr class="border-b border-slate-200 text-marianne-muted">
              <th class="py-2 pr-3 font-semibold">Jour</th>
              <th class="py-2 pr-3 font-semibold">Date</th>
              <th class="py-2 pr-3 font-semibold">Effectif total</th>
              <th class="py-2 pr-3 font-semibold">Taux estimé</th>
              <th class="py-2 font-semibold">Repas prévus</th>
            </tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>
    </section>`;
}

export function renderTeamList(members) {
  const listEl = document.getElementById("manager-team-list");
  if (!listEl) return;

  if (!members.length) {
    listEl.innerHTML = `<p class="py-3 text-slate-500">Aucun agent rattaché à ce responsable.</p>`;
    return;
  }

  listEl.innerHTML = members
    .map(
      (m) => `
      <div class="py-2.5 flex items-center justify-between gap-2">
        <div>
          <p class="font-semibold text-slate-800">${escapeHtml(`${m.prenom || ""} ${m.nom || ""}`.trim())}</p>
          <p class="text-[11px] text-slate-500">Login : ${escapeHtml(m.login_windows || "—")} • Matricule : ${escapeHtml(m.matricule || "—")}</p>
        </div>
        <span class="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">${escapeHtml(m.code_role || "AGENT")}</span>
      </div>
    `
    )
    .join("");
}

export function switchNav(navKey, state) {
  state.activeNav = navKey;

  document.querySelectorAll(".mgr-nav-btn").forEach((btn) => {
    const isActive = btn.dataset.nav === navKey;
    btn.classList.toggle("bg-[#e8eef7]", isActive);
    btn.classList.toggle("text-[#1e3a6e]", isActive);
    btn.classList.toggle("font-semibold", isActive);
    btn.classList.toggle("border-[#1e3a6e]", isActive);
    btn.classList.toggle("border-transparent", !isActive);
    btn.classList.toggle("text-slate-700", !isActive);
  });

  const centerTiles = document.getElementById("mgr-center-tiles");
  const teamSec = document.getElementById("section-team");
  const settingsSec = document.getElementById("section-settings");

  centerTiles?.classList.add("hidden");
  teamSec?.classList.add("hidden");
  settingsSec?.classList.add("hidden");

  if (
    navKey === "dashboard" ||
    navKey === "planning" ||
    navKey === "requests" ||
    navKey === "replacements" ||
    navKey === "rationnaire"
  ) {
    centerTiles?.classList.remove("hidden");
    applyTilesLayout(state);
  } else if (navKey === "team") {
    teamSec?.classList.remove("hidden");
    const titleEl = document.getElementById("manager-team-title");
    if (titleEl) {
      titleEl.textContent = "Mon équipe";
    }
    renderTeamList(state.data?.team_members || []);
    applyTilesLayout(state);
  } else if (navKey === "settings") {
    settingsSec?.classList.remove("hidden");
    const scopeEl = document.getElementById("manager-scope-info");
    if (scopeEl) {
      const count = (state.data?.team_members || []).length;
      scopeEl.textContent = `Agents rattachés directement à votre responsabilité : ${count}.`;
    }
    renderTilesSettings(state);
    applyTilesLayout(state);
  }
}

export function renderKpis(kpis, data = {}) {
  const presentsEl = document.getElementById("kpi-presents");
  const pendingEl = document.getElementById("kpi-pending");
  const suppleanceEl = document.getElementById("kpi-suppleance");
  if (presentsEl) {
    const presentCount = Number(kpis?.presents_aujourd_hui ?? 0);
    const teamCount = Number(kpis?.total_equipe ?? 0);
    presentsEl.textContent = `${presentCount} / ${teamCount}`;
  }
  if (pendingEl) pendingEl.textContent = String(kpis?.demandes_en_attente ?? 0);
  if (suppleanceEl) {
    const sup = data.suppleance_en_cours;
    suppleanceEl.textContent = sup?.delegated
      ? `Titulaire #${sup.id_titulaire}`
      : "Aucune suppléance en cours";
  }
}

export function renderSelects(data, state) {
  const btnApplyBulk = document.getElementById("btn-apply-bulk");
  if (btnApplyBulk) btnApplyBulk.disabled = !canEditPlanningInCurrentContext(state);
  const types = data.types_positions || [];
  const modalTypeSel = document.getElementById("mgr-modal-type");
  if (modalTypeSel) {
    const previous = modalTypeSel.value;
    modalTypeSel.replaceChildren(new Option("Choisir un type", ""));
    for (const type of types) modalTypeSel.add(new Option(type.libelle || type.code_type, type.code_type));
    if (previous) modalTypeSel.value = previous;
  }
  const modalAgentSel = document.getElementById("mgr-modal-agent");
  if (modalAgentSel) {
    modalAgentSel.replaceChildren();
    for (const member of data.team_members || []) {
      modalAgentSel.add(new Option(`${member.prenom || ""} ${member.nom || ""}`.trim(), String(member.id_agent)));
    }
  }
}

export function renderPlanningTable(data, state, ctxMenu, onSelectContext) {
  const days = data.days || [];
  const members = data.team_members || [];
  const entries = data.planning || [];
  const canEditPlanning = canEditPlanningInCurrentContext(state);

  const rangeLabel = document.getElementById("planning-range-label");
  if (rangeLabel && days.length) {
    rangeLabel.textContent = `${days[0]} → ${days[days.length - 1]}`;
  }

  const headRow = document.getElementById("team-planning-head");
  headRow.innerHTML = `<th class="py-2 px-3 text-left font-semibold min-w-[140px]">Agent</th>`;
  for (const d of days) {
    const th = document.createElement("th");
    th.className = "py-2 px-2 text-center font-semibold border-l border-slate-200 min-w-[78px]";
    th.textContent = formatDayShort(d);
    headRow.appendChild(th);
  }

  const tbody = document.getElementById("team-planning-body");
  tbody.innerHTML = "";

  if (!members.length) {
    tbody.innerHTML = `
      <tr>
        <td colspan="${days.length + 1}" class="py-4 px-3 text-center text-slate-500">
          Aucun agent rattaché à ce responsable.
        </td>
      </tr>
    `;
    return;
  }

  for (const member of members) {
    const tr = document.createElement("tr");
    tr.className = "hover:bg-slate-50/70";

    const nameTd = document.createElement("td");
    nameTd.className = "py-2 px-3 font-medium text-slate-800 whitespace-nowrap";
    nameTd.textContent = `${member.nom || ""}, ${member.prenom || ""}`;
    tr.appendChild(nameTd);

    for (const d of days) {
      const matching = entries.filter(
        (p) => p.id_agent === member.id_agent && p.date_debut <= d && p.date_fin >= d
      );
      const activePos = matching[matching.length - 1] || null;

      const td = document.createElement("td");
      td.className = `py-1.5 px-1.5 border-l border-slate-200 text-center select-none ${
        canEditPlanning ? "cursor-pointer" : "cursor-default opacity-80"
      }`;

      const badge = document.createElement("div");
      badge.className = "h-7 rounded px-1.5 flex items-center justify-center text-[11px] font-medium truncate";

      if (activePos) {
        const hex = activePos.couleur_hex || "#1e3a6e";
        badge.style.backgroundColor = `${hex}25`;
        badge.style.color = hex;
        badge.style.border = `1px solid ${hex}`;
        badge.textContent = activePos.type_libelle || activePos.code_type;
        td.title = `${activePos.type_libelle || activePos.code_type} (${activePos.date_debut} → ${activePos.date_fin})`;
      } else {
        badge.className += " bg-slate-100 text-slate-500";
        badge.textContent = "—";
      }

      if (canEditPlanning) {
        const openMenu = (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          onSelectContext({ member, dayIso: d, position: activePos });
          if (ev.type === "click" && !activePos) {
            ctxMenu?.classList.add("hidden");
            ctxMenu?.querySelector("#ctx-create-position")?.click();
            return;
          }
          if (!ctxMenu) return;
          ctxMenu.querySelector("#ctx-create-position")?.classList.toggle("hidden", Boolean(activePos));
          for (const selector of ["#ctx-edit-position", "#ctx-delete-absence", "#ctx-transfer-mgmt"]) {
            ctxMenu.querySelector(selector)?.classList.toggle("hidden", !activePos);
          }
          ctxMenu.style.left = `${Math.min(ev.clientX, window.innerWidth - 220)}px`;
          ctxMenu.style.top = `${Math.min(ev.clientY, window.innerHeight - 160)}px`;
          ctxMenu.classList.remove("hidden");
        };

        td.addEventListener("contextmenu", openMenu);
        td.addEventListener("click", openMenu);
      }

      td.appendChild(badge);
      tr.appendChild(td);
    }

    tbody.appendChild(tr);
  }
}

export function renderPendingRequests(requests, state, onDecision) {
  const tbody = document.getElementById("pending-requests-body");
  if (!tbody) return;
  tbody.replaceChildren();
  if (!requests?.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.className = "py-3 px-3 text-slate-500 text-center";
    cell.textContent = "Aucune demande en attente.";
    row.append(cell);
    tbody.append(row);
    return;
  }
  for (const request of requests) {
    const row = document.createElement("tr");
    const dates = request.date_debut === request.date_fin ? request.date_debut : `${request.date_debut} → ${request.date_fin}`;
    for (const value of [`${request.nom || ""}, ${request.prenom || ""}`, request.type_libelle || request.code_type || "", dates, request.statut_global || ""]) {
      const cell = document.createElement("td");
      cell.className = "py-2 px-3 text-slate-700";
      cell.textContent = value;
      row.append(cell);
    }
    const actions = document.createElement("td");
    actions.className = "py-2 px-3 whitespace-nowrap space-x-1";
    for (const [action, label, style] of [
      ["VALIDER", "Valider", "bg-emerald-600 hover:bg-emerald-700"],
      ["REFUSER", "Refuser", "bg-rose-600 hover:bg-rose-700"],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.className = `px-2 py-1 rounded text-white font-semibold ${style}`;
      button.disabled = !canValidateInCurrentContext(state);
      button.addEventListener("click", () => onDecision(request.id_position, action));
      actions.append(button);
    }
    row.append(actions);
    tbody.append(row);
  }
}
