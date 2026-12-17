export function setupAdminNotifications({ adminApiUrl, adminFetch, escapeHtml }) {
  const kinds = ["rationnaire", "spa"];
  let config = {};
  let agents = [];

  function feedback(kind, message, error = false) {
    const element = document.getElementById(`notification-${kind}-feedback`);
    if (!element) return;
    element.textContent = message || "";
    element.className = `self-center text-xs ${error ? "text-rose-700" : "text-emerald-700"}`;
  }

  function setConfigFeedback(message, error = false) {
    const element = document.getElementById("admin-notification-config-feedback");
    if (!element) return;
    element.textContent = message || "";
    element.className = `text-xs ${error ? "text-rose-700" : "text-emerald-700"}`;
  }

  function renderAgents(kind) {
    const container = document.getElementById(`notification-${kind}-agents`);
    if (!container) return;
    const selected = new Set((config[kind]?.recipient_agent_ids || []).map(Number));
    if (!agents.length) {
      container.innerHTML = '<p class="p-3 text-xs text-slate-500">Aucun agent actif dans la base.</p>';
      return;
    }
    container.innerHTML = agents.map((agent) => {
      const email = String(agent.email || "").trim();
      const name = `${agent.nom || ""} ${agent.prenom || ""}`.trim();
      const disabled = !email;
      return `<label class="flex items-start gap-2 p-2 text-xs ${disabled ? "opacity-50" : "hover:bg-slate-50 cursor-pointer"}">
        <input type="checkbox" data-notification-kind="${kind}" data-agent-id="${Number(agent.id_agent)}" class="mt-0.5 h-3.5 w-3.5" ${selected.has(Number(agent.id_agent)) ? "checked" : ""} ${disabled ? "disabled" : ""}>
        <span class="min-w-0"><span class="font-medium text-slate-800">${escapeHtml(name)}</span><br><span class="text-slate-500">${escapeHtml(email || "Aucune adresse e-mail")}</span></span>
      </label>`;
    }).join("");
  }

  function displaySchedule(kind) {
    const item = config[kind] || {};
    const hour = String(item.hour ?? 9).padStart(2, "0");
    const minute = String(item.minute ?? 0).padStart(2, "0");
    const enabled = document.getElementById(`notification-${kind}-enabled`);
    const time = document.getElementById(`notification-${kind}-time`);
    const day = document.getElementById(`notification-${kind}-day`);
    if (enabled) enabled.checked = item.enabled !== false;
    if (time) time.value = `${hour}:${minute}`;
    if (day) day.value = String(item.day_of_week ?? 2);
    const lastRun = document.getElementById(`notification-${kind}-last-run`);
    if (lastRun) {
      const status = item.last_attempt_status;
      lastRun.textContent = item.last_attempt_date
        ? `Dernier envoi : ${item.last_attempt_date} — ${status || "statut inconnu"}${item.last_attempt_message ? ` (${item.last_attempt_message})` : ""}`
        : "Aucun envoi planifié enregistré pour le moment.";
    }
    renderAgents(kind);
  }

  async function load() {
    const response = await adminFetch(adminApiUrl("/api/admin/notifications/config"));
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(result.detail || "Impossible de charger les notifications.");
    config = result.config || {};
    agents = result.agents || [];
    const mail = result.mail_config || {};
    const fields = {
      "mail-smtp-host": mail.smtp_host || "",
      "mail-smtp-port": mail.smtp_port || 25,
      "mail-smtp-security": mail.smtp_security || "none",
      "mail-sender-address": mail.sender_address || "",
      "mail-auth-enabled": Boolean(mail.auth_enabled),
      "mail-smtp-username": mail.smtp_username || "",
    };
    for (const [id, value] of Object.entries(fields)) {
      const element = document.getElementById(id);
      if (element) {
        if (element.type === "checkbox") element.checked = value;
        else element.value = value;
      }
    }
    const password = document.getElementById("mail-smtp-password");
    if (password) {
      password.value = "";
      password.placeholder = mail.password_configured
        ? "Mot de passe enregistré — laisser vide pour le conserver"
        : "Mot de passe SMTP (si authentification activée)";
    }
    for (const kind of kinds) displaySchedule(kind);
    const smtpStatus = document.getElementById("admin-notifications-smtp-status");
    if (smtpStatus) {
      smtpStatus.textContent = result.smtp_configured
        ? "Le relais e-mail est configuré. Un test réel permet de vérifier la livraison."
        : "Le relais e-mail n’est pas encore configuré sur le serveur.";
      smtpStatus.className = `mt-1 text-xs ${result.smtp_configured ? "text-emerald-700" : "text-amber-700"}`;
    }
  }

  function readSchedule(kind) {
    const timeValue = document.getElementById(`notification-${kind}-time`)?.value || "09:00";
    const [hour, minute] = timeValue.split(":").map(Number);
    const recipient_agent_ids = Array.from(document.querySelectorAll(`input[data-notification-kind="${kind}"]:checked`))
      .map((input) => Number(input.dataset.agentId));
    const schedule = {
      enabled: Boolean(document.getElementById(`notification-${kind}-enabled`)?.checked),
      hour,
      minute,
      recipient_agent_ids,
    };
    if (kind === "rationnaire") {
      schedule.day_of_week = Number(document.getElementById("notification-rationnaire-day")?.value ?? 2);
    }
    return schedule;
  }

  async function save() {
    const button = document.getElementById("btn-save-notification-config");
    if (button) button.disabled = true;
    setConfigFeedback("Enregistrement…");
    try {
      const response = await adminFetch(adminApiUrl("/api/admin/notifications/config"), {
        method: "PUT",
        body: JSON.stringify({ rationnaire: readSchedule("rationnaire"), spa: readSchedule("spa") }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Échec de l’enregistrement.");
      config = result.config || config;
      for (const kind of kinds) displaySchedule(kind);
      setConfigFeedback("Configuration enregistrée.");
    } catch (error) {
      setConfigFeedback(error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function sendTest(kind) {
    const address = document.getElementById("admin-notification-test-email")?.value?.trim();
    if (!address) {
      feedback(kind, "Saisissez une adresse e-mail de test.", true);
      return;
    }
    const button = document.getElementById(`btn-test-notification-${kind}`);
    if (button) button.disabled = true;
    feedback(kind, "Envoi du test en cours…");
    try {
      const response = await adminFetch(adminApiUrl(`/api/admin/notifications/${kind}/test`), {
        method: "POST",
        body: JSON.stringify({ email: address }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || `Échec de l’envoi (${response.status}).`);
      feedback(kind, `Test envoyé à ${address} avec ${result.attachments.join(" et ")}.`);
    } catch (error) {
      feedback(kind, error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }


  function mailFeedback(id, message, error = false) {
    const element = document.getElementById(id);
    if (!element) return;
    element.textContent = message || "";
    element.className = \`text-xs \${error ? "text-rose-700" : "text-emerald-700"}\`;
  }

  async function saveMailConfig() {
    const button = document.getElementById("btn-save-mail-config");
    if (button) button.disabled = true;
    mailFeedback("mail-config-feedback", "Enregistrement…");
    const payload = {
      smtp_host: document.getElementById("mail-smtp-host")?.value?.trim() || "",
      smtp_port: Number(document.getElementById("mail-smtp-port")?.value || 25),
      smtp_security: document.getElementById("mail-smtp-security")?.value || "none",
      sender_address: document.getElementById("mail-sender-address")?.value?.trim() || "",
      auth_enabled: Boolean(document.getElementById("mail-auth-enabled")?.checked),
      smtp_username: document.getElementById("mail-smtp-username")?.value?.trim() || "",
      smtp_password: document.getElementById("mail-smtp-password")?.value || null,
    };
    try {
      const response = await adminFetch(adminApiUrl("/api/admin/notifications/mail-config"), {
        method: "PUT", body: JSON.stringify(payload),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Échec de l’enregistrement.");
      const password = document.getElementById("mail-smtp-password");
      if (password) {
        password.value = "";
        password.placeholder = result.mail_config?.password_configured
          ? "Mot de passe enregistré — laisser vide pour le conserver"
          : "Mot de passe SMTP (si authentification activée)";
      }
      mailFeedback("mail-config-feedback", "Configuration Exchange enregistrée.");
      await load();
    } catch (error) {
      mailFeedback("mail-config-feedback", error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function testMailConfig() {
    const address = document.getElementById("mail-config-test-email")?.value?.trim();
    if (!address) {
      mailFeedback("mail-config-test-feedback", "Saisissez une adresse de réception.", true);
      return;
    }
    const button = document.getElementById("btn-test-mail-config");
    if (button) button.disabled = true;
    mailFeedback("mail-config-test-feedback", "Envoi du test…");
    try {
      const response = await adminFetch(adminApiUrl("/api/admin/notifications/mail-config/test"), {
        method: "POST", body: JSON.stringify({ email: address }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.detail || "Échec du test Exchange.");
      mailFeedback("mail-config-test-feedback", result.message || "E-mail de test envoyé.");
    } catch (error) {
      mailFeedback("mail-config-test-feedback", error.message, true);
    } finally {
      if (button) button.disabled = false;
    }
  }

  function bind() {
    document.getElementById("btn-save-notification-config")?.addEventListener("click", save);
    document.getElementById("btn-save-mail-config")?.addEventListener("click", saveMailConfig);
    document.getElementById("btn-test-mail-config")?.addEventListener("click", testMailConfig);
    for (const kind of kinds) {
      document.getElementById(`btn-test-notification-${kind}`)?.addEventListener("click", () => sendTest(kind));
    }
    load().catch((error) => setConfigFeedback(error.message, true));
  }

  return { bind, load };
}
