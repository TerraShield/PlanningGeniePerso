export function setupAdminData({ adminState, adminApiUrl, adminFetch, escapeHtml, setCityFeedback, adminUsers, adminPositions, adminAudit, adminPlaces }) {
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
      const resp = await adminFetch(adminApiUrl("/api/admin/dashboard"));
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        const msg =
          typeof err.detail === "string"
            ? err.detail
            : err.detail?.message || `Accès admin refusé ou erreur (${resp.status}).`;
  
        setCityFeedback(msg, true);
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
      adminState.lieux = data.lieux || [];
      adminState.absenceRequests = data.absence_requests || [];
      adminState.audit = data.audit || [];
  
      const countEl = document.getElementById("admin-agents-count");
      if (countEl) {
        countEl.textContent = String(adminState.agents.length);
      }
  
      adminUsers.populateUserSectionFilter(adminState.agents);
      adminUsers.renderUsersTable(adminState.agents);
      adminPositions.renderPositionSelects(adminState.agents, adminState.typesPositions);
      adminAudit.renderAuditTable(adminState.audit, adminState.absenceRequests);
      adminPlaces.renderLieuxSection(adminState.lieux);
    } catch (err) {
      const msg = `Erreur réseau lors du chargement : ${err.message}`;
      if (auditTbody) {
        auditTbody.innerHTML = `<tr><td colspan="4" class="py-4 text-center text-rose-600">${escapeHtml(msg)}</td></tr>`;
      }
    }
  }

  return { loadAdminData };
}
