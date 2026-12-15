export function setupAdminCsvImport({ adminApiUrl, adminFetch, loadAdminData }) {
  function bindImportAgentsCsv() {
    const btnImport = document.getElementById("btn-import-csv");
    if (!btnImport) return;
  
    // Crée un input file caché réutilisable
    let fileInput = document.getElementById("admin-csv-file-input");
    if (!fileInput) {
      fileInput = document.createElement("input");
      fileInput.type = "file";
      fileInput.id = "admin-csv-file-input";
      fileInput.accept = ".csv,text/csv";
      fileInput.className = "hidden";
      document.body.appendChild(fileInput);
    }
  
    btnImport.addEventListener("click", () => {
      fileInput.value = "";
      fileInput.click();
    });
  
    fileInput.addEventListener("change", async () => {
      const file = fileInput.files?.[0];
      if (!file) return;
  
      const formData = new FormData();
      formData.append("file", file);
  
      btnImport.disabled = true;
      const originalText = btnImport.textContent;
      btnImport.textContent = "Import en cours...";
  
      try {
        const resp = await adminFetch(adminApiUrl("/api/admin/agents/import-csv"), {
          method: "POST",
          body: formData,
        });
        const data = await resp.json().catch(() => ({}));
  
        if (!resp.ok) {
          const msg =
            typeof data.detail === "string"
              ? data.detail
              : data.detail?.message || `Erreur import CSV (${resp.status}).`;
          alert(msg);
          return;
        }
  
        const created = data.created ?? 0;
        const updated = data.updated ?? 0;
        const errors = Array.isArray(data.errors) ? data.errors : [];
  
        await loadAdminData();
  
        if (errors.length) {
          alert(
            `Import terminé : ${created} ajouté(s), ${updated} mis à jour.\nAvertissements (${errors.length}) :\n- ${errors.slice(0, 8).join("\n- ")}`
          );
        } else {
          alert(`Import CSV réussi : ${created} agent(s) ajouté(s), ${updated} mis à jour.`);
        }
      } catch (err) {
        alert(`Erreur réseau pendant l'import CSV : ${err.message}`);
      } finally {
        btnImport.disabled = false;
        btnImport.textContent = originalText;
      }
    });
  }

  return { bindImportAgentsCsv };
}
