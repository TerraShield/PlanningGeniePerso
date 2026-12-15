import { adminApiUrl, adminFetch } from "./admin-api.js";
import { setupAdminTabsAndPreferences } from "./admin-preferences.js";
import { setupAdminUsers } from "./admin-users.js";
import { setupAdminPositions } from "./admin-positions.js";
import { setupAdminAudit } from "./admin-audit.js";
import { setupAdminPlaces } from "./admin-places.js";
import { setupAdminData } from "./admin-data.js";

function escapeHtml(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const adminState = {
  agents: [],
  services: [],
  typesPositions: [],
  lieux: [],
  absenceRequests: [],
  audit: [],
  selectedAgentId: null,
  tilesConfig: [],
  selectedSection: "",
  usersPage: 1,
};

function getAgentSectionCode(agent) {
  if (!agent) return "";

  const directCode =
    agent.code_section ??
    agent.section ??
    agent.section_code ??
    agent.service?.code_section ??
    agent.section?.code_section ??
    "";
  if (String(directCode).trim()) {
    return String(directCode).trim();
  }

  const idService = agent.id_service ?? agent.service_id ?? agent.service?.id_service;
  if (idService !== null && idService !== undefined && idService !== "") {
    const match = adminState.services.find(
      (s) => Number(s.id_service ?? s.id) === Number(idService)
    );
    if (match?.code_section) {
      return String(match.code_section).trim();
    }
  }

  return "";
}

let loadAdminData;
const reloadAdminData = (...args) => loadAdminData(...args);
const adminUsers = setupAdminUsers({ adminState, escapeHtml, getAgentSectionCode, adminApiUrl, adminFetch, loadAdminData: reloadAdminData });
const adminPositions = setupAdminPositions({ adminApiUrl, adminFetch, setPosFeedback, loadAdminData: reloadAdminData });

function setCityFeedback(msg, isError = false) {
  const el = document.getElementById("admin-city-feedback");
  if (!el) return;
  el.textContent = msg || "";
  el.className = `text-xs font-medium min-h-[1rem] mb-2 ${
    isError ? "text-rose-700" : "text-emerald-700"
  }`;
}

function setPosFeedback(msg, isError = false) {
  const el = document.getElementById("admin-pos-feedback");
  if (!el) return;
  el.textContent = msg || "";
  el.className = `text-[11px] font-medium min-h-[1rem] ${
    isError ? "text-rose-700" : "text-emerald-700"
  }`;
}

function setPrefsFeedback(msg, isError = false) {
  const fb = document.getElementById("admin-prefs-feedback");
  if (!fb) return;
  fb.textContent = msg || "";
  fb.className = `text-xs font-medium ${isError ? "text-rose-700" : "text-emerald-700"}`;
}




const adminAudit = setupAdminAudit({ adminState, escapeHtml });
const adminPlaces = setupAdminPlaces({ escapeHtml, adminApiUrl, adminFetch, setCityFeedback, loadAdminData: reloadAdminData });
const adminData = setupAdminData({ adminState, adminApiUrl, adminFetch, escapeHtml, setCityFeedback, adminUsers, adminPositions, adminAudit, adminPlaces });
loadAdminData = adminData.loadAdminData;

async function initAdminPage() {
  const statusBadge = document.getElementById("admin-status-badge");
  const sessionLoginEl = document.getElementById("admin-session-login");
  const sessionRoleEl = document.getElementById("admin-session-role");

  setupAdminTabsAndPreferences({ adminState, escapeHtml, setPrefsFeedback });
  adminUsers.bindUsersFilterAndPagination();

  adminPositions.bindForcePositionForm();

  try {
    const resp = await adminFetch(adminApiUrl("/api/auth/session"));
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status}`);
    }
    const data = await resp.json();
    const user = data.user || {};

    if (sessionLoginEl) {
      sessionLoginEl.textContent = `Session Windows : ${user.login_windows || "INCONNU"}`;
    }
    if (sessionRoleEl) {
      sessionRoleEl.textContent = `Profil : ${user.role?.libelle || user.role?.code_role || "Administrateur"}`;
    }
    if (statusBadge) {
      statusBadge.textContent = "Connecté";
    }
  } catch (err) {
    if (statusBadge) {
      statusBadge.textContent = "Session non vérifiée";
    }
    console.warn("Session admin non chargée :", err);
  }

  adminAudit.bindAuditFilter();

  
bindImportAgentsCsv();
  adminUsers.bindRoleModal();
  await loadAdminData();
}

document.addEventListener("DOMContentLoaded", initAdminPage);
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