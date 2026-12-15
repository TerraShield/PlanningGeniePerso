export function setupAdminPositions({ adminApiUrl, adminFetch, setPosFeedback, loadAdminData }) {
  function renderPositionSelects(agents, typesPositions) {
    const agentSel = document.getElementById("admin-pos-agent");
    const typeSel = document.getElementById("admin-pos-type");

    if (agentSel) {
      const prev = agentSel.value;
      agentSel.innerHTML = `<option value="">Sélectionner un agent...</option>`;
      for (const a of agents) {
        const opt = document.createElement("option");
        opt.value = String(a.id_agent);
        opt.textContent = `${a.nom || ""} ${a.prenom || ""}`.trim();
        agentSel.appendChild(opt);
      }
      if (prev) agentSel.value = prev;
    }

    if (typeSel) {
      const prev = typeSel.value;
      typeSel.innerHTML = `<option value="">Permission (Congé)</option>`;
      for (const tp of typesPositions) {
        const opt = document.createElement("option");
        opt.value = String(tp.id_type_position);
        opt.textContent = tp.libelle || tp.code_type;
        typeSel.appendChild(opt);
      }
      if (prev) typeSel.value = prev;
    }
  }

  function bindForcePositionForm() {
    const todayStr = new Date().toISOString().slice(0, 10);
    const startInput = document.getElementById("admin-pos-start");
    const endInput = document.getElementById("admin-pos-end");
    if (startInput && !startInput.value) startInput.value = todayStr;
    if (endInput && !endInput.value) endInput.value = todayStr;

    document.getElementById("admin-force-position-form")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const idAgent = Number(document.getElementById("admin-pos-agent")?.value || 0);
        const idType = Number(document.getElementById("admin-pos-type")?.value || 0);
        const dStart = document.getElementById("admin-pos-start")?.value;
        const dEnd = document.getElementById("admin-pos-end")?.value;

        if (!idAgent || !idType || !dStart || !dEnd) {
          setPosFeedback("Complétez l'agent, le type et les dates.", true);
          return;
        }

        const resp = await adminFetch(adminApiUrl("/api/admin/positions/force"), {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            id_agent: idAgent,
            id_type_position: idType,
            date_debut: dStart,
            date_fin: dEnd,
            motif: "Saisie / forçage Administrateur",
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          setPosFeedback(data.detail || `Erreur (${resp.status}).`, true);
          return;
        }
        setPosFeedback("Position enregistrée.");
        await loadAdminData();
      });
  }

  return { renderPositionSelects, bindForcePositionForm };
}
