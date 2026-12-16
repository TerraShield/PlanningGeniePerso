"""Persist editable notification schedules and recipient agent selections."""

import json
import re
import sqlite3
from datetime import datetime


CONFIG_KEY = "EMAIL_NOTIFICATIONS_CONFIG"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")
DEFAULT_CONFIG = {
    "rationnaire": {
        "enabled": True,
        "hour": 9,
        "minute": 0,
        "day_of_week": 2,
        "recipient_agent_ids": [],
        "last_attempt_date": None,
        "last_attempt_status": None,
        "last_attempt_message": None,
    },
    "spa": {
        "enabled": True,
        "hour": 9,
        "minute": 0,
        "recipient_agent_ids": [],
        "last_attempt_date": None,
        "last_attempt_status": None,
        "last_attempt_message": None,
    },
}


def get_notification_config(conn: sqlite3.Connection) -> dict:
    row = conn.execute(
        "SELECT valeur_parametre FROM parametres_application WHERE cle_parametre=?",
        (CONFIG_KEY,),
    ).fetchone()
    try:
        stored = json.loads(row[0]) if row else {}
    except (TypeError, ValueError):
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    result = {}
    for kind, defaults in DEFAULT_CONFIG.items():
        raw = stored.get(kind, {})
        if not isinstance(raw, dict):
            raw = {}
        raw_ids = raw.get("recipient_agent_ids", [])
        if not isinstance(raw_ids, list):
            raw_ids = []
        result[kind] = {
            **defaults,
            **{key: raw[key] for key in defaults if key in raw},
            "recipient_agent_ids": sorted(
                {int(value) for value in raw_ids if str(value).isdigit()}
            ),
        }
    return result


def _validate_recipients(
    conn: sqlite3.Connection, agent_ids: list[int], allow_empty: bool = False
) -> list[int]:
    normalized = sorted({int(value) for value in agent_ids})
    if any(value <= 0 for value in normalized):
        raise ValueError("La liste des agents destinataires contient un identifiant invalide.")
    if not normalized and not allow_empty:
        raise ValueError("Sélectionnez au moins un agent destinataire.")
    if not normalized:
        return []
    placeholders = ",".join("?" for _ in normalized)
    found = conn.execute(
        f"""SELECT id_agent,email FROM agents WHERE id_agent IN ({placeholders})
            AND COALESCE(actif,1)=1 AND TRIM(COALESCE(email,''))<>''""",
        normalized,
    ).fetchall()
    if sorted(int(row[0]) for row in found) != normalized or any(
        not EMAIL_RE.fullmatch(str(row[1]).strip()) for row in found
    ):
        raise ValueError("Chaque destinataire doit être un agent actif avec une adresse e-mail.")
    return normalized


def save_notification_config(conn: sqlite3.Connection, submitted: dict, actor_id: int) -> dict:
    current = get_notification_config(conn)
    updated = {}
    for kind in DEFAULT_CONFIG:
        item = submitted[kind]
        hour, minute = int(item["hour"]), int(item["minute"])
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Horaire invalide pour {kind}.")
        updated[kind] = {
            **current[kind],
            "enabled": bool(item["enabled"]),
            "hour": hour,
            "minute": minute,
            "recipient_agent_ids": _validate_recipients(
                conn, item["recipient_agent_ids"], allow_empty=not bool(item["enabled"])
            ),
        }
        if kind == "rationnaire":
            day_of_week = int(item.get("day_of_week", current[kind]["day_of_week"]))
            if not 0 <= day_of_week <= 6:
                raise ValueError("Jour de la semaine invalide pour rationnaire.")
            updated[kind]["day_of_week"] = day_of_week
    conn.execute(
        """INSERT INTO parametres_application(cle_parametre,valeur_parametre,type_donnee,description)
           VALUES(?,?, 'JSON', ?) ON CONFLICT(cle_parametre) DO UPDATE
           SET valeur_parametre=excluded.valeur_parametre""",
        (CONFIG_KEY, json.dumps(updated, ensure_ascii=False), "Horaires et destinataires des notifications e-mail"),
    )
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,anciennes_valeurs,nouvelles_valeurs,details)
           VALUES(?, 'MODIFICATION_NOTIFICATIONS', 'parametres_application', ?, ?, ?)""",
        (
            actor_id,
            json.dumps(current, ensure_ascii=False),
            json.dumps(updated, ensure_ascii=False),
            "Mise à jour des horaires et destinataires des notifications.",
        ),
    )
    return updated


def configured_recipients(conn: sqlite3.Connection, kind: str) -> list[str]:
    config = get_notification_config(conn)[kind]
    ids = config["recipient_agent_ids"]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""SELECT email FROM agents WHERE id_agent IN ({placeholders})
            AND COALESCE(actif,1)=1 AND TRIM(COALESCE(email,''))<>''
            ORDER BY id_agent""",
        ids,
    ).fetchall()
    if len(rows) != len(ids) or any(not EMAIL_RE.fullmatch(str(row[0]).strip()) for row in rows):
        return []
    return list(dict.fromkeys(str(row[0]).strip() for row in rows))


def claim_due_notification(conn: sqlite3.Connection, kind: str, now: datetime) -> tuple[str, list[str]]:
    """Claim one due local-time run before SMTP so repeated ticks cannot resend it."""
    if kind not in DEFAULT_CONFIG:
        return "ignored", []
    config = get_notification_config(conn)
    item = config[kind]
    if not item["enabled"]:
        return "disabled", []
    if (int(item["hour"]), int(item["minute"])) > (now.hour, now.minute):
        return "not_due", []
    if kind == "rationnaire" and now.weekday() != int(item.get("day_of_week", 2)):
        return "not_due", []
    run_date = now.date().isoformat()
    if item.get("last_attempt_date") == run_date:
        return "already_attempted", []
    recipients = configured_recipients(conn, kind)
    if not recipients:
        item["last_attempt_date"] = run_date
        item["last_attempt_status"] = "ERREUR"
        item["last_attempt_message"] = "Aucun destinataire actif avec adresse e-mail."
        conn.execute(
            """INSERT INTO parametres_application(cle_parametre,valeur_parametre,type_donnee,description)
               VALUES(?,?, 'JSON', ?) ON CONFLICT(cle_parametre) DO UPDATE
               SET valeur_parametre=excluded.valeur_parametre""",
            (CONFIG_KEY, json.dumps(config, ensure_ascii=False), "Horaires et destinataires des notifications e-mail"),
        )
        conn.execute(
            """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
               VALUES(NULL, 'NOTIFICATION_PLANIFIEE', ?, ?, ?)""",
            (
                kind,
                json.dumps({"date_locale": run_date, "status": "ERREUR"}, ensure_ascii=False),
                f"Envoi planifié {kind} non effectué : aucun destinataire actif avec e-mail.",
            ),
        )
        return "no_recipients", []

    item["last_attempt_date"] = run_date
    item["last_attempt_status"] = "EN_COURS"
    item["last_attempt_message"] = None
    conn.execute(
        "UPDATE parametres_application SET valeur_parametre=? WHERE cle_parametre=?",
        (json.dumps(config, ensure_ascii=False), CONFIG_KEY),
    )
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
           VALUES(NULL, 'NOTIFICATION_PLANIFIEE', ?, ?, ?)""",
        (
            kind,
            json.dumps({"date_locale": run_date, "status": "EN_COURS"}, ensure_ascii=False),
            f"Envoi planifié {kind} démarré à {now:%Y-%m-%d %H:%M}.",
        ),
    )
    return "claimed", recipients


def finish_notification_attempt(
    conn: sqlite3.Connection, kind: str, run_date: str, status: str, message: str | None = None
) -> None:
    config = get_notification_config(conn)
    item = config[kind]
    if item.get("last_attempt_date") != run_date:
        return
    item["last_attempt_status"] = status
    item["last_attempt_message"] = (message or "")[:500] or None
    conn.execute(
        "UPDATE parametres_application SET valeur_parametre=? WHERE cle_parametre=?",
        (json.dumps(config, ensure_ascii=False), CONFIG_KEY),
    )
    conn.execute(
        """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
           VALUES(NULL, 'NOTIFICATION_PLANIFIEE', ?, ?, ?)""",
        (
            kind,
            json.dumps({"date_locale": run_date, "status": status, "message": item["last_attempt_message"]}, ensure_ascii=False),
            f"Envoi planifié {kind} : {status}.",
        ),
    )
