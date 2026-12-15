import { formatDateFr } from "./agent-calendar.js";

export class PositionFormController {
  constructor(apiClient, onSuccess) {
    this.apiClient = apiClient;
    this.onSuccess = onSuccess;
    this.existingPositions = [];
    this.maxHoursPerDay = 2;
  }

  setExistingPositions(positions) {
    this.existingPositions = Array.isArray(positions) ? positions : [];
  }

  populateTypes(typesPositions) {
    const input = document.getElementById("type-position");
    if (!input) return;

    const match = (typesPositions || []).find((tp) => {
      const raw = `${tp?.code_type || ""} ${tp?.categorie || ""} ${tp?.libelle || ""}`
        .toUpperCase()
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "");
      return raw.includes("EXCEPTIONNEL");
    });

    input.value = match?.code_type || "ABS_EXCEPTIONNELLE";
  }

  showFeedback(type, msg) {
    const el = document.getElementById("form-feedback");
    if (!el) return;
    el.classList.remove(
      "hidden",
      "bg-red-50", "border-red-300", "text-red-800",
      "bg-emerald-50", "border-emerald-300", "text-emerald-800",
      "bg-amber-50", "border-amber-300", "text-amber-800"
    );
    if (type === "error") el.classList.add("bg-red-50", "border-red-300", "text-red-800");
    else if (type === "success") el.classList.add("bg-emerald-50", "border-emerald-300", "text-emerald-800");
    else el.classList.add("bg-amber-50", "border-amber-300", "text-amber-800");
    el.textContent = msg;
  }

  parseTimeToMinutes(hhmm) {
    if (!hhmm) return null;
    const match = String(hhmm).trim().match(/^(\d{1,2}):(\d{2})$/);
    if (!match) return null;
    const h = Number(match[1]);
    const m = Number(match[2]);
    if (Number.isNaN(h) || Number.isNaN(m) || h < 0 || h > 23 || m < 0 || m > 59) {
      return null;
    }
    return h * 60 + m;
  }

  extractHoursFromPosition(pos) {
    if (typeof pos.duree_heures === "number" && pos.duree_heures > 0) {
      return pos.duree_heures;
    }
    const match = String(pos.motif || "").match(/\[(\d{2}:\d{2})-(\d{2}:\d{2})\]/);
    if (match) {
      const startMin = this.parseTimeToMinutes(match[1]);
      const endMin = this.parseTimeToMinutes(match[2]);
      if (startMin !== null && endMin !== null && endMin > startMin) {
        return (endMin - startMin) / 60;
      }
    }
    return 1;
  }

  minutesToTime(totalMin) {
    const clamped = Math.max(0, Math.min(23 * 60 + 59, Math.round(totalMin)));
    const h = String(Math.floor(clamped / 60)).padStart(2, "0");
    const m = String(clamped % 60).padStart(2, "0");
    return `${h}:${m}`;
  }

  getRemainingHoursOnDate(dateStr) {
    if (!dateStr) return this.maxHoursPerDay;
    const used = this.getBookedHoursOnDate(dateStr);
    return Math.max(0, Number((this.maxHoursPerDay - used).toFixed(4)));
  }

  getBookedHoursOnDate(dateStr) {
    let total = 0;
    for (const pos of this.existingPositions) {
      if (["REFUSE", "ANNULE"].includes(pos.statut_global)) continue;
      if (pos.date_debut <= dateStr && pos.date_fin >= dateStr) {
        total += this.extractHoursFromPosition(pos);
      }
    }
    return total;
  }

  syncEndTimeLimit() {
    const dateVal = document.getElementById("date-absence")?.value || "";
    const startEl = document.getElementById("heure-debut");
    const endEl = document.getElementById("heure-fin");
    const hintEl = document.getElementById("heure-fin-hint");
    if (!startEl || !endEl) return;

    const remainingHours = this.getRemainingHoursOnDate(dateVal);
    const startMin = this.parseTimeToMinutes(startEl.value);

    if (startMin === null) {
      endEl.removeAttribute("max");
      if (hintEl) {
        hintEl.textContent = dateVal
          ? `Reste autorisé le ${dateVal} : ${remainingHours} h max (saisissez l'heure de début).`
          : "Max auto : renseignez la date et l'heure de début.";
      }
      return;
    }

    if (remainingHours <= 0) {
      endEl.value = "";
      endEl.removeAttribute("max");
      if (hintEl) {
        hintEl.textContent = `Plafond de ${this.maxHoursPerDay} h déjà atteint le ${dateVal}.`;
      }
      this.showFeedback("error", `Plafond de ${this.maxHoursPerDay} h déjà atteint le ${dateVal}.`);
      return;
    }

    const maxEndMin = Math.min(23 * 60 + 59, startMin + Math.round(remainingHours * 60));
    const maxEndStr = this.minutesToTime(maxEndMin);
    endEl.max = maxEndStr;

    const currentEndMin = this.parseTimeToMinutes(endEl.value);
    if (!endEl.value || (currentEndMin !== null && currentEndMin > maxEndMin)) {
      endEl.value = maxEndStr;
    }

    if (hintEl) {
      hintEl.textContent = `Heure de fin max : ${maxEndStr} (reste ${remainingHours} h sur la journée).`;
    }
  }

  bind() {
    const form = document.getElementById("position-form");
    if (!form) {
      console.error("Formulaire #position-form introuvable dans le DOM.");
      return;
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();

      const codeType = document.getElementById("type-position")?.value || "ABS_EXCEPTIONNELLE";
      const dateAbsence = document.getElementById("date-absence")?.value || "";
      const heureDebut = document.getElementById("heure-debut")?.value || "";
      const heureFin = document.getElementById("heure-fin")?.value || "";
      const motifRaw = document.getElementById("motif")?.value.trim() || "";

      if (!dateAbsence) {
        this.showFeedback("error", "Veuillez sélectionner une date.");
        return;
      }

      if (!motifRaw) {
        this.showFeedback("error", "Veuillez renseigner un motif pour la demande d'absence.");
        document.getElementById("motif")?.focus();
        return;
      }

      const startMin = this.parseTimeToMinutes(heureDebut);
      const endMin = this.parseTimeToMinutes(heureFin);

      if (startMin === null || endMin === null || endMin <= startMin) {
        this.showFeedback("error", "L'heure de fin doit être postérieure à l'heure de début.");
        return;
      }

      const dureeHeures = (endMin - startMin) / 60;
      if (dureeHeures > this.maxHoursPerDay + 1e-9) {
        this.showFeedback(
            "error",
            `Créneau trop long (${dureeHeures.toFixed(2)} h) : maximum ${this.maxHoursPerDay} h par jour.`
        );
        return;
      }

      const alreadyBooked = this.getBookedHoursOnDate(dateAbsence);
      if (alreadyBooked + dureeHeures > this.maxHoursPerDay + 1e-9) {
        this.showFeedback(
            "error",
            `Cumul dépassé le ${formatDateFr(dateAbsence)} : déjà ${alreadyBooked.toFixed(2)} h enregistrée(s), impossible d'ajouter ${dureeHeures.toFixed(2)} h (max ${this.maxHoursPerDay} h/jour).`
        );
        return;
      }

      const slotTag = `[${heureDebut}-${heureFin}]`;
      const motifCombined = [slotTag, motifRaw].filter(Boolean).join(" ");

      const payload = {
        code_type: codeType,
        date_debut: dateAbsence,
        date_fin: dateAbsence,
        duree_heures: Number(dureeHeures.toFixed(4)),
        motif: motifCombined
      };

      try {
        const {ok, data} = await this.apiClient.createPosition(payload);
        if (!ok) {
          const detailMsg = typeof data?.detail === "string"
              ? data.detail
              : JSON.stringify(data?.detail || "Erreur lors de l'enregistrement.");
          this.showFeedback("error", detailMsg);
          return;
        }

        this.showFeedback(
            "success",
            `Absence enregistrée le ${formatDateFr(dateAbsence)} (${heureDebut} – ${heureFin}) — Statut : ${data.statut_global}.`
        );

        const motifEl = document.getElementById("motif");
        if (motifEl) motifEl.value = "";

        if (typeof this.onSuccess === "function") {
          await this.onSuccess();
        }
      } catch (err) {
        this.showFeedback("error", `Erreur réseau : ${err.message}`);
      }
    });
    const onTimeOrDateChange = () => this.syncEndTimeLimit();
    document.getElementById("date-absence")?.addEventListener("change", onTimeOrDateChange);
    document.getElementById("date-absence")?.addEventListener("input", onTimeOrDateChange);
    document.getElementById("heure-debut")?.addEventListener("change", onTimeOrDateChange);
    document.getElementById("heure-debut")?.addEventListener("input", onTimeOrDateChange);
    document.getElementById("heure-debut")?.addEventListener("blur", onTimeOrDateChange);
  }
}