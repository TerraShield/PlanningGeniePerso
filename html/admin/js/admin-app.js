import { adminApiUrl, adminFetch } from "./admin-api.js";
import { setupAdminTabsAndPreferences } from "./admin-preferences.js";
import { setupAdminUsers } from "./admin-users.js";
import { setupAdminPositions } from "./admin-positions.js";
import { setupAdminAudit } from "./admin-audit.js";
import { setupAdminPlaces } from "./admin-places.js";
import { setupAdminData } from "./admin-data.js";
import { setupAdminCsvImport } from "./admin-csv-import.js?v=2";
import { setupAdminSpa } from "./admin-spa.js?v=2";
import { setupAdminRationnaireExchange } from "./admin-rationnaire.js?v=2";
import { setupAdminNotifications } from "./admin-notifications.js?v=3";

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
const adminCsvImport = setupAdminCsvImport({ adminApiUrl, adminFetch, loadAdminData: reloadAdminData });
const adminSpa = setupAdminSpa({ adminApiUrl, adminFetch, loadAdminData: reloadAdminData });
const adminRationnaireExchange = setupAdminRationnaireExchange({ adminApiUrl, adminFetch });
const adminNotifications = setupAdminNotifications({ adminApiUrl, adminFetch, escapeHtml });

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

  adminCsvImport.bindImportAgentsCsv();
  adminCsvImport.bindExportAgentsCsv();
  adminSpa.bind();
  adminRationnaireExchange.bind();
  adminNotifications.bind();
  adminUsers.bindRoleModal();
  await loadAdminData();
}

document.addEventListener("DOMContentLoaded", initAdminPage);
