const ADMIN_USERS_PAGE_SIZE = 10;

function renderRoleBadge(codeRole) {
  const code = String(codeRole || "AGENT").toUpperCase();
  if (code === "MANAGER") {
    return `<span class="px-2 py-0.5 rounded bg-blue-100 text-blue-800 font-semibold text-[11px]">Responsable N+1</span>`;
  }
  if (code === "SECRETARIAT") {
    return `<span class="px-2 py-0.5 rounded bg-purple-100 text-purple-800 font-semibold text-[11px]">Secrétariat</span>`;
  }
  if (code === "ADMIN") {
    return `<span class="px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-semibold text-[11px]">Admin</span>`;
  }
  return `<span class="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold text-[11px]">Agent</span>`;
}


export function setupAdminUsers({ adminState, escapeHtml, getAgentSectionCode, adminApiUrl, adminFetch, loadAdminData }) {
function ensureUsersControlsDom() {
  const usersSection = document.getElementById("sec-users");
  if (!usersSection) return;

  // Supprime d'éventuelles barres de pagination en double
  const pagers = Array.from(usersSection.querySelectorAll("#admin-users-pagination"));
  if (pagers.length > 1) {
    pagers.slice(1).forEach((el) => el.remove());
  }

  // Crée le sélecteur de section uniquement s'il n'existe pas encore dans admin.html
  if (!document.getElementById("admin-user-section-filter")) {
    const headerBar = usersSection.querySelector("div.flex.flex-wrap");
    if (headerBar) {
      const select = document.createElement("select");
      select.id = "admin-user-section-filter";
      select.setAttribute("aria-label", "Filtrer par code section");
      select.className =
        "rounded border border-marianne-border bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 cursor-pointer";
      select.innerHTML = `<option value="">Toutes les sections</option>`;
      headerBar.appendChild(select);
    }
  }
}


function populateUserSectionFilter(agents) {
  ensureUsersControlsDom();
  const select = document.getElementById("admin-user-section-filter");
  if (!select) return;

  const codes = Array.from(
    new Set(agents.map((a) => getAgentSectionCode(a)).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b, "fr", { numeric: true }));

  const currentVal = codes.includes(adminState.selectedSection)
    ? adminState.selectedSection
    : "";
  adminState.selectedSection = currentVal;

  select.innerHTML = `<option value="">Toutes les sections</option>`;
  for (const code of codes) {
    const opt = document.createElement("option");
    opt.value = code;
    opt.textContent = code;
    select.appendChild(opt);
  }
  select.value = currentVal;
}

function getFilteredAgents() {
  if (!adminState.selectedSection) return adminState.agents;
  return adminState.agents.filter(
    (a) => getAgentSectionCode(a) === adminState.selectedSection
  );
}

function renderUsersTable(agents) {
  ensureUsersControlsDom();
  const tbody = document.getElementById("admin-users-tbody");
  const pageIndicator = document.getElementById("admin-users-page-indicator");
  const totalInfo = document.getElementById("admin-users-total-info");
  const prevBtn = document.getElementById("admin-users-prev-page");
  const nextBtn = document.getElementById("admin-users-next-page");
  if (!tbody) return;

  const filtered = getFilteredAgents();
  const totalCount = filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalCount / ADMIN_USERS_PAGE_SIZE));

  if (adminState.usersPage > totalPages) adminState.usersPage = totalPages;
  if (adminState.usersPage < 1) adminState.usersPage = 1;

  if (pageIndicator) {
    pageIndicator.textContent = `${adminState.usersPage}/${totalPages}`;
  }
  if (totalInfo) {
    totalInfo.textContent = `${totalCount} agent(s)${
      adminState.selectedSection ? ` — Section ${adminState.selectedSection}` : ""
    }`;
  }
  if (prevBtn) {
    prevBtn.disabled = adminState.usersPage <= 1;
  }
  if (nextBtn) {
    nextBtn.disabled = adminState.usersPage >= totalPages;
  }

  if (!totalCount) {
    tbody.innerHTML = `<tr><td colspan="6" class="py-4 text-center text-slate-400">Aucun agent trouvé.</td></tr>`;
    return;
  }

  const startIdx = (adminState.usersPage - 1) * ADMIN_USERS_PAGE_SIZE;
  const pageItems = filtered.slice(startIdx, startIdx + ADMIN_USERS_PAGE_SIZE);

  tbody.innerHTML = pageItems
    .map((a) => {
      const fullName = `${a.nom || ""} ${a.prenom || ""}`.trim();
      const sectionCode = getAgentSectionCode(a) || "—";
      return `
        <tr class="hover:bg-slate-50/70">
          <td class="py-2 pr-3 font-mono text-slate-700 whitespace-nowrap">${escapeHtml(a.login_windows || "—")}</td>
          <td class="py-2 pr-3 font-medium text-slate-800 whitespace-nowrap">${escapeHtml(fullName)}</td>
          <td class="py-2 pr-3 font-mono text-slate-600 whitespace-nowrap">${escapeHtml(sectionCode)}</td>
          <td class="py-2 pr-3 whitespace-nowrap">${renderRoleBadge(a.code_role)}</td>
          <td class="py-2 pr-3 text-slate-600">${escapeHtml(a.superieur_n1 || "—")}</td>
          <td class="py-2 text-right whitespace-nowrap">
            <button
              type="button"
              data-edit-role-id="${a.id_agent}"
              class="btn-edit-role text-marianne-blue hover:underline font-medium cursor-pointer"
            >
              Éditer rôle
            </button>
          </td>
        </tr>
      `;
    })
    .join("");

  tbody.querySelectorAll(".btn-edit-role").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idAgent = Number(btn.dataset.editRoleId);
      const target = adminState.agents.find((x) => Number(x.id_agent) === idAgent);
      if (!target) return;

      adminState.selectedAgentId = idAgent;
      const modal = document.getElementById("admin-role-modal");
      const nameEl = document.getElementById("admin-role-target-name");
      const selEl = document.getElementById("admin-role-select");

      if (nameEl) {
        nameEl.textContent = `${target.nom || ""} ${target.prenom || ""} (${target.login_windows || ""})`.trim();
      }
      if (selEl) {
        selEl.value = String(target.code_role || "AGENT").toUpperCase();
      }
      if (modal) {
        modal.classList.remove("hidden");
        modal.classList.add("flex");
      }
    });
  });
}

function bindUsersFilterAndPagination() {
  ensureUsersControlsDom();

  document.getElementById("admin-user-section-filter")?.addEventListener("change", (e) => {
    adminState.selectedSection = e.target.value || "";
    adminState.usersPage = 1;
    renderUsersTable(adminState.agents);
  });

  document.getElementById("admin-users-prev-page")?.addEventListener("click", () => {
    if (adminState.usersPage > 1) {
      adminState.usersPage -= 1;
      renderUsersTable(adminState.agents);
    }
  });

  document.getElementById("admin-users-next-page")?.addEventListener("click", () => {
    const totalPages = Math.max(1, Math.ceil(getFilteredAgents().length / ADMIN_USERS_PAGE_SIZE));
    if (adminState.usersPage < totalPages) {
      adminState.usersPage += 1;
      renderUsersTable(adminState.agents);
    }
  });
}


function bindRoleModal() {
  const modal = document.getElementById("admin-role-modal");
  const closeFn = () => {
    modal?.classList.add("hidden");
    modal?.classList.remove("flex");
    adminState.selectedAgentId = null;
  };

  document.getElementById("admin-role-close")?.addEventListener("click", closeFn);
  document.getElementById("admin-role-cancel")?.addEventListener("click", closeFn);

  document.getElementById("admin-role-save")?.addEventListener("click", async () => {
    if (!adminState.selectedAgentId) return;
    const codeRole = document.getElementById("admin-role-select")?.value;
    const resp = await adminFetch(adminApiUrl(`/api/admin/agents/${adminState.selectedAgentId}/role`), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code_role: codeRole }),
    });
    if (resp.ok) {
      closeFn();
      await loadAdminData();
    }
  });
}


  return { populateUserSectionFilter, renderUsersTable, bindUsersFilterAndPagination, bindRoleModal };
}
