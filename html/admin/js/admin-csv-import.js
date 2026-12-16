export function setupAdminCsvImport({ adminApiUrl, adminFetch, loadAdminData }) {
  function bindExportAgentsCsv() {
    const button = document.getElementById("btn-export-csv");
    if (!button) return;
    button.addEventListener("click", async () => {
      button.disabled = true;
      const originalText = button.textContent;
      button.textContent = "Export en cours...";
      try {
        const response = await adminFetch(adminApiUrl("/api/admin/agents/export-csv"));
        if (!response.ok) {
          const data = await response.json().catch(() => ({}));
          throw new Error(data.detail || `Erreur export CSV (${response.status}).`);
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = "agents-planninggenie.csv";
        link.click();
        URL.revokeObjectURL(url);
      } catch (error) {
        alert(`Erreur pendant l'export des agents : ${error.message}`);
      } finally {
        button.disabled = false;
        button.textContent = originalText;
      }
    });
  }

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
      fileInput.multiple = true;
      fileInput.className = "hidden";
      document.body.appendChild(fileInput);
    }
  
    btnImport.addEventListener("click", () => {
      fileInput.value = "";
      fileInput.click();
    });
  
    fileInput.addEventListener("change", async () => {
      const files = Array.from(fileInput.files || []);
      if (!files.length) return;

      const formData = new FormData();
      files.forEach((file) => formData.append("file", file, file.name));

      btnImport.disabled = true;
      const originalText = btnImport.textContent;
      btnImport.textContent = files.length > 1 ? `Import de ${files.length} fichiers...` : "Import en cours...";
  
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
          const details = Array.isArray(data.detail?.errors) ? data.detail.errors.slice(0, 8) : [];
          alert(details.length ? `${msg}\n- ${details.join("\n- ")}` : msg);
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
          alert(`Import CSV réussi (${files.length} fichier(s)) : ${created} agent(s) ajouté(s), ${updated} mis à jour.`);
        }
      } catch (err) {
        alert(`Erreur réseau pendant l'import CSV : ${err.message}`);
      } finally {
        btnImport.disabled = false;
        btnImport.textContent = originalText;
      }
    });
  }

  return { bindImportAgentsCsv, bindExportAgentsCsv };
}
