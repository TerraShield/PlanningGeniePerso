export function formatDateFr(isoOrDateStr) {
  if (!isoOrDateStr) return "";
  const match = String(isoOrDateStr)
    .trim()
    .match(/^(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}:\d{2}))?/);
  if (!match) return String(isoOrDateStr);
  const [, year, month, day, time] = match;
  return time ? `${day}/${month}/${year} ${time}` : `${day}/${month}/${year}`;
}

function formatHalfDayLabel(code) {
  const norm = String(code || "").trim().toUpperCase();
  if (norm === "MATIN") return "Matin";
  if (norm === "APRES_MIDI" || norm === "APRES-MIDI") return "Après-midi";
  return "";
}

export class MonthCalendarView {
  constructor(apiClient, options = {}) {
    this.apiClient = apiClient;
    this.typesPositions = [];
    this.onPlanningUpdated =
      typeof options.onPlanningUpdated === "function" ? options.onPlanningUpdated : null;
    this.activeDropdown = null;
    this._outsideClickHandler = null;
    this._keydownHandler = null;
  }

  setTypesPositions(typesPositions) {
    this.typesPositions = Array.isArray(typesPositions) ? typesPositions : [];
  }

  removeLogoutNavItems() {
    document
      .querySelectorAll('[data-action="logout"], [data-tab="logout"], #logout-btn, .logout-btn')
      .forEach((el) => el.remove());

    document.querySelectorAll("nav a, nav button, aside a, aside button").forEach((el) => {
      const txt = (el.textContent || "").trim().toLowerCase();
      if (txt === "deconnexion" || txt === "déconnexion") {
        el.remove();
      }
    });
  }

  isHiddenType(tp) {
    const raw = `${tp?.code_type || ""} ${tp?.categorie || ""} ${tp?.libelle || ""}`
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");

    return raw.includes("A REVOIR") || raw.includes("A_REVOIR");
  }

  isExcludedStatus(statusRaw) {
    const status = String(statusRaw || "")
      .trim()
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");

    if (!status) return false;
    if (["REFUSE", "REFUSEE", "ANNULE", "ANNULEE"].includes(status)) return true;
    return status.includes("A REVOIR") || status.includes("A_REVOIR");
  }

  isAbsencePosition(pos) {
    const raw = `${pos?.code_type || ""} ${pos?.categorie || ""} ${pos?.type_libelle || ""} ${pos?.libelle || ""}`
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");

    return raw.includes("ABS");
  }

  isExceptionalType(item) {
    const rawType = `${item?.code_type || ""} ${item?.categorie || ""} ${item?.type_libelle || ""} ${item?.libelle || ""}`
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
    return rawType.includes("EXCEP");
  }

  isValidatedExceptional(pos) {
    if (!this.isExceptionalType(pos)) {
      return true;
    }

    const status = String(pos?.statut_global || "")
      .trim()
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");

    return status === "VALIDE" || status === "VALIDEE";
  }

  computeTemporalStatus(dateDebutStr, dateFinStr) {
    const now = new Date();
    const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
      now.getDate()
    ).padStart(2, "0")}`;

    const start = String(dateDebutStr || "").slice(0, 10);
    const end = String(dateFinStr || start || "").slice(0, 10);

    if (end && end < todayIso) {
      return "PASSÉ";
    }
    if (start && start > todayIso) {
      return "FUTUR";
    }
    return "EN COURS";
  }

  getSelectableTypes() {
    const baseTypes = Array.isArray(this.typesPositions) ? [...this.typesPositions] : [];
    const requiredTypes = [
      { code_type: "PRESENT", libelle: "Présent au poste", couleur_hex: "#16a34a" },
      { code_type: "MISSION", libelle: "Mission extérieure", couleur_hex: "#2563eb" },
      { code_type: "STAGE", libelle: "Stage", couleur_hex: "#0891b2" },
      { code_type: "CONGE", libelle: "Congé", couleur_hex: "#d97706" },
      { code_type: "ABSENCE", libelle: "Absence", couleur_hex: "#dc2626" },
    ];

    for (const reqType of requiredTypes) {
      const exists = baseTypes.some(
        (t) => String(t?.code_type || "").trim().toUpperCase() === reqType.code_type
      );
      if (!exists) {
        baseTypes.push(reqType);
      }
    }

    return baseTypes.filter((tp) => !this.isHiddenType(tp));
  }

  normalizeInitialMotif(rawMotif) {
    const trimmed = String(rawMotif || "").trim();
    if (!trimmed) return "";
    if (/^Position\s+/i.test(trimmed)) return "";
    if (/^Affectation initiale\s*\(/i.test(trimmed)) return "";
    if (/^\[\d{2}:\d{2}-\d{2}:\d{2}\]$/.test(trimmed)) return "";
    return trimmed;
  }

  extractSlotFromMotif(rawMotif) {
    const match = String(rawMotif || "").match(/\[(\d{2}:\d{2}-\d{2}:\d{2})\]/);
    return match ? match[1] : "";
  }

  positionCoversHalfDay(pos, dayIso, halfDay) {
    const start = String(pos?.date_debut || "").slice(0, 10);
    const end = String(pos?.date_fin || start).slice(0, 10);
    if (!start || dayIso < start || dayIso > end) return false;

    const halfStart = String(pos?.demi_journee_debut || "MATIN").toUpperCase();
    const halfEnd = String(pos?.demi_journee_fin || "APRES_MIDI").toUpperCase();

    if (dayIso === start && halfDay === "MATIN" && halfStart === "APRES_MIDI") {
      return false;
    }
    if (dayIso === end && halfDay === "APRES_MIDI" && halfEnd === "MATIN") {
      return false;
    }
    return true;
  }

  computeHalfDaysCount(dateDebut, halfStart, dateFin, halfEnd) {
    if (!dateDebut || !dateFin || dateFin < dateDebut) return 0;
    const d1 = new Date(`${dateDebut}T00:00:00`);
    const d2 = new Date(`${dateFin}T00:00:00`);
    const diffDays = Math.round((d2 - d1) / 86400000);
    let slots = (diffDays + 1) * 2;
    if (halfStart === "APRES_MIDI") slots -= 1;
    if (halfEnd === "MATIN") slots -= 1;
    return Math.max(0, slots * 0.5);
  }

  closePlanningDropdown() {
    if (this.activeDropdown) {
      this.activeDropdown.remove();
      this.activeDropdown = null;
    }
    if (this._outsideClickHandler) {
      document.removeEventListener("mousedown", this._outsideClickHandler);
      this._outsideClickHandler = null;
    }
    if (this._keydownHandler) {
      document.removeEventListener("keydown", this._keydownHandler);
      this._keydownHandler = null;
    }
  }

  openPlanningModal({ dayIso, halfDay = null, position = null, anchorEl = null }) {
    this.closePlanningDropdown();

    const isEdit = Boolean(position && position.id_position);
    const availableTypes = this.getSelectableTypes();
    const targetCode = String(
      position?.code_type || availableTypes[0]?.code_type || "PRESENT"
    ).toUpperCase();

    const typeOptions = [...availableTypes];
    if (!typeOptions.some((o) => String(o.code_type).toUpperCase() === targetCode)) {
      typeOptions.push({
        code_type: targetCode,
        libelle: position?.libelle || position?.type_libelle || targetCode,
      });
    }

    const now = new Date();
    const fallbackDay = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(
      now.getDate()
    ).padStart(2, "0")}`;

    const startVal = position?.date_debut || dayIso || fallbackDay;
    const endVal = position?.date_fin || dayIso || fallbackDay;
    const halfStartVal = isEdit
      ? String(position?.demi_journee_debut || "MATIN").toUpperCase()
      : halfDay || "MATIN";
    const halfEndVal = isEdit
      ? String(position?.demi_journee_fin || "APRES_MIDI").toUpperCase()
      : halfDay || "APRES_MIDI";
    const intituleVal = position?.intitule || "";
    const empVal = position?.emplacement || "";
    const motifVal = isEdit ? this.normalizeInitialMotif(position?.motif) : "";

    const refDateIso = dayIso || position?.date_debut || "";
    const halfSuffix = halfDay ? ` · ${formatHalfDayLabel(halfDay)}` : "";
    const headerTitle = isEdit
      ? `Modifier (${formatDateFr(refDateIso)}${halfSuffix})`
      : `Position (${formatDateFr(dayIso || "")}${halfSuffix})`;

    const escapeHtml = (str) =>
      String(str ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;");

    const dropdown = document.createElement("div");
    dropdown.id = "agent-planning-dropdown";
    dropdown.className =
      "fixed z-50 w-80 rounded-lg border border-marianne-border bg-white shadow-xl p-3 text-xs text-slate-900";

    dropdown.innerHTML = `
      <div class="flex items-center justify-between gap-2 pb-2 mb-2 border-b border-slate-200">
        <span class="font-semibold text-slate-900 truncate">${escapeHtml(headerTitle)}</span>
        <button type="button" data-dd-close class="text-slate-400 hover:text-slate-700 text-base leading-none px-1 cursor-pointer" title="Fermer">×</button>
      </div>

      <div data-dd-feedback class="hidden mb-2 rounded border px-2.5 py-1.5 text-[11px]"></div>

      <form data-dd-form class="space-y-2">
        <div>
          <label class="block text-[11px] font-medium text-slate-700 mb-0.5">Type de position</label>
          <select data-dd-type class="w-full rounded border border-marianne-border bg-white px-2 py-1.5 text-xs focus:border-marianne-blue focus:outline-none">
            ${typeOptions
              .map(
                (tp) =>
                  `<option value="${escapeHtml(tp.code_type)}" ${
                    String(tp.code_type).toUpperCase() === targetCode ? "selected" : ""
                  }>${escapeHtml(tp.libelle || tp.code_type)}</option>`
              )
              .join("")}
          </select>
        </div>

        <div class="grid grid-cols-2 gap-1.5">
          <div>
            <label class="block text-[11px] font-medium text-slate-700 mb-0.5">Du</label>
            <input type="date" data-dd-start value="${escapeHtml(startVal)}" required class="w-full rounded border border-marianne-border px-2 py-1 text-xs focus:border-marianne-blue focus:outline-none" />
            <select data-dd-half-start class="mt-1 w-full rounded border border-marianne-border bg-white px-2 py-1 text-xs focus:border-marianne-blue focus:outline-none">
              <option value="MATIN" ${halfStartVal === "MATIN" ? "selected" : ""}>Matin</option>
              <option value="APRES_MIDI" ${halfStartVal === "APRES_MIDI" ? "selected" : ""}>Après-midi</option>
            </select>
          </div>
          <div>
            <label class="block text-[11px] font-medium text-slate-700 mb-0.5">Au</label>
            <input type="date" data-dd-end value="${escapeHtml(endVal)}" required class="w-full rounded border border-marianne-border px-2 py-1 text-xs focus:border-marianne-blue focus:outline-none" />
            <select data-dd-half-end class="mt-1 w-full rounded border border-marianne-border bg-white px-2 py-1 text-xs focus:border-marianne-blue focus:outline-none">
              <option value="MATIN" ${halfEndVal === "MATIN" ? "selected" : ""}>Matin</option>
              <option value="APRES_MIDI" ${halfEndVal === "APRES_MIDI" ? "selected" : ""}>Après-midi</option>
            </select>
          </div>
        </div>

        <div>
          <label class="block text-[11px] font-medium text-slate-700 mb-0.5">Motif <span class="text-red-600">*</span></label>
          <input type="text" data-dd-motif value="${escapeHtml(motifVal)}" placeholder="Précisez le motif..." required class="w-full rounded border border-marianne-border px-2 py-1.5 text-xs focus:border-marianne-blue focus:outline-none" />
        </div>

        <details class="text-[11px] text-slate-600" ${intituleVal || empVal ? "open" : ""}>
          <summary class="cursor-pointer select-none text-marianne-blue hover:underline">Options (intitulé, lieu)</summary>
          <div class="mt-1.5 space-y-1.5">
            <input type="text" data-dd-intitule value="${escapeHtml(intituleVal)}" placeholder="Intitulé (optionnel)" class="w-full rounded border border-marianne-border px-2 py-1 text-xs text-slate-900 focus:border-marianne-blue focus:outline-none" />
            <input type="text" data-dd-emp value="${escapeHtml(empVal)}" placeholder="Emplacement / Lieu (optionnel)" class="w-full rounded border border-marianne-border px-2 py-1 text-xs text-slate-900 focus:border-marianne-blue focus:outline-none" />
          </div>
        </details>

        <div class="flex items-center justify-between gap-2 pt-2 border-t border-slate-200">
          ${
            isEdit
              ? `<button type="button" data-dd-delete class="px-2.5 py-1 rounded border border-red-300 bg-red-50 text-red-700 hover:bg-red-100 font-medium cursor-pointer">Supprimer</button>`
              : `<span></span>`
          }
          <div class="flex items-center gap-1.5">
            <button type="button" data-dd-cancel class="px-2.5 py-1 rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 cursor-pointer">Annuler</button>
            <button type="submit" class="px-3 py-1 rounded bg-marianne-blue text-white font-semibold hover:opacity-95 cursor-pointer">Enregistrer</button>
          </div>
        </div>
      </form>
    `;

    document.body.appendChild(dropdown);
    this.activeDropdown = dropdown;

    const ddRect = dropdown.getBoundingClientRect();
    const margin = 8;
    let left = (window.innerWidth - ddRect.width) / 2;
    let top = (window.innerHeight - ddRect.height) / 2;

    if (anchorEl && typeof anchorEl.getBoundingClientRect === "function") {
      const rect = anchorEl.getBoundingClientRect();
      left = rect.left;
      top = rect.bottom + 6;

      if (left + ddRect.width > window.innerWidth - margin) {
        left = window.innerWidth - ddRect.width - margin;
      }
      if (left < margin) left = margin;

      if (top + ddRect.height > window.innerHeight - margin) {
        top = Math.max(margin, rect.top - ddRect.height - 6);
      }
    }

    dropdown.style.left = `${Math.round(left)}px`;
    dropdown.style.top = `${Math.round(top)}px`;

    const feedbackEl = dropdown.querySelector("[data-dd-feedback]");
    const showDdError = (msg) => {
      if (!feedbackEl) return;
      feedbackEl.className =
        "mb-2 rounded border px-2.5 py-1.5 text-[11px] bg-red-50 border-red-300 text-red-800";
      feedbackEl.textContent = msg;
      feedbackEl.classList.remove("hidden");
    };

    dropdown.querySelector("[data-dd-close]")?.addEventListener("click", () => this.closePlanningDropdown());
    dropdown.querySelector("[data-dd-cancel]")?.addEventListener("click", () => this.closePlanningDropdown());

    dropdown.querySelector("[data-dd-delete]")?.addEventListener("click", async () => {
      if (!isEdit) return;
      try {
        const { ok, status, data } = await this.apiClient.deletePlanningPosition(position.id_position);
        if (!ok) {
          showDdError(data?.detail || `Erreur (${status}) lors de la suppression.`);
          return;
        }
        this.closePlanningDropdown();
        if (this.onPlanningUpdated) await this.onPlanningUpdated();
      } catch (err) {
        showDdError(`Erreur réseau : ${err.message}`);
      }
    });

    dropdown.querySelector("[data-dd-form]")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const codeType = (dropdown.querySelector("[data-dd-type]")?.value || "PRESENT").toUpperCase();
      const dateDebut = dropdown.querySelector("[data-dd-start]")?.value || "";
      const dateFin = dropdown.querySelector("[data-dd-end]")?.value || "";
      const demiJourneeDebut = (dropdown.querySelector("[data-dd-half-start]")?.value || "MATIN").toUpperCase();
      const demiJourneeFin = (dropdown.querySelector("[data-dd-half-end]")?.value || "APRES_MIDI").toUpperCase();
      const intitule = (dropdown.querySelector("[data-dd-intitule]")?.value || "").trim();
      const emplacement = (dropdown.querySelector("[data-dd-emp]")?.value || "").trim();
      const motifInput = dropdown.querySelector("[data-dd-motif]");
      const motif = (motifInput?.value || "").trim();

      if (!dateDebut || !dateFin || dateFin < dateDebut) {
        showDdError("La date de fin doit être postérieure ou égale à la date de début.");
        return;
      }

      if (dateDebut === dateFin && demiJourneeDebut === "APRES_MIDI" && demiJourneeFin === "MATIN") {
        showDdError("Sur une même journée, la fin ne peut pas être le matin si le début est l'après-midi.");
        return;
      }

      if (!motif) {
        showDdError("Le motif est obligatoire.");
        motifInput?.focus();
        return;
      }

      const dureeJours = this.computeHalfDaysCount(
        dateDebut,
        demiJourneeDebut,
        dateFin,
        demiJourneeFin
      );

      const body = {
        code_type: codeType,
        date_debut: dateDebut,
        date_fin: dateFin,
        demi_journee_debut: demiJourneeDebut,
        demi_journee_fin: demiJourneeFin,
        duree_heures: dureeJours,
        intitule: intitule || null,
        emplacement: emplacement || null,
        motif,
      };

      try {
        const { ok, status, data } = isEdit
          ? await this.apiClient.updatePlanningPosition(position.id_position, body)
          : await this.apiClient.createPlanningPosition(body);

        if (!ok) {
          showDdError(
            typeof data?.detail === "string"
              ? data.detail
              : `Erreur (${status}) lors de l'enregistrement.`
          );
          return;
        }

        this.closePlanningDropdown();
        if (this.onPlanningUpdated) {
          await this.onPlanningUpdated();
        }
      } catch (err) {
        showDdError(`Erreur réseau : ${err.message}`);
      }
    });

    setTimeout(() => {
      this._outsideClickHandler = (e) => {
        if (this.activeDropdown && !this.activeDropdown.contains(e.target)) {
          this.closePlanningDropdown();
        }
      };
      this._keydownHandler = (e) => {
        if (e.key === "Escape") {
          this.closePlanningDropdown();
        }
      };
      document.addEventListener("mousedown", this._outsideClickHandler);
      document.addEventListener("keydown", this._keydownHandler);
    }, 0);
  }

  renderAllLegends(typesPositions) {
    this.removeLogoutNavItems();
    this.setTypesPositions(typesPositions);

    const containers = [
      document.getElementById("planning-legend"),
      ...document.querySelectorAll(".tile-planning-legend"),
    ].filter(Boolean);

    const filteredTypes = (typesPositions || []).filter((tp) => !this.isHiddenType(tp));

    for (const legend of containers) {
      legend.innerHTML = "";
      for (const tp of filteredTypes) {
        const badge = document.createElement("span");
        badge.className = "inline-flex items-center gap-1.5";
        badge.innerHTML = `<span class="w-3 h-3 rounded-sm inline-block" style="background:${tp.couleur_hex}"></span>${tp.libelle}`;
        legend.appendChild(badge);
      }
    }
  }

  renderAllCalendars(yearMonth, planning) {
    this.closePlanningDropdown();
    this.removeLogoutNavItems();

    const [y, m] = yearMonth.split("-").map(Number);
    const firstDay = new Date(y, m - 1, 1);
    const lastDay = new Date(y, m, 0);
    const startOffset = (firstDay.getDay() + 6) % 7;
    const labelText = firstDay.toLocaleDateString("fr-FR", { month: "long", year: "numeric" });

    const escapeHtml = (str) =>
      String(str ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;");

    const visiblePlanning = (planning || []).filter((p) => {
      if (this.isHiddenType(p)) return false;
      if (this.isExcludedStatus(p?.statut_global)) return false;
      return this.isValidatedExceptional(p);
    });

    const labels = [
      document.getElementById("current-month-label"),
      ...document.querySelectorAll(".tile-month-label"),
    ].filter(Boolean);

    for (const labelEl of labels) {
      labelEl.textContent = labelText;
    }

    const grids = [
      document.getElementById("calendar-grid"),
      ...document.querySelectorAll(".tile-calendar-grid"),
    ].filter(Boolean);

    const buildTooltip = (pos, halfLabel, excepList = []) => {
      const parts = [];
      if (pos) {
        const intitule = (pos.intitule || "").trim();
        const lieu = (pos.emplacement || "").trim();
        const posLabel = pos.libelle || pos.code_type || "";
        const motif = this.normalizeInitialMotif(pos.motif);
        parts.push(`${halfLabel} — ${posLabel}`);
        if (intitule) parts.push(`Intitulé : ${intitule}`);
        if (lieu) parts.push(`Lieu : ${lieu}`);
        if (motif) parts.push(`Motif : ${motif}`);
      } else {
        parts.push(`${halfLabel} : Cliquer pour définir une position`);
      }

      for (const ex of excepList) {
        const exLabel = (ex.intitule || "").trim() || ex.libelle || ex.type_libelle || "Abs. excep.";
        const slot = this.extractSlotFromMotif(ex.motif);
        const exMotif = this.normalizeInitialMotif(ex.motif);
        parts.push(`Absence excep. : ${exLabel}${slot ? ` [${slot}]` : ""}${exMotif ? ` — ${exMotif}` : ""}`);
      }

      parts.push("(Cliquer pour modifier)");
      return parts.join(" • ");
    };

    const getExcepBadgeHtml = (excepList) => {
      if (!excepList.length) return "";
      return excepList
        .map((ex) => {
          const slot = this.extractSlotFromMotif(ex.motif);
          const text = slot ? `Excep ${slot}` : "Abs. excep.";
          const color = ex.couleur_hex || "#e11d48";
          return `
            <span
              data-excep-id="${escapeHtml(ex.id_position ?? "")}"
              class="inline-flex items-center px-1 rounded text-[8px] font-semibold leading-tight shrink-0 border cursor-pointer hover:brightness-95"
              style="background-color: ${color}26; border-color: ${color}; color: ${color};"
            >
              ${escapeHtml(text)}
            </span>
          `;
        })
        .join("");
    };

    const attachExcepBadgeListeners = (containerEl, dayIso, halfDay, excepList) => {
      if (!excepList.length) return;
      containerEl.querySelectorAll("[data-excep-id]").forEach((badgeEl) => {
        badgeEl.addEventListener("click", (ev) => {
          ev.stopPropagation();
          const exId = badgeEl.getAttribute("data-excep-id");
          const targetEx =
            excepList.find((item) => String(item.id_position ?? "") === String(exId)) ||
            excepList[excepList.length - 1];
          this.openPlanningModal({
            dayIso,
            halfDay,
            position: targetEx,
            anchorEl: badgeEl,
          });
        });
      });
    };

    for (const grid of grids) {
      grid.innerHTML = "";

      for (let i = 0; i < startOffset; i++) {
        const empty = document.createElement("div");
        empty.className = "h-16 bg-slate-50 rounded border border-slate-100";
        grid.appendChild(empty);
      }

      for (let day = 1; day <= lastDay.getDate(); day++) {
        const iso = `${y}-${String(m).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

        const matinNormal = visiblePlanning.filter(
          (p) => !this.isExceptionalType(p) && this.positionCoversHalfDay(p, iso, "MATIN")
        );
        const apremNormal = visiblePlanning.filter(
          (p) => !this.isExceptionalType(p) && this.positionCoversHalfDay(p, iso, "APRES_MIDI")
        );

        const matinExcep = visiblePlanning.filter(
          (p) => this.isExceptionalType(p) && this.positionCoversHalfDay(p, iso, "MATIN")
        );
        const apremExcep = visiblePlanning.filter(
          (p) => this.isExceptionalType(p) && this.positionCoversHalfDay(p, iso, "APRES_MIDI")
        );

        const matinPos = matinNormal[matinNormal.length - 1] || null;
        const apremPos = apremNormal[apremNormal.length - 1] || null;

        const allDayExcep = [];
        for (const ex of [...matinExcep, ...apremExcep]) {
          if (!allDayExcep.some((item) => item.id_position && item.id_position === ex.id_position)) {
            allDayExcep.push(ex);
          }
        }

        const cell = document.createElement("div");
        cell.className =
          "h-16 rounded border border-marianne-border bg-white overflow-hidden flex flex-col";

        const isSameFullDayPos =
          matinPos &&
          apremPos &&
          matinPos.id_position &&
          matinPos.id_position === apremPos.id_position;

        if (isSameFullDayPos) {
          const displayLabel =
            (matinPos.intitule || "").trim() || matinPos.libelle || matinPos.code_type || "";
          cell.classList.add(
            "p-1.5",
            "justify-between",
            "cursor-pointer",
            "hover:ring-2",
            "hover:ring-marianne-blue/30",
            "transition"
          );
          cell.style.backgroundColor = `${matinPos.couleur_hex}20`;
          cell.style.borderColor = matinPos.couleur_hex;
          cell.title = buildTooltip(matinPos, "Journée", allDayExcep);
          cell.innerHTML = `
            <div class="flex items-center justify-between gap-1 min-w-0">
              <span class="font-semibold text-xs shrink-0">${day}</span>
              <div class="flex items-center gap-0.5 min-w-0 overflow-hidden">
                ${getExcepBadgeHtml(allDayExcep)}
              </div>
            </div>
            <span class="truncate text-[10px]" style="color: ${matinPos.couleur_hex}">
              ${escapeHtml(displayLabel)}
            </span>
          `;
          attachExcepBadgeListeners(cell, iso, null, allDayExcep);
          cell.addEventListener("click", (ev) => {
            ev.stopPropagation();
            this.openPlanningModal({ dayIso: iso, position: matinPos, anchorEl: cell });
          });
        } else {
          const matinSlot = document.createElement("div");
          matinSlot.className =
            "flex-1 px-1.5 py-0.5 flex items-center justify-between gap-1 border-b border-slate-200/80 cursor-pointer hover:brightness-95 transition min-w-0";
          matinSlot.title = buildTooltip(matinPos, "Matin", matinExcep);

          if (matinPos) {
            const label =
              (matinPos.intitule || "").trim() || matinPos.libelle || matinPos.code_type || "";
            matinSlot.style.backgroundColor = `${matinPos.couleur_hex}22`;
            matinSlot.innerHTML = `
              <div class="flex items-center gap-1 min-w-0 overflow-hidden">
                <span class="font-semibold text-[11px] shrink-0">${day}</span>
                <span class="truncate text-[9px] font-medium" style="color: ${matinPos.couleur_hex}">
                  AM · ${escapeHtml(label)}
                </span>
              </div>
              <div class="flex items-center gap-0.5 shrink-0">
                ${getExcepBadgeHtml(matinExcep)}
              </div>
            `;
          } else {
            matinSlot.innerHTML = `
              <div class="flex items-center gap-1 min-w-0 overflow-hidden">
                <span class="font-semibold text-[11px] shrink-0">${day}</span>
                <span class="text-[9px] text-slate-400 truncate">Matin</span>
              </div>
              <div class="flex items-center gap-0.5 shrink-0">
                ${getExcepBadgeHtml(matinExcep)}
              </div>
            `;
          }
          attachExcepBadgeListeners(matinSlot, iso, "MATIN", matinExcep);
          matinSlot.addEventListener("click", (ev) => {
            ev.stopPropagation();
            this.openPlanningModal({
              dayIso: iso,
              halfDay: "MATIN",
              position: matinPos,
              anchorEl: matinSlot,
            });
          });

          const apremSlot = document.createElement("div");
          apremSlot.className =
            "flex-1 px-1.5 py-0.5 flex items-center justify-between gap-1 cursor-pointer hover:brightness-95 transition min-w-0";
          apremSlot.title = buildTooltip(apremPos, "Après-midi", apremExcep);

          if (apremPos) {
            const label =
              (apremPos.intitule || "").trim() || apremPos.libelle || apremPos.code_type || "";
            apremSlot.style.backgroundColor = `${apremPos.couleur_hex}22`;
            apremSlot.innerHTML = `
              <div class="flex items-center gap-0.5 min-w-0 overflow-hidden">
                ${getExcepBadgeHtml(apremExcep)}
              </div>
              <span class="truncate text-[9px] font-medium text-right" style="color: ${apremPos.couleur_hex}">
                PM · ${escapeHtml(label)}
              </span>
            `;
          } else {
            apremSlot.innerHTML = `
              <div class="flex items-center gap-0.5 min-w-0 overflow-hidden">
                ${getExcepBadgeHtml(apremExcep)}
              </div>
              <span class="text-[9px] text-slate-400 shrink-0">Après-midi</span>
            `;
          }
          attachExcepBadgeListeners(apremSlot, iso, "APRES_MIDI", apremExcep);
          apremSlot.addEventListener("click", (ev) => {
            ev.stopPropagation();
            this.openPlanningModal({
              dayIso: iso,
              halfDay: "APRES_MIDI",
              position: apremPos,
              anchorEl: apremSlot,
            });
          });

          cell.append(matinSlot, apremSlot);
        }

        grid.appendChild(cell);
      }
    }
  }

  renderSituationTable(containerId, positions) {
    const tbody = document.getElementById(containerId);
    if (!tbody) return;

    const escapeHtml = (str) =>
      String(str ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;");

    const rows = (positions || []).filter(
      (p) =>
        !this.isHiddenType(p) &&
        !this.isExcludedStatus(p?.statut_global) &&
        this.isValidatedExceptional(p)
    );

    tbody.innerHTML = "";
    if (!rows.length) {
      tbody.innerHTML = `
        <tr>
          <td colspan="4" class="py-3 px-4 text-slate-500 text-sm">Aucune position enregistrée.</td>
        </tr>
      `;
      return;
    }

    for (const item of rows) {
      const typeLabel = item.intitule || item.type_libelle || item.libelle || item.code_type || "";
      const temporalStatus = this.computeTemporalStatus(item.date_debut, item.date_fin);
      const halfStart = formatHalfDayLabel(item.demi_journee_debut);
      const halfEnd = formatHalfDayLabel(item.demi_journee_fin);

      const dateDebutDisplay = halfStart
        ? `${formatDateFr(item.date_debut)} (${halfStart})`
        : formatDateFr(item.date_debut);
      const dateFinDisplay = halfEnd
        ? `${formatDateFr(item.date_fin)} (${halfEnd})`
        : formatDateFr(item.date_fin);

      let badgeClass = "bg-emerald-50 text-emerald-700 border-emerald-200";
      if (temporalStatus === "PASSÉ") {
        badgeClass = "bg-slate-100 text-slate-600 border-slate-200";
      } else if (temporalStatus === "FUTUR") {
        badgeClass = "bg-blue-50 text-blue-700 border-blue-200";
      }

      const tr = document.createElement("tr");
      tr.className = "border-b border-slate-200 text-sm";
      tr.innerHTML = `
        <td class="py-2.5 px-4 font-medium text-slate-900">${escapeHtml(typeLabel)}</td>
        <td class="py-2.5 px-4 text-slate-700">${escapeHtml(dateDebutDisplay)}</td>
        <td class="py-2.5 px-4 text-slate-700">${escapeHtml(dateFinDisplay)}</td>
        <td class="py-2.5 px-4">
          <span class="inline-block px-2 py-0.5 rounded text-xs font-semibold border ${badgeClass}">
            ${escapeHtml(temporalStatus)}
          </span>
        </td>
      `;
      tbody.appendChild(tr);
    }
  }

  renderColorSettings(containerId, typesPositions, onColorUpdated) {
    const container = document.getElementById(containerId);
    const modal = document.getElementById("color-picker-modal");
    if (!container || !modal) return;

    const types = (Array.isArray(typesPositions) ? typesPositions : []).filter(
      (tp) => !this.isHiddenType(tp)
    );
    container.innerHTML = "";

    const basicGrid = modal.querySelector("#basic-colors-grid");
    const customGrid = modal.querySelector("#custom-colors-grid");
    const addCustomBtn = modal.querySelector("#btn-add-custom-color");
    const svPad = modal.querySelector("#color-sv-pad");
    const svCursor = modal.querySelector("#color-sv-cursor");
    const vBar = modal.querySelector("#color-v-bar");
    const vCursor = modal.querySelector("#color-v-cursor");
    const previewBox = modal.querySelector("#color-preview-box");
    const modalTitle = modal.querySelector("#color-modal-title");
    const feedbackEl = modal.querySelector("#color-save-feedback");
    const hInput = modal.querySelector("#input-hsv-h");
    const sInput = modal.querySelector("#input-hsv-s");
    const vInput = modal.querySelector("#input-hsv-v");
    const rInput = modal.querySelector("#input-rgb-r");
    const gInput = modal.querySelector("#input-rgb-g");
    const bInput = modal.querySelector("#input-rgb-b");
    const hexInput = modal.querySelector("#input-color-hex");
    const okBtn = modal.querySelector("#btn-color-ok");
    const resetBtn = modal.querySelector("#btn-color-reset");
    const cancelBtn = modal.querySelector("#btn-color-cancel");
    const closeBtn = modal.querySelector("#btn-color-modal-close");

    const basicPalette = [
      "#000000", "#800000", "#005500", "#804000", "#00aa00", "#808000", "#00ff00", "#80ff00",
      "#000080", "#800080", "#005580", "#804080", "#00aa80", "#808080", "#00ff80", "#80ff80",
      "#0000ff", "#8000ff", "#0055ff", "#8040ff", "#00aaff", "#8080ff", "#00ffff", "#80ffff",
      "#400000", "#ff0000", "#404000", "#ff5500", "#408000", "#ff8000", "#40ff00", "#ffff00",
      "#400080", "#ff0080", "#404080", "#ff5580", "#408080", "#ff8080", "#40ff80", "#ffff80",
      "#4000ff", "#ff00ff", "#4040ff", "#ff55ff", "#4080ff", "#ff80ff", "#40ffff", "#ffffff"
    ];

    const customStorageKey = "planning_genie_custom_colors_v1";
    let customColors = [];
    try {
      const parsed = JSON.parse(localStorage.getItem(customStorageKey) || "[]");
      customColors = Array.isArray(parsed) ? parsed.slice(0, 16) : [];
    } catch {
      customColors = [];
    }
    while (customColors.length < 16) {
      customColors.push("#FFFFFF");
    }

    const clamp = (val, min, max) => Math.max(min, Math.min(max, val));

    const hexToRgb = (hex) => {
      const clean = String(hex || "#000000").replace("#", "").trim();
      const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean.padEnd(6, "0").slice(0, 6);
      const num = Number.parseInt(full, 16);
      if (Number.isNaN(num)) return { r: 0, g: 0, b: 0 };
      return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
    };

    const rgbToHex = ({ r, g, b }) =>
      `#${[r, g, b]
        .map((n) => clamp(Math.round(n), 0, 255).toString(16).padStart(2, "0"))
        .join("")
        .toUpperCase()}`;

    const rgbToHsv255 = ({ r, g, b }) => {
      const rn = clamp(r, 0, 255) / 255;
      const gn = clamp(g, 0, 255) / 255;
      const bn = clamp(b, 0, 255) / 255;
      const max = Math.max(rn, gn, bn);
      const min = Math.min(rn, gn, bn);
      const d = max - min;

      let h = 0;
      if (d !== 0) {
        if (max === rn) h = ((gn - bn) / d + (gn < bn ? 6 : 0)) * 60;
        else if (max === gn) h = ((bn - rn) / d + 2) * 60;
        else h = ((rn - gn) / d + 4) * 60;
      }
      const s = max === 0 ? 0 : (d / max) * 255;
      const v = max * 255;

      return { h: Math.round(h), s: Math.round(s), v: Math.round(v) };
    };

    const hsv255ToRgb = ({ h, s, v }) => {
      const hn = ((Number(h) % 360) + 360) % 360;
      const sn = clamp(Number(s), 0, 255) / 255;
      const vn = clamp(Number(v), 0, 255) / 255;

      const c = vn * sn;
      const x = c * (1 - Math.abs(((hn / 60) % 2) - 1));
      const m = vn - c;

      let r1 = 0, g1 = 0, b1 = 0;
      if (hn < 60) { r1 = c; g1 = x; }
      else if (hn < 120) { r1 = x; g1 = c; }
      else if (hn < 180) { g1 = c; b1 = x; }
      else if (hn < 240) { g1 = x; b1 = c; }
      else if (hn < 300) { r1 = x; b1 = c; }
      else { r1 = c; b1 = x; }

      return {
        r: Math.round((r1 + m) * 255),
        g: Math.round((g1 + m) * 255),
        b: Math.round((b1 + m) * 255),
      };
    };

    let activeType = null;
    let activeSwatchEl = null;
    let activeSquareEl = null;
    const state = modal._colorPickerState || { h: 0, s: 0, v: 0, hex: "#000000" };
    modal._colorPickerState = state;

    const syncUiFromState = (updateInputs = true) => {
      const rgb = hsv255ToRgb(state);
      const hex = rgbToHex(rgb);
      state.hex = hex;

      const pureHueRgb = hsv255ToRgb({ h: state.h, s: 255, v: 255 });
      if (svPad) {
        svPad.style.background = `
          linear-gradient(to top, #000000, transparent),
          linear-gradient(to right, #ffffff, ${rgbToHex(pureHueRgb)})
        `;
      }

      const xPct = clamp(state.s / 255, 0, 1) * 100;
      const yPct = (1 - clamp(state.v / 255, 0, 1)) * 100;
      if (svCursor) {
        svCursor.style.left = `${xPct}%`;
        svCursor.style.top = `${yPct}%`;
      }
      if (vCursor) {
        vCursor.style.top = `${yPct}%`;
      }
      if (previewBox) {
        previewBox.style.backgroundColor = hex;
      }

      if (updateInputs && hInput) {
        hInput.value = String(state.h);
        sInput.value = String(state.s);
        vInput.value = String(state.v);
        rInput.value = String(rgb.r);
        gInput.value = String(rgb.g);
        bInput.value = String(rgb.b);
        hexInput.value = hex;
      }
    };

    const setFromHex = (hexStr) => {
      const clean = String(hexStr || "").trim();
      const normalized = /^#?[0-9A-Fa-f]{6}$/.test(clean)
        ? (clean.startsWith("#") ? clean : `#${clean}`).toUpperCase()
        : "#000000";
      const rgb = hexToRgb(normalized);
      Object.assign(state, rgbToHsv255(rgb), { hex: normalized });
      syncUiFromState(true);
    };

    const renderPaletteGrids = () => {
      if (basicGrid) {
        basicGrid.innerHTML = "";
        for (const col of basicPalette) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "h-5 w-full border border-slate-400 hover:scale-105 transition";
          btn.style.backgroundColor = col;
          btn.title = col;
          btn.addEventListener("click", () => setFromHex(col));
          basicGrid.appendChild(btn);
        }
      }

      if (customGrid) {
        customGrid.innerHTML = "";
        for (const col of customColors) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "h-5 w-full border border-slate-400 hover:scale-105 transition";
          btn.style.backgroundColor = col;
          btn.title = col;
          btn.addEventListener("click", () => setFromHex(col));
          customGrid.appendChild(btn);
        }
      }
    };

    const openModalForType = (tp, squareEl, swatchEl) => {
      activeType = tp;
      activeSquareEl = squareEl;
      activeSwatchEl = swatchEl;
      if (feedbackEl) feedbackEl.textContent = "";
      if (modalTitle) {
        modalTitle.textContent = `Couleur — ${tp.libelle || tp.code_type}`;
      }
      renderPaletteGrids();
      resetBtn?.classList.toggle("hidden", !tp.couleur_personnalisee);
      setFromHex((tp.couleur_hex || "#2563EB").toUpperCase());
      modal.classList.remove("hidden");
      modal.classList.add("flex");
    };

    const closeModal = () => {
      modal.classList.add("hidden");
      modal.classList.remove("flex");
      activeType = null;
      activeSquareEl = null;
      activeSwatchEl = null;
    };

    const attachDrag = (el, onMove) => {
      if (!el || el.dataset.dragBound === "1") return;
      el.dataset.dragBound = "1";
      const handlePointer = (clientX, clientY) => {
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const rx = clamp((clientX - rect.left) / rect.width, 0, 1);
        const ry = clamp((clientY - rect.top) / rect.height, 0, 1);
        onMove(rx, ry);
      };

      el.addEventListener("mousedown", (e) => {
        e.preventDefault();
        handlePointer(e.clientX, e.clientY);
        const onMouseMove = (ev) => handlePointer(ev.clientX, ev.clientY);
        const onMouseUp = () => {
          window.removeEventListener("mousemove", onMouseMove);
          window.removeEventListener("mouseup", onMouseUp);
        };
        window.addEventListener("mousemove", onMouseMove);
        window.addEventListener("mouseup", onMouseUp);
      });
    };

    attachDrag(svPad, (rx, ry) => {
      state.s = Math.round(rx * 255);
      state.v = Math.round((1 - ry) * 255);
      syncUiFromState(true);
    });

    attachDrag(vBar, (_rx, ry) => {
      state.v = Math.round((1 - ry) * 255);
      syncUiFromState(true);
    });

    if (modal.dataset.bound !== "1") {
      modal.dataset.bound = "1";

      const onHsvOrRgbInput = () => {
        if (document.activeElement === rInput || document.activeElement === gInput || document.activeElement === bInput) {
          const rgb = {
            r: clamp(Number(rInput.value) || 0, 0, 255),
            g: clamp(Number(gInput.value) || 0, 0, 255),
            b: clamp(Number(bInput.value) || 0, 0, 255),
          };
          Object.assign(state, rgbToHsv255(rgb), { hex: rgbToHex(rgb) });
          syncUiFromState(false);
          hInput.value = String(state.h);
          sInput.value = String(state.s);
          vInput.value = String(state.v);
          hexInput.value = state.hex;
          return;
        }

        state.h = clamp(Number(hInput.value) || 0, 0, 360);
        state.s = clamp(Number(sInput.value) || 0, 0, 255);
        state.v = clamp(Number(vInput.value) || 0, 0, 255);
        const rgb = hsv255ToRgb(state);
        state.hex = rgbToHex(rgb);
        syncUiFromState(false);
        rInput.value = String(rgb.r);
        gInput.value = String(rgb.g);
        bInput.value = String(rgb.b);
        hexInput.value = state.hex;
      };

      [hInput, sInput, vInput, rInput, gInput, bInput].forEach((inp) => {
        inp?.addEventListener("input", onHsvOrRgbInput);
      });

      hexInput?.addEventListener("change", () => setFromHex(hexInput.value));

      addCustomBtn?.addEventListener("click", () => {
        customColors = [state.hex, ...customColors.filter((c) => c !== state.hex)].slice(0, 16);
        localStorage.setItem(customStorageKey, JSON.stringify(customColors));
        renderPaletteGrids();
        if (feedbackEl) feedbackEl.textContent = `Ajoutée : ${state.hex}`;
      });

      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
      });
    }

    if (cancelBtn) cancelBtn.onclick = closeModal;
    if (closeBtn) closeBtn.onclick = closeModal;

    if (okBtn) {
      okBtn.onclick = async () => {
        if (!activeType) return;

        const resp = await this.apiClient.updateColor({
          id_type_position: activeType.id_type_position,
          couleur_hex: state.hex,
        });

        if (!resp.ok) {
          const errText = await resp.text();
          console.error("Erreur PATCH couleur:", resp.status, errText);
          if (feedbackEl) feedbackEl.textContent = `Erreur (${resp.status}) : ${errText}`;
          return;
        }

        const result = await resp.json().catch(() => ({}));
        const savedType = activeType;
        const savedColor = result.couleur_hex || state.hex;
        savedType.couleur_hex = savedColor;
        savedType.couleur_personnalisee = true;
        if (activeSquareEl) activeSquareEl.style.backgroundColor = savedColor;
        if (activeSwatchEl) activeSwatchEl.style.backgroundColor = savedColor;

        closeModal();

        if (typeof onColorUpdated === "function") {
          onColorUpdated(savedType.id_type_position, savedType.code_type, savedColor, true);
        }
      };
    }

    if (resetBtn) {
      resetBtn.onclick = async () => {
        if (!activeType) return;

        const resp = await this.apiClient.resetColor(activeType.id_type_position);

        if (!resp.ok) {
          const errText = await resp.text();
          console.error("Erreur réinitialisation couleur:", resp.status, errText);
          if (feedbackEl) feedbackEl.textContent = `Erreur (${resp.status}) : ${errText}`;
          return;
        }

        const result = await resp.json().catch(() => ({}));
        const savedType = activeType;
        const defaultColor = result.couleur_hex;
        savedType.couleur_hex = defaultColor;
        savedType.couleur_personnalisee = false;
        if (activeSquareEl) activeSquareEl.style.backgroundColor = defaultColor;
        if (activeSwatchEl) activeSwatchEl.style.backgroundColor = defaultColor;

        closeModal();

        if (typeof onColorUpdated === "function") {
          onColorUpdated(savedType.id_type_position, savedType.code_type, defaultColor, false);
        }
      };
    }

    for (const tp of types) {
      const currentColor = (tp.couleur_hex || "#2563EB").toUpperCase();

      const card = document.createElement("div");
      card.className = "flex items-center justify-between gap-3 p-3 rounded border border-marianne-border bg-white";

      const left = document.createElement("div");
      left.className = "flex items-center gap-3 min-w-0";

      const square = document.createElement("span");
      square.className = "w-4 h-4 rounded-[2px] shrink-0 border border-black/15";
      square.style.backgroundColor = currentColor;

      const label = document.createElement("span");
      label.className = "text-sm font-medium truncate";
      label.textContent = tp.libelle || tp.code_type;

      left.append(square, label);

      const swatchBtn = document.createElement("button");
      swatchBtn.type = "button";
      swatchBtn.className =
        "w-16 h-7 rounded border border-marianne-border cursor-pointer shrink-0 hover:ring-2 hover:ring-marianne-blue/40 transition";
      swatchBtn.style.backgroundColor = currentColor;
      swatchBtn.title = `Modifier la couleur (${currentColor})`;
      swatchBtn.addEventListener("click", () => openModalForType(tp, square, swatchBtn));

      card.append(left, swatchBtn);
      container.appendChild(card);
    }
  }
}