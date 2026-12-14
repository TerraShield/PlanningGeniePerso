const $ = (selector) => document.querySelector(selector);

function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function cookie(name) {
  const prefix = `${name}=`;
  const item = document.cookie.split("; ").find((part) => part.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : "";
}

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body) headers.set("Content-Type", "application/json");
  if (options.method && !["GET", "HEAD"].includes(options.method.toUpperCase())) {
    const csrf = cookie("planning_genie_csrf");
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 401) {
    window.location.assign("/");
    throw new Error("Votre session a expiré. Reconnectez-vous.");
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = payload.detail || `Erreur HTTP ${response.status}`;
    throw new Error(message);
  }
  return payload;
}

function showFeedback(element, message, isError = false) {
  element.textContent = message;
  element.className = isError ? "text-sm text-rose-700" : "text-sm text-emerald-700";
}

async function loadCandidates() {
  const select = $("#substitute");
  const payload = await api("/api/manager/delegation-candidates");
  select.replaceChildren(new Option("Sélectionner un suppléant", ""));
  for (const candidate of payload.candidates || []) {
    const label = `${candidate.prenom || ""} ${candidate.nom || ""}`.trim();
    const option = new Option(label || `Agent #${candidate.id_agent}`, String(candidate.id_agent));
    select.add(option);
  }
  if (!select.options.length || select.options.length === 1) {
    select.replaceChildren(new Option("Aucun agent actif disponible", ""));
  }
}

function formatDate(value) {
  if (!value) return "—";
  const [year, month, day] = value.slice(0, 10).split("-");
  return `${day}/${month}/${year}`;
}

function makeCell(text, className = "px-3 py-3 text-sm text-slate-700") {
  const td = document.createElement("td");
  td.className = className;
  td.textContent = text;
  return td;
}

function renderDelegations(rows) {
  const root = $("#delegations-list");
  root.replaceChildren();
  if (!rows.length) {
    const empty = document.createElement("p");
    empty.className = "text-sm text-slate-500";
    empty.textContent = "Aucune suppléance enregistrée.";
    root.append(empty);
    return;
  }

  const tableWrap = document.createElement("div");
  tableWrap.className = "overflow-x-auto";
  const table = document.createElement("table");
  table.className = "w-full min-w-[720px] border-collapse text-left";
  const thead = document.createElement("thead");
  thead.className = "border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600";
  const headRow = document.createElement("tr");
  for (const label of ["Suppléant", "Période", "Droits", "État", "Action"]) {
    const th = document.createElement("th");
    th.className = "px-3 py-2";
    th.textContent = label;
    headRow.append(th);
  }
  thead.append(headRow);
  const tbody = document.createElement("tbody");
  tbody.className = "divide-y divide-slate-100";

  for (const row of rows) {
    const tr = document.createElement("tr");
    const name = `${row.suppleant_prenom || ""} ${row.suppleant_nom || ""}`.trim() || `Agent #${row.id_suppleant}`;
    tr.append(makeCell(name));
    tr.append(makeCell(`${formatDate(row.date_debut)} → ${formatDate(row.date_fin)}`));
    const rights = [
      row.deleguer_validation ? "Validation" : null,
      row.deleguer_planning ? "Planning" : null,
    ].filter(Boolean);
    tr.append(makeCell(rights.join(" · ") || "Aucun droit"));
    const statusCell = document.createElement("td");
    statusCell.className = "px-3 py-3 text-sm";
    const active = Boolean(row.actif);
    const status = document.createElement("span");
    status.className = active
      ? "rounded-full bg-emerald-50 px-2 py-1 text-xs font-medium text-emerald-700"
      : "rounded-full bg-slate-100 px-2 py-1 text-xs font-medium text-slate-600";
    status.textContent = active ? "Active" : "Clôturée";
    statusCell.append(status);
    tr.append(statusCell);

    const actionCell = document.createElement("td");
    actionCell.className = "px-3 py-3 text-sm";
    if (active) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "rounded border border-rose-300 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-50";
      button.textContent = "Clôturer";
      button.addEventListener("click", async () => {
        if (!window.confirm("Clôturer cette suppléance ? L'historique sera conservé.")) return;
        button.disabled = true;
        try {
          await api(`/api/manager/delegations/${row.id_suppleance}`, { method: "DELETE" });
          await loadDelegations();
        } catch (error) {
          showFeedback($("#form-feedback"), error.message, true);
          button.disabled = false;
        }
      });
      actionCell.append(button);
    } else {
      actionCell.textContent = "—";
    }
    tr.append(actionCell);
    tbody.append(tr);
  }

  table.append(thead, tbody);
  tableWrap.append(table);
  root.append(tableWrap);
}

async function loadDelegations() {
  const root = $("#delegations-list");
  root.textContent = "Chargement…";
  try {
    const payload = await api("/api/manager/delegations");
    renderDelegations(payload.delegations || []);
  } catch (error) {
    root.textContent = error.message;
  }
}

$("#delegation-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const feedback = $("#form-feedback");
  const button = $("#create-button");
  const start = $("#start-date").value;
  const end = $("#end-date").value;
  if (end < start) {
    showFeedback(feedback, "La date de fin doit être postérieure ou égale à la date de début.", true);
    return;
  }
  const body = {
    id_suppleant: Number($("#substitute").value),
    date_debut: start,
    date_fin: end,
    deleguer_validation: $("#can-validate").checked,
    deleguer_planning: $("#can-edit").checked,
  };
  if (!body.id_suppleant) {
    showFeedback(feedback, "Sélectionnez un suppléant.", true);
    return;
  }
  button.disabled = true;
  try {
    const result = await api("/api/manager/delegations", {
      method: "POST",
      body: JSON.stringify(body),
    });
    showFeedback(feedback, `Suppléance créée (référence #${result.id_suppleance}).`);
    await loadDelegations();
  } catch (error) {
    showFeedback(feedback, error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("#refresh-button").addEventListener("click", loadDelegations);

const today = todayIso();
$("#start-date").value = today;
$("#end-date").value = today;

try {
  await loadCandidates();
  await loadDelegations();
} catch (error) {
  showFeedback($("#form-feedback"), error.message, true);
}
