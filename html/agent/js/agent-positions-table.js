export class PositionsTableView {
  constructor(tbodyId = "positions-tbody") {
    this.tbodyId = tbodyId;
  }

  parseSlotAndMotif(motifText) {
    const raw = String(motifText || "").trim();
    const match = raw.match(/^\\[(\\d{2}:\\d{2})-(\\d{2}:\\d{2})\\]\\s*(.*)$/);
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

    tbody.replaceChildren();
    for (const pos of positions || []) {
      const { slotLabel, durationLabel, cleanMotif } = this.parseSlotAndMotif(pos.motif);
      const tr = document.createElement("tr");

      const typeCell = document.createElement("td");
      typeCell.className = "py-2 px-3 font-medium";
      typeCell.textContent = String(pos.type_libelle ?? "—");

      const dateCell = document.createElement("td");
      dateCell.className = "py-2 px-3 font-mono text-xs";
      dateCell.textContent = String(pos.date_debut ?? "—");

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
