export function setupAdminAudit({ adminState, escapeHtml }) {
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

  function bindAuditFilter() {
    document.getElementById("admin-audit-filter")?.addEventListener("input", () => {
      renderAuditTable(adminState.audit, adminState.absenceRequests);
    });
  }

  return { renderAuditTable, bindAuditFilter };
}
