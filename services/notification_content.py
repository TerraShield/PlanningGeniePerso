"""Build notification messages from the existing SPA and rationnaire exports."""

import sqlite3
from datetime import date

from email.message import EmailMessage

from services.email_notifications import MailSettings, build_message
from services.mail_configuration import get_runtime_mail_config
from services.rationnaire_exchange import export_rationnaire_csv
from services.spa_exchange import collect_spa_export


def build_notification_message(
    conn: sqlite3.Connection,
    kind: str,
    recipients: list[str],
    today: date | None = None,
) -> tuple[MailSettings, EmailMessage, list[tuple[str, bytes, str]]]:
    if kind not in {"rationnaire", "spa"}:
        raise ValueError("Type de notification inconnu.")
    if not recipients:
        raise ValueError("Aucun destinataire n'est configuré.")
    agent_ids = [
        int(row[0])
        for row in conn.execute(
            "SELECT id_agent FROM agents WHERE COALESCE(actif,1)=1 ORDER BY id_agent"
        ).fetchall()
    ]
    if not agent_ids:
        raise ValueError("Aucun agent actif : l'envoi est interrompu.")

    if kind == "rationnaire":
        payload = export_rationnaire_csv(conn, agent_ids, today)
        attachments = [("effectif-rationnaire.csv", payload, "text/csv; charset=utf-8")]
        subject = "Effectif rationnaire — deux semaines à venir"
        body = "Veuillez trouver en pièce jointe l'effectif rationnaire pour les deux semaines à venir."
    else:
        csv_payload, csv_type, _ = collect_spa_export(conn, agent_ids, "Tous-agents", "csv")
        xlsx_payload, xlsx_type, _ = collect_spa_export(conn, agent_ids, "Tous-agents", "xlsx")
        attachments = [
            ("planning-spa.csv", csv_payload, csv_type),
            ("planning-spa.xlsx", xlsx_payload, xlsx_type),
        ]
        subject = "Planning SPA quotidien"
        body = "Veuillez trouver en pièces jointes les exports CSV et XLSX du SPA."

    stored = get_runtime_mail_config(conn)
    if stored:
        settings = MailSettings(
            host=stored["host"], port=stored["port"], sender=stored["sender"],
            recipients=tuple(recipients), security=stored["security"],
            username=stored.get("username"), password=stored.get("password"),
        )
    else:
        settings = MailSettings.from_env(recipients)
    message = build_message(settings, subject=subject, body=body, attachments=attachments)
    return settings, message, attachments
