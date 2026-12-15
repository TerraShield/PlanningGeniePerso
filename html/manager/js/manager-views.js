import { apiFetch, escapeHtml, formatDateFr, formatDayShort } from "./manager-utils.js";

function formatRequestMotif(rawMotif) {
  const cleaned = String(rawMotif || "")
    .replace(/^\[\d{2}:\d{2}-\d{2}:\d{2}\]\s*/, "")
    .trim();
  return cleaned || "—";
}

export function getActiveSuppleanceEnCours(state) {
  return state.data?.suppleance_en_cours || state.session?.suppleance_en_cours || null;
}

export function isActingAsSuppleant(state) {
  const sup = getActiveSuppleanceEnCours(state);
  const roleCode = String(
    state.session?.user?.role?.code_role || state.session?.user?.code_role || ""
  ).toUpperCase();
  return Boolean(sup && roleCode === "AGENT");
}

export function canValidateInCurrentContext(state) {
  const sup = getActiveSuppleanceEnCours(state);
  if (!sup || !isActingAsSuppleant(state)) return true;
  return sup.deleguer_validation !== false;
}

export function canEditPlanningInCurrentContext(state) {
  const sup = getActiveSuppleanceEnCours(state);
  if (!sup || !isActingAsSuppleant(state)) return true;
  return sup.deleguer_planning !== false;
}

export function handleAuthOrAccessError(status, state) {
  if (status === 401) {
    window.location.href = "/";
    return true;
  }
  if (status === 403 && isActingAsSuppleant(state)) {
    window.location.href = "/dashboard/agent";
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
    state.activeNav === "replacements";

  let visibleRightCount = 0;

  for (const tile of state.tiles) {
    const el = document.querySelector(`[data-tile-id="${tile.id}"]`);
    if (!el) continue;

    if (tile.zone === "right") {
      rightContainer.appendChild(el);
    } else {
      centerContainer.appendChild(el);
    }

    const showInCurrentNav =
      state.activeNav === "dashboard" ||
      (state.activeNav === "planning" &&
        (tile.id === "team_planning" || tile.id === "bulk_planning_tool")) ||
      (state.activeNav === "requests" && tile.id === "pending_requests") ||
      (state.activeNav === "replacements" && tile.id === "delegation_tool");

    const shouldDisplay = tile.visible && showInCurrentNav;
    el.classList.toggle("hidden", !shouldDisplay);

    if (tile.zone === "right" && shouldDisplay) {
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
    navKey === "replacements"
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

export function renderKpis(kpis) {
  const presentsEl = document.getElementById("kpi-presents");
  const pendingEl = document.getElementById("kpi-pending");
  const suppleanceEl = document.getElementById("kpi-suppleance");

  if (presentsEl) {
    presentsEl.textContent = `${kpis?.presents_aujourd_hui ?? 0} / ${kpis?.total_equipe ?? 0}`;
  }
  if (pendingEl) {
    pendingEl.textContent = String(kpis?.demandes_en_attente ?? 0);
  }
  if (suppleanceEl) {
    const sup = kpis?.suppleance_active;
    suppleanceEl.textContent = sup?.suppleant_nom_complet || "[Aucune suppléance]";
  }
}

export function renderSelects(data, state) {
  const supSelect = document.getElementById("select-suppleant");
  const btnActivateDel = document.getElementById("btn-activate-delegation");
  const isSuppleant = isActingAsSuppleant(state);

  if (supSelect) {
    const prev = supSelect.value;
    supSelect.innerHTML = `<option value="">Suppléant</option>`;
    for (const s of data.suppleants || []) {
      const opt = document.createElement("option");
      opt.value = String(s.id_agent);
      opt.textContent = `${s.prenom || ""} ${s.nom || ""}`.trim();
      supSelect.appendChild(opt);
    }
    if (prev) supSelect.value = prev;
    supSelect.disabled = isSuppleant;
  }

  if (btnActivateDel) {
    btnActivateDel.disabled = isSuppleant;
  }

  const canEditPlanning = canEditPlanningInCurrentContext(state);
  const btnApplyBulk = document.getElementById("btn-apply-bulk");
  if (btnApplyBulk) {
    btnApplyBulk.disabled = !canEditPlanning;
  }

  const types = data.types_positions || [];
  const modalTypeSel = document.getElementById("mgr-modal-type");
  if (modalTypeSel) {
    const prev = modalTypeSel.value;
    modalTypeSel.innerHTML = `<option value="">Choisir un type</option>`;
    for (const tp of types) {
      const opt = document.createElement("option");
      opt.value = tp.code_type;
      opt.textContent = tp.libelle || tp.code_type;
      modalTypeSel.appendChild(opt);
    }
    if (prev) modalTypeSel.value = prev;
  }

  const modalAgentSel = document.getElementById("mgr-modal-agent");
  if (modalAgentSel) {
    modalAgentSel.innerHTML = "";
    for (const m of data.team_members || []) {
      const opt = document.createElement("option");
      opt.value = String(m.id_agent);
      opt.textContent = `${m.prenom || ""} ${m.nom || ""}`.trim();
      modalAgentSel.appendChild(opt);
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
        const typeLabel = activePos.type_libelle || activePos.libelle || activePos.code_type || "";
        const intitule = String(activePos.intitule || "").trim();
        const lieu = String(activePos.emplacement || "").trim();
        const motif = String(activePos.motif || "").trim();

        badge.style.backgroundColor = `${hex}25`;
        badge.style.color = hex;
        badge.style.border = `1px solid ${hex}`;
        badge.textContent = intitule || typeLabel;

        const tooltipParts = [`${typeLabel} (${activePos.date_debut} → ${activePos.date_fin})`];
        if (intitule) tooltipParts.push(`Intitulé : ${intitule}`);
        if (lieu) tooltipParts.push(`Lieu : ${lieu}`);
        if (motif && motif !== intitule) tooltipParts.push(`Motif : ${motif}`);
        td.title = tooltipParts.join("\n");
      } else {
        badge.className += " bg-slate-100 text-slate-500";
        badge.textContent = "—";
        td.title = `Aucune position (${d})`;
      }

      if (canEditPlanning) {
        const openMenu = (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          onSelectContext({ member, dayIso: d, position: activePos });
          if (!ctxMenu) return;
          ctxMenu.style.left = `${Math.min(ev.clientX, window.innerWidth - 220)}px`;
          ctxMenu.style.top = `${Math.min(ev.clientY, window.innerHeight - 130)}px`;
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

export function renderPendingRequests(requests, state, onReload) {
  const tbody = document.getElementById("pending-requests-body");
  tbody.innerHTML = "";

  const canValidate = canValidateInCurrentContext(state);
  const disabledAttr = canValidate ? "" : "disabled";
  const disabledCls = canValidate ? "cursor-pointer" : "opacity-45 cursor-not-allowed";

  if (!requests || !requests.length) {
    tbody.innerHTML = `
      <tr>
        <td colspan="6" class="py-3 px-3 text-slate-500 text-center">Aucune demande en attente.</td>
      </tr>
    `;
    return;
  }

  for (const req of requests) {
    const tr = document.createElement("tr");
    const fullName = `${req.nom || ""}, ${req.prenom || ""}`;
    const datesLabel = req.date_debut === req.date_fin
      ? req.date_debut
      : `${req.date_debut} → ${req.date_fin}`;
    const motifLabel = formatRequestMotif(req.motif);

    tr.innerHTML = `
      <td class="py-2 px-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(fullName)}</td>
      <td class="py-2 px-3 text-slate-700">${escapeHtml(req.type_libelle || req.code_type)}</td>
      <td class="py-2 px-3 text-slate-700 whitespace-nowrap">${escapeHtml(datesLabel)}</td>
      <td class="py-2 px-3 text-slate-700">${escapeHtml(motifLabel)}</td>
      <td class="py-2 px-3">
        <span class="px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-medium">${escapeHtml(req.statut_global)}</span>
      </td>
      <td class="py-2 px-3 whitespace-nowrap space-x-1">
        <button type="button" data-req-id="${req.id_position}" data-action="VALIDER" ${disabledAttr} class="btn-req-action px-2 py-1 rounded bg-emerald-600 hover:bg-emerald-700 text-white font-semibold ${disabledCls}">Valider</button>
        <button type="button" data-req-id="${req.id_position}" data-action="REFUSER" ${disabledAttr} class="btn-req-action px-2 py-1 rounded bg-rose-600 hover:bg-rose-700 text-white font-semibold ${disabledCls}">Refuser</button>
      </td>
    `;
    tbody.appendChild(tr);
  }

  tbody.querySelectorAll(".btn-req-action").forEach((btn) => {
    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      const reqId = Number(btn.dataset.reqId);
      const action = btn.dataset.action;

      const resp = await apiFetch(
        `/api/manager/requests/${reqId}/decision${
          state.currentLogin ? `?as_login=${encodeURIComponent(state.currentLogin)}` : ""
        }`,
        {
          method: "POST",
          body: JSON.stringify({ action }),
        }
      );
      if (handleAuthOrAccessError(resp.status, state)) return;
      if (resp.ok) {
        await onReload();
      }
    });
  });
}