export function setupAdminRationnaireExchange({ adminApiUrl, adminFetch }) {
  const feedback = document.getElementById("rationnaire-exchange-feedback");

  function showFeedback(message, error = false) {
    if (!feedback) return;
    feedback.textContent = message || "";
    feedback.className = `min-h-[1rem] text-[11px] ${error ? "text-rose-700" : "text-emerald-700"}`;
  }

  async function exportFile(format) {
    const response = await adminFetch(adminApiUrl(`/api/admin/rationnaire/export?format=${format}`));
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Erreur d'export (${response.status}).`);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `effectif-rationnaire.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  }

  function bind() {
    for (const format of ["csv", "xlsx"]) {
      document.getElementById(`btn-export-rationnaire-${format}`)?.addEventListener("click", async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        showFeedback("Préparation de l'export...");
        try {
          await exportFile(format);
          showFeedback("Export rationnaire téléchargé.");
        } catch (error) {
          showFeedback(error.message, true);
        } finally {
          button.disabled = false;
        }
      });
    }

    const input = document.getElementById("admin-rationnaire-file-input");
    const importButton = document.getElementById("btn-import-rationnaire");
    importButton?.addEventListener("click", () => {
      if (input) {
        input.value = "";
        input.click();
      }
    });
    input?.addEventListener("change", async () => {
      const files = Array.from(input.files || []);
      if (!files.length) return;
      const form = new FormData();
      files.forEach((file) => form.append("file", file, file.name));
      importButton.disabled = true;
      showFeedback(`Validation et import atomique de ${files.length} fichier(s) en cours...`);
      try {
        const response = await adminFetch(adminApiUrl("/api/admin/rationnaire/import"), {
          method: "POST",
          body: form,
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(result.detail || `Erreur d'import (${response.status}).`);
        showFeedback(
          `Import terminé (${files.length} fichier(s)) : ${result.agents_traites} agent(s), ${result.exclusions_creees} exclusion(s) créée(s), ${result.exclusions_retirees} retirée(s).`,
        );
      } catch (error) {
        showFeedback(`Import annulé : ${error.message}`, true);
      } finally {
        importButton.disabled = false;
      }
    });
  }

  return { bind };
}
