(() => {
  const state = {
    month: currentMonthStr(),
    serviceId: "",
    search: "",
    data: null,
  };

  function currentMonthStr() {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  }

  function todayIsoStr() {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  }

  function csrfCookie() {
    const item = document.cookie.split("; ").find((part) => part.startsWith("planning_genie_csrf="));
    return item ? decodeURIComponent(item.slice("planning_genie_csrf=".length)) : "";
  }

  function updateMonthLabel() {
    const labelEl = document.getElementById("sec-month-label");
    if (!labelEl) return;
    const [y, m] = state.month.split("-").map(Number);
    labelEl.textContent = new Date(y, (m || 1) - 1, 1).toLocaleDateString("fr-FR", {
      month: "long",
      year: "numeric",
    });
  }

  function switchTab(tabName) {
    document.querySelectorAll(".sec-panel").forEach((panel) => {
      panel.classList.add("hidden");
    });
    const targetPanel = document.getElementById(`sec-panel-${tabName}`);
    if (targetPanel) targetPanel.classList.remove("hidden");

    document.querySelectorAll(".sec-tab-btn").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.secTab === tabName);
    });
  }

  async function fetchOverview() {
    const params = new URLSearchParams();
    if (state.month) params.set("month", state.month);
    if (state.serviceId) params.set("service_id", state.serviceId);
    if (state.search.trim()) params.set("search", state.search.trim());
    const res = await fetch(`/api/secretariat/overview?${params.toString()}`, {
      credentials: "same-origin",
      cache: "no-store",
    });
    if (res.status === 401) {
      window.location.assign("/");
      return;
    }
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `Erreur HTTP ${res.status}`);
    }
    state.data = await res.json();
    renderAll();
  }

  function renderAll() {
    const d = state.data;
    if (!d) return;

    updateMonthLabel();

    const u = d.user || {};
    const role = (u.code_role || "").toUpperCase();
    const identityEl = document.getElementById("sec-identity");
    if (identityEl) {
      identityEl.textContent = `${u.prenom || ""} ${u.nom || ""} — ${u.libelle_role || role || "Secrétariat"}`.trim();
    }

    const adminLink = document.getElementById("link-admin");
    if (adminLink && (role === "ADMIN" || u.acces_admin)) {
      adminLink.classList.remove("hidden");
    }
    const managerLink = document.getElementById("link-manager");
    if (managerLink && (role === "ADMIN" || role === "MANAGER" || u.peut_valider)) {
      managerLink.classList.remove("hidden");
    }

    const serviceSelect = document.getElementById("sec-filter-service") || document.getElementById("service-filter");
    if (serviceSelect && serviceSelect.options.length <= 1 && Array.isArray(d.services)) {
      d.services.forEach((srv) => {
        const opt = document.createElement("option");
        opt.value = String(srv.id_service);
        opt.textContent = srv.code_section
          ? `${srv.nom_service} (${srv.code_section})`
          : srv.nom_service;
        serviceSelect.appendChild(opt);
      });
    }

    renderKPIs(d);
    renderOverviewTable(d);
    renderAbsencesTable(d.positions || []);
    renderRationnaires(d.rationnaire_s1 || []);
    renderAnomalies(d.anomalies || []);
    renderLegend(d.types_positions || []);
    renderMatrix(d);
  }

  function renderKPIs(d) {
    const agents = d.agents || [];
    const positions = d.positions || [];
    const todayStr = todayIsoStr();

    let absentsToday = 0;
    agents.forEach((ag) => {
      const todayPos = positions.filter(
        (p) => p.id_agent === ag.id_agent && p.date_debut <= todayStr && p.date_fin >= todayStr
      );
      if (todayPos.length > 0) {
        const last = todayPos[todayPos.length - 1];
        if ((last.code_type || "").toUpperCase() !== "PRESENT") {
          absentsToday += 1;
        }
      }
    });

    const total = agents.length;
    const presents = Math.max(0, total - absentsToday);
    const rate = total > 0 ? Math.round((presents / total) * 100) : 0;

    const elEffectif = document.getElementById("kpi-effectif");
    const elPresents = document.getElementById("kpi-presents");
    const elRate = document.getElementById("kpi-presents-rate");
    const elAbsents = document.getElementById("kpi-absents");
    const elAnomalies = document.getElementById("kpi-anomalies");

    if (elEffectif) elEffectif.textContent = total;
    if (elPresents) elPresents.textContent = presents;
    if (elRate) elRate.textContent = `${rate}% de l'effectif affiché`;
    if (elAbsents) elAbsents.textContent = absentsToday;
    if (elAnomalies) elAnomalies.textContent = (d.anomalies || []).length;
  }

  function renderOverviewTable(d) {
    const tbody = document.getElementById("sec-overview-tbody");
    const countEl = document.getElementById("sec-agents-count");
    const agents = d.agents || [];
    const positions = d.positions || [];
    const todayStr = todayIsoStr();

    if (countEl) {
      countEl.textContent = `${agents.length} agent(s)`;
    }
    if (!tbody) return;

    if (!agents.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-cell">Aucun agent trouvé.</td></tr>`;
      return;
    }

    tbody.innerHTML = agents
      .map((ag) => {
        const agPositions = positions.filter((p) => Number(p.id_agent) === Number(ag.id_agent));
        const todayPos = agPositions.filter((p) => p.date_debut <= todayStr && p.date_fin >= todayStr);
        const n1Label = ag.responsable_n1_nom || "—";

        const todayHtml = todayPos.length
          ? todayPos
              .map((p) => {
                const color = escapeHtml(p.couleur_hex || "#1e3a8a");
                return `<span style="display:inline-block;padding:2px 8px;border-radius:4px;font-size:12px;font-weight:600;background:${color}20;color:${color};border:1px solid ${color};margin-right:4px;">${escapeHtml(p.type_libelle || p.code_type)}</span>`;
              })
              .join("")
          : `<span style="font-size:12px;color:#15803d;font-weight:500;">Présent (défaut)</span>`;

        const monthHtml = agPositions.length
          ? agPositions
              .slice(0, 5)
              .map((p) => {
                const label = escapeHtml(p.type_libelle || p.code_type);
                return `<span style="display:inline-block;font-size:11px;padding:2px 7px;border-radius:4px;background:#f1f5f9;color:#334155;margin:0 4px 4px 0;">${label} (${formatDateFr(p.date_debut)} → ${formatDateFr(p.date_fin)})</span>`;
              })
              .join("")
          : `<span style="font-size:12px;color:#94a3b8;">Aucune position sur le mois</span>`;

        const fullName = `${ag.libelle_grade ? `${ag.libelle_grade} ` : ""}${ag.prenom || ""} ${ag.nom || ""}`.trim();
        const codeTag = ag.matricule || ag.login_windows || "";

        return `
          <tr>
            <td><strong>${escapeHtml(fullName)}</strong> <span style="font-size:12px;color:#64748b;">${codeTag ? `(${escapeHtml(codeTag)})` : ""}</span></td>
            <td>${escapeHtml(ag.nom_service || ag.code_section || "Non affecté")}</td>
            <td>${escapeHtml(n1Label)}</td>
            <td>${todayHtml}</td>
            <td>${monthHtml}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderAbsencesTable(positions) {
    const tbody = document.getElementById("sec-absences-tbody");
    if (!tbody) return;

    const rows = positions.filter((p) => (p.code_type || "").toUpperCase() !== "PRESENT");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Aucune absence ou mission sur ce mois.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map((p) => {
        const agentName = `${p.agent_prenom || ""} ${p.agent_nom || ""}`.trim();
        return `
          <tr>
            <td><strong>${escapeHtml(agentName)}</strong></td>
            <td>${escapeHtml(p.nom_service || p.code_section || "Non affecté")}</td>
            <td>${escapeHtml(p.type_libelle || p.code_type)}</td>
            <td>${formatDateFr(p.date_debut)}</td>
            <td>${formatDateFr(p.date_fin)}</td>
            <td>${escapeHtml(p.statut_global || "—")}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderRationnaires(rows) {
    const tbody = document.getElementById("sec-rationnaires-tbody") || document.getElementById("rationnaire-tbody");
    if (!tbody) return;

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-cell">Aucune donnée S+1 disponible.</td></tr>`;
      return;
    }

    const rangeLabel = document.getElementById("s1-range-label");
    if (rangeLabel) {
      rangeLabel.textContent = `${formatDateFr(rows[0].date)} → ${formatDateFr(rows[rows.length - 1].date)}`;
    }

    tbody.innerHTML = rows
      .map((r) => {
        const rationnairesVal = r.repas_prevus ?? r.rationnaires ?? 0;
        const absentsVal = Math.max(0, (r.effectif_total ?? 0) - rationnairesVal - (r.non_mangeants ?? 0));
        return `
          <tr>
            <td><strong>${escapeHtml(r.jour || formatDateFr(r.date))}</strong></td>
            <td>${r.effectif_total ?? 0}</td>
            <td><strong>${rationnairesVal}</strong></td>
            <td>${r.non_mangeants ?? 0}</td>
            <td>${absentsVal}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderAnomalies(anomalies) {
    const badge = document.getElementById("sec-anomalies-badge") || document.getElementById("anomalies-badge");
    const container = document.getElementById("sec-anomalies-list") || document.getElementById("anomalies-list");

    if (badge) {
      badge.textContent = String(anomalies.length);
      if (badge.classList.contains("badge-ok") || badge.classList.contains("badge-warn")) {
        badge.className = anomalies.length ? "badge-warn" : "badge-ok";
      }
    }

    if (!container) return;

    if (!anomalies.length) {
      container.innerHTML = `<p class="empty-state">Aucune anomalie détectée sur la période.</p>`;
      return;
    }

    container.innerHTML = anomalies
      .map(
        (a) => `
        <div class="anomaly-item" style="padding:12px 16px;">
          <strong>${escapeHtml(a.agent)} (${escapeHtml(a.service)})</strong>
          <div>${escapeHtml(a.detail)}</div>
        </div>
      `
      )
      .join("");
  }

  function renderLegend(types) {
    const container = document.getElementById("legend-items");
    if (!container) return;
    container.innerHTML = types
      .map(
        (t) => `
        <span class="legend-chip">
          <span class="legend-dot" style="background:${escapeHtml(t.couleur_hex || "#3b82f6")}"></span>
          ${escapeHtml(t.libelle)} (${escapeHtml(t.code_type)})
        </span>
      `
      )
      .join("");
  }

  function renderMatrix(d) {
    const thead = document.getElementById("matrix-thead");
    const tbody = document.getElementById("matrix-tbody");
    if (!thead || !tbody) return;

    const [year, month] = d.month.split("-").map(Number);
    const daysInMonth = new Date(year, month, 0).getDate();
    const todayStr = todayIsoStr();
    const joursCourts = ["D", "L", "M", "M", "J", "V", "S"];

    const days = [];
    for (let day = 1; day <= daysInMonth; day++) {
      const dt = new Date(year, month - 1, day);
      const iso = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      const dow = dt.getDay();
      days.push({
        day,
        iso,
        label: joursCourts[dow],
        isWeekend: dow === 0 || dow === 6,
        isToday: iso === todayStr,
      });
    }

    thead.innerHTML = `
      <tr>
        <th class="sticky-col">Agent / Service</th>
        ${days
          .map(
            (dy) => `
            <th class="day-col ${dy.isWeekend ? "is-weekend" : ""} ${dy.isToday ? "is-today" : ""}">
              <div>${dy.label}</div>
              <div>${String(dy.day).padStart(2, "0")}</div>
            </th>
          `
          )
          .join("")}
      </tr>
    `;

    const agents = d.agents || [];
    const positions = d.positions || [];
    const countLabel = document.getElementById("planning-count-label");
    if (countLabel) {
      countLabel.textContent = `${agents.length} agent${agents.length > 1 ? "s" : ""}`;
    }

    if (!agents.length) {
      tbody.innerHTML = `<tr><td colspan="${days.length + 1}" class="empty-cell">Aucun agent trouvé pour ces critères.</td></tr>`;
      return;
    }

    const htmlRows = [];
    agents.forEach((ag) => {
      const agPositions = positions.filter((p) => p.id_agent === ag.id_agent);
      const cells = days
        .map((dy) => {
          const matches = agPositions.filter((p) => p.date_debut <= dy.iso && p.date_fin >= dy.iso);
          const cls = `${dy.isWeekend ? "is-weekend" : ""} ${dy.isToday ? "is-today" : ""}`;
          if (!matches.length) {
            return `<td class="day-col ${cls}"></td>`;
          }
          const p = matches[matches.length - 1];
          const pendingCls = (p.statut_global || "").toUpperCase() === "EN_ATTENTE" ? "pending" : "";
          const bg = p.couleur_hex || "#2563eb";
          const shortCode = (p.code_type || "").slice(0, 4);
          return `
            <td class="day-col ${cls}">
              <span
                class="pos-pill ${pendingCls}"
                style="background:${escapeHtml(bg)}"
                data-pos-id="${p.id_position}"
                title="${escapeHtml(p.type_libelle)} (${escapeHtml(p.statut_global)})"
              >${escapeHtml(shortCode)}</span>
            </td>
          `;
        })
        .join("");

      htmlRows.push(`
        <tr>
          <td class="sticky-col" title="${escapeHtml(ag.matricule || ag.login_windows)}">
            <strong>${escapeHtml(ag.nom)}</strong> ${escapeHtml(ag.prenom)}
          </td>
          ${cells}
        </tr>
      `);
    });

    tbody.innerHTML = htmlRows.join("");

    tbody.querySelectorAll(".pos-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        const posId = Number(pill.dataset.posId);
        const pos = positions.find((item) => item.id_position === posId);
        if (pos) openDetailModal(pos);
      });
    });
  }

  function openDetailModal(pos) {
    const modal = document.getElementById("detail-modal");
    const titleEl = document.getElementById("modal-title");
    const bodyEl = document.getElementById("modal-body");
    if (!modal || !titleEl || !bodyEl) return;

    titleEl.textContent = `${pos.agent_prenom || ""} ${pos.agent_nom || ""} — ${pos.type_libelle || pos.code_type}`;
    bodyEl.innerHTML = `
      <p><strong>Service :</strong> ${escapeHtml(pos.nom_service || pos.code_section || "Non renseigné")}</p>
      <p><strong>Période :</strong> Du ${formatDateFr(pos.date_debut)} au ${formatDateFr(pos.date_fin)}</p>
      <p><strong>Statut :</strong> ${escapeHtml(pos.statut_global)}</p>
      <p><strong>Motif :</strong> ${escapeHtml(pos.motif || "—")}</p>
    `;
    modal.classList.remove("hidden");
  }

  function exportRationnairesCSV() {
    const rows = state.data?.rationnaire_s1 || [];
    if (!rows.length) return;

    const header = ["Jour", "Date", "Effectif_Total", "Non_Mangeants", "Repas_Prevus", "Taux_Presence_Pct"];
    const lines = [
      header.join(";"),
      ...rows.map((r) =>
        [
          r.jour || "",
          r.date || "",
          r.effectif_total ?? 0,
          r.non_mangeants ?? 0,
          r.repas_prevus ?? r.rationnaires ?? 0,
          r.taux_presence ?? 0,
        ].join(";")
      ),
    ];

    const blob = new Blob(["\uFEFF" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `rationnaires_S1_${rows[0].date}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function shiftMonth(delta) {
    const [y, m] = state.month.split("-").map(Number);
    const dt = new Date(y, m - 1 + delta, 1);
    state.month = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    const mp = document.getElementById("month-picker");
    if (mp) mp.value = state.month;
    updateMonthLabel();
    fetchOverview().catch(handleError);
  }

  function formatDateFr(iso) {
    if (!iso) return "—";
    const parts = String(iso).slice(0, 10).split("-");
    if (parts.length !== 3) return String(iso);
    return `${parts[2]}/${parts[1]}/${parts[0]}`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function handleError(err) {
    console.error(err);
    alert(err.message || "Erreur lors du chargement de la vue Secrétariat.");
  }

  document.addEventListener("DOMContentLoaded", () => {
    updateMonthLabel();

    document.querySelectorAll(".sec-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.secTab) switchTab(btn.dataset.secTab);
      });
    });

    document.getElementById("btn-logout")?.addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      try {
        const response = await fetch("/api/auth/logout", {
          method: "POST",
          credentials: "same-origin",
          cache: "no-store",
          headers: { "X-CSRF-Token": csrfCookie() },
        });
        if (!response.ok) throw new Error(`Erreur HTTP ${response.status}`);
        window.location.assign("/");
      } catch (error) {
        button.disabled = false;
        handleError(error);
      }
    });

    const monthPicker = document.getElementById("month-picker");
    if (monthPicker) {
      monthPicker.value = state.month;
      monthPicker.addEventListener("change", () => {
        state.month = monthPicker.value || currentMonthStr();
        updateMonthLabel();
        fetchOverview().catch(handleError);
      });
    }

    const prevBtn = document.getElementById("sec-prev-month") || document.getElementById("btn-prev-month");
    if (prevBtn) prevBtn.addEventListener("click", () => shiftMonth(-1));

    const nextBtn = document.getElementById("sec-next-month") || document.getElementById("btn-next-month");
    if (nextBtn) nextBtn.addEventListener("click", () => shiftMonth(1));

    const serviceSelect = document.getElementById("sec-filter-service") || document.getElementById("service-filter");
    if (serviceSelect) {
      serviceSelect.addEventListener("change", (e) => {
        state.serviceId = e.target.value;
        fetchOverview().catch(handleError);
      });
    }

    const searchInput = document.getElementById("sec-filter-search") || document.getElementById("search-input");
    if (searchInput) {
      let searchTimer = null;
      searchInput.addEventListener("input", (e) => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          state.search = e.target.value;
          fetchOverview().catch(handleError);
        }, 250);
      });
    }

    const refreshBtn = document.getElementById("sec-btn-refresh") || document.getElementById("btn-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => {
        fetchOverview().catch(handleError);
      });
    }

    const exportBtn = document.getElementById("btn-export-csv");
    if (exportBtn) exportBtn.addEventListener("click", exportRationnairesCSV);

    const closeModalBtn = document.getElementById("btn-close-modal");
    const detailModal = document.getElementById("detail-modal");
    if (closeModalBtn && detailModal) {
      closeModalBtn.addEventListener("click", () => detailModal.classList.add("hidden"));
      detailModal.addEventListener("click", (e) => {
        if (e.target === detailModal) detailModal.classList.add("hidden");
      });
    }

    fetchOverview().catch(handleError);
  });
})();
