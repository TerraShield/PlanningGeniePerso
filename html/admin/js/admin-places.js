export function setupAdminPlaces({ escapeHtml, adminApiUrl, adminFetch, setCityFeedback, loadAdminData }) {
  function renderLieuxSection(lieux) {
    const section = document.getElementById("sec-cities");
    if (!section) return;
  
    section.innerHTML = `
      <div class="flex flex-wrap items-center justify-between gap-2 pb-3 mb-3 border-b border-slate-200">
        <div>
          <h3 class="text-sm font-bold text-marianne-blue">
            5. Villes / Lieux Autorisés (Missions &amp; Stages)
          </h3>
          <p class="text-[11px] text-slate-500">
            Liste fermée locale : ajoutez une ville ou corrigez une faute de frappe (répercutée sur les positions existantes).
          </p>
        </div>
        <span class="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-600 font-medium">
          ${lieux.length} lieu(x) enregistré(s)
        </span>
      </div>
  
      <form id="admin-add-lieu-form" class="flex flex-wrap items-center gap-2 mb-3">
        <input
          id="admin-new-lieu-input"
          type="text"
          placeholder="Ex. Angers (49000), Tours (37000)..."
          class="flex-1 min-w-[220px] rounded border border-marianne-border px-3 py-1.5 text-xs"
        />
        <button
          type="submit"
          class="px-3.5 py-1.5 rounded bg-marianne-blue hover:bg-blue-900 text-white text-xs font-semibold cursor-pointer"
        >
          + Ajouter la ville
        </button>
      </form>
  
      <p id="admin-city-feedback" class="text-xs font-medium min-h-[1rem] mb-2"></p>
  
      <div class="overflow-x-auto">
        <table class="w-full text-left border-collapse text-xs">
          <thead>
            <tr class="border-b border-slate-200 text-slate-500">
              <th class="py-2 pr-3 font-semibold">Ville / Lieu</th>
              <th class="py-2 pr-3 font-semibold">État</th>
              <th class="py-2 font-semibold text-right">Actions</th>
            </tr>
          </thead>
          <tbody id="admin-lieux-tbody" class="divide-y divide-slate-100"></tbody>
        </table>
      </div>
    `;
  
    const tbody = document.getElementById("admin-lieux-tbody");
    if (tbody) {
      if (!lieux.length) {
        tbody.innerHTML = `<tr><td colspan="3" class="py-4 text-center text-slate-400">Aucune ville autorisée enregistrée.</td></tr>`;
      } else {
        tbody.innerHTML = lieux
          .map((lieu) => {
            const isActif = Boolean(lieu.actif);
            return `
              <tr data-lieu-id="${lieu.id_lieu}">
                <td class="py-2 pr-3">
                  <input
                    type="text"
                    class="lieu-edit-input w-full max-w-sm rounded border border-marianne-border px-2 py-1 text-xs text-slate-800"
                    value="${escapeHtml(lieu.libelle)}"
                  />
                </td>
                <td class="py-2 pr-3">
                  <span class="px-2 py-0.5 rounded text-[11px] font-medium ${
                    isActif ? "bg-emerald-100 text-emerald-800" : "bg-slate-200 text-slate-600"
                  }">
                    ${isActif ? "Actif" : "Désactivé"}
                  </span>
                </td>
                <td class="py-2 text-right whitespace-nowrap space-x-1.5">
                  <button
                    type="button"
                    class="btn-save-lieu px-2.5 py-1 rounded bg-marianne-blue hover:bg-blue-900 text-white font-medium cursor-pointer"
                  >
                    Enregistrer
                  </button>
                  <button
                    type="button"
                    data-next-actif="${isActif ? "0" : "1"}"
                    class="btn-toggle-lieu px-2.5 py-1 rounded border border-marianne-border hover:bg-slate-100 text-slate-700 font-medium cursor-pointer"
                  >
                    ${isActif ? "Désactiver" : "Activer"}
                  </button>
                  <button
                    type="button"
                    class="btn-delete-lieu px-2.5 py-1 rounded border border-rose-200 hover:bg-rose-50 text-rose-700 font-medium cursor-pointer"
                  >
                    Supprimer
                  </button>
                </td>
              </tr>
            `;
          })
          .join("");
      }
    }
  
    document.getElementById("admin-add-lieu-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const input = document.getElementById("admin-new-lieu-input");
      const libelle = (input?.value || "").trim();
      if (!libelle) {
        setCityFeedback("Saisissez un nom de ville avant d'ajouter.", true);
        return;
      }
  
      const resp = await adminFetch(adminApiUrl("/api/admin/lieux"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ libelle }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        setCityFeedback(data.detail || `Erreur (${resp.status}) lors de l'ajout.`, true);
        return;
      }
      if (input) input.value = "";
      setCityFeedback(`Lieu "${data.libelle}" enregistré.`);
      await loadAdminData();
    });
  
    tbody?.querySelectorAll("tr[data-lieu-id]").forEach((tr) => {
      const lieuId = Number(tr.dataset.lieuId);
      const editInput = tr.querySelector(".lieu-edit-input");
  
      tr.querySelector(".btn-save-lieu")?.addEventListener("click", async () => {
        const newLibelle = (editInput?.value || "").trim();
        if (!newLibelle) {
          setCityFeedback("Le libellé de la ville ne peut pas être vide.", true);
          return;
        }
  
        const resp = await adminFetch(adminApiUrl(`/api/admin/lieux/${lieuId}`), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ libelle: newLibelle, update_positions: true }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          setCityFeedback(data.detail || `Erreur (${resp.status}) lors de la modification.`, true);
          return;
        }
        setCityFeedback(
          `Lieu mis à jour : "${data.libelle}" (${data.positions_mises_a_jour || 0} position(s) actualisée(s)).`
        );
        await loadAdminData();
      });
  
      tr.querySelector(".btn-toggle-lieu")?.addEventListener("click", async (ev) => {
        const nextActif = ev.currentTarget.dataset.nextActif === "1";
        const resp = await adminFetch(adminApiUrl(`/api/admin/lieux/${lieuId}`), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ actif: nextActif, update_positions: false }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          setCityFeedback(data.detail || `Erreur (${resp.status}).`, true);
          return;
        }
        setCityFeedback(nextActif ? "Lieu activé." : "Lieu désactivé.");
        await loadAdminData();
      });
  
      tr.querySelector(".btn-delete-lieu")?.addEventListener("click", async () => {
        const resp = await adminFetch(adminApiUrl(`/api/admin/lieux/${lieuId}`), {
          method: "DELETE",
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          setCityFeedback(data.detail || `Erreur (${resp.status}).`, true);
          return;
        }
        setCityFeedback(
          data.mode === "desactivated"
            ? "Lieu désactivé car référencé par des positions existantes."
            : "Lieu supprimé."
        );
        await loadAdminData();
      });
    });
  }

  return { renderLieuxSection };
}
