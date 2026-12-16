export function setupAdminSpa({ adminApiUrl, adminFetch, loadAdminData }) {
  const mapFields = {
    OFFICIER: "spa-map-officier",
    SOUS_OFFICIER: "spa-map-sous-officier",
    MDR: "spa-map-mdr",
    CIVIL: "spa-map-civil",
  };

  function feedback(message, error = false) {
    const element = document.getElementById("spa-map-feedback");
    if (!element) return;
    element.textContent = message || "";
    element.className = `text-xs ${error ? "text-rose-700" : "text-emerald-700"}`;
  }

  async function exportFile(format) {
    const response = await adminFetch(adminApiUrl(`/api/admin/spa/export?format=${format}`));
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Erreur d'export (${response.status}).`);
    }
    const url = URL.createObjectURL(await response.blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = `planning-spa.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  }

  async function loadMap() {
    const response = await adminFetch(adminApiUrl("/api/admin/spa/grade-map"));
    if (!response.ok) throw new Error("Impossible de charger le paramétrage SPA.");
    const { grade_map: mapping } = await response.json();
    for (const [category, id] of Object.entries(mapFields)) {
      const field = document.getElementById(id);
      if (field && mapping?.[category]) field.value = mapping[category];
    }
  }

  async function saveMap() {
    const grade_map = {};
    for (const [category, id] of Object.entries(mapFields)) {
      grade_map[category] = document.getElementById(id)?.value || "";
    }
    const response = await adminFetch(adminApiUrl("/api/admin/spa/grade-map"), {
      method: "PUT", body: JSON.stringify({ grade_map }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.detail || "Échec de l'enregistrement.");
    feedback("Correspondance enregistrée.");
  }

  function bind() {
    for (const format of ["csv", "xlsx"]) {
      document.getElementById(`btn-export-spa-${format}`)?.addEventListener("click", async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        try { await exportFile(format); }
        catch (error) { alert(`Erreur export SPA : ${error.message}`); }
        finally { button.disabled = false; }
      });
    }
    document.getElementById("btn-save-spa-map")?.addEventListener("click", async () => {
      try { await saveMap(); } catch (error) { feedback(error.message, true); }
    });
    const input = document.getElementById("admin-spa-file-input");
    document.getElementById("btn-import-spa")?.addEventListener("click", () => {
      if (input) { input.value = ""; input.click(); }
    });
    input?.addEventListener("change", async () => {
      const files = Array.from(input.files || []);
      if (!files.length) return;
      const data = new FormData();
      files.forEach((file) => data.append("file", file, file.name));
      const button = document.getElementById("btn-import-spa");
      button.disabled = true;
      try {
        const response = await adminFetch(adminApiUrl("/api/admin/spa/import"), { method: "POST", body: data });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : result.detail?.message || `Erreur d'import (${response.status}).`);
        await loadAdminData();
        alert(`SPA importé (${files.length} fichier(s)) : ${result.agents_processed} agent(s), ${result.positions_created} position(s) créée(s), ${result.positions_updated} mise(s) à jour, ${result.grades_updated} grade(s) mis à jour.`);
      } catch (error) { alert(`Import SPA annulé : ${error.message}`); }
      finally { button.disabled = false; }
    });
    loadMap().catch((error) => feedback(error.message, true));
  }

  return { bind };
}
