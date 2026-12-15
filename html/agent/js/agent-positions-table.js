import { formatDateFr } from "./agent-calendar.js?v=12";

export class PositionsTableView {
  constructor(tbodyId = "positions-tbody") {
    this.tbodyId = tbodyId;
  }

  isExceptionalAbsence(pos) {
    const raw = `${pos?.code_type || ""} ${pos?.categorie || ""} ${pos?.type_libelle || ""} ${pos?.libelle || ""}`
      .toUpperCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");

    return (
      String(pos?.code_type || "").toUpperCase() === "ABS_EXCEPTIONNELLE" ||
      raw.includes("ABS_EXCEPTIONNELLE") ||
      raw.includes("EXCEPTIONNEL")
    );
  }

  parseSlotAndMotif(motifText) {
    const raw = String(motifText || "").trim();
    const match = raw.match(/^\[(\d{2}:\d{2})-(\d{2}:\d{2})\]\s*(.*)$/);
    if (!match) {
      return {
        slotLabel: "—",
        durationLabel: "1h00",
        cleanMotif: raw || "—"
      };
    }

    const [, startTime, endTime, restMotif] = match;
    const [sh, sm] = startTime.split(":").map(Number);
    const [eh, em] = endTime.split(":").map(Number);
    const diffMinutes = Math.max(0, (eh * 60 + em) - (sh * 60 + sm));
    const hours = Math.floor(diffMinutes / 60);
    const mins = diffMinutes % 60;
    const durationLabel = `${hours}h${String(mins).padStart(2, "0")}`;

    return {
      slotLabel: `${startTime} – ${endTime}`,
      durationLabel,
      cleanMotif: restMotif.trim() || "—"
    };
  }

  render(positions) {
    const tbody = document.getElementById(this.tbodyId);
    if (!tbody) return;

    const filtered = (positions || []).filter((pos) => this.isExceptionalAbsence(pos));

    tbody.replaceChildren();
    if (!filtered.length) {
      const emptyTr = document.createElement("tr");
      const emptyTd = document.createElement("td");
      emptyTd.colSpan = 6;
      emptyTd.className = "py-3 px-3 text-marianne-muted text-xs";
      emptyTd.textContent = "Aucune demande d'absence exceptionnelle enregistrée.";
      emptyTr.appendChild(emptyTd);
      tbody.appendChild(emptyTr);
      return;
    }

    for (const pos of filtered) {
      const { slotLabel, durationLabel, cleanMotif } = this.parseSlotAndMotif(pos.motif);
      const typeLabel = pos.type_libelle || pos.libelle || pos.code_type || "Absence exceptionnelle";
      const tr = document.createElement("tr");

      const typeCell = document.createElement("td");
      typeCell.className = "py-2 px-3 font-medium";
      typeCell.textContent = String(typeLabel);

      const dateCell = document.createElement("td");
      dateCell.className = "py-2 px-3 font-mono text-xs";
      dateCell.textContent = formatDateFr(pos.date_debut) || "—";

      const slotCell = document.createElement("td");
      slotCell.className = "py-2 px-3 font-mono text-xs";
      slotCell.textContent = slotLabel;

      const durationCell = document.createElement("td");
      durationCell.className = "py-2 px-3 font-mono text-xs font-semibold";
      durationCell.textContent = durationLabel;

      const statusCell = document.createElement("td");
      statusCell.className = "py-2 px-3";
      const statusBadge = document.createElement("span");
      statusBadge.className = "px-2 py-0.5 rounded text-xs font-semibold bg-slate-100";
      statusBadge.textContent = String(pos.statut_global ?? "—");
      statusCell.appendChild(statusBadge);

      const motifCell = document.createElement("td");
      motifCell.className = "py-2 px-3 text-marianne-muted";
      motifCell.textContent = cleanMotif;

      tr.append(typeCell, dateCell, slotCell, durationCell, statusCell, motifCell);
      tbody.appendChild(tr);
    }
  }
}