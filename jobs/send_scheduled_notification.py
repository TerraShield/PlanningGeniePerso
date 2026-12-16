"""Entry point for configurable Windows Task Scheduler notifications."""

import argparse
import logging
import os
from datetime import datetime
from pathlib import Path

from db.connection import DatabaseConnectionManager
from services.email_notifications import send_message
from services.notification_config import (
    claim_due_notification,
    configured_recipients,
    finish_notification_attempt,
)
from services.notification_content import build_notification_message


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("APP_DB_PATH", PROJECT_ROOT / "SQL" / "fichier.sqlite"))
logger = logging.getLogger("planninggenie.notifications")


def run_scheduler_tick(now: datetime | None = None) -> dict[str, str]:
    """Check both schedules; the Task Scheduler invokes this once per minute."""
    local_now = now or datetime.now()
    manager = DatabaseConnectionManager(DB_PATH)
    outcomes = {}
    for kind in ("rationnaire", "spa"):
        with manager.connect(immediate=True) as conn:
            state, recipients = claim_due_notification(conn, kind, local_now)
        if state != "claimed":
            outcomes[kind] = state
            if state == "no_recipients":
                logger.error("Envoi %s non effectué : aucun agent destinataire actif avec e-mail.", kind)
            continue

        run_date = local_now.date().isoformat()
        try:
            with manager.connect() as conn:
                settings, message, attachments = build_notification_message(conn, kind, recipients)
            for filename, payload, _ in attachments:
                logger.info("Pièce jointe %s prête (%s octets).", filename, len(payload))
            send_message(settings, message)
            status, details = "ENVOYE", None
            logger.info("Notification %s envoyée à %d destinataire(s).", kind, len(recipients))
        except Exception as exc:
            status = "ERREUR"
            details = "Échec de préparation ou d'envoi ; consulter le journal du Planificateur de tâches."
            logger.exception("Échec de la notification planifiée %s.", kind)
        with manager.connect(immediate=True) as conn:
            finish_notification_attempt(conn, kind, run_date, status, details)
        outcomes[kind] = status
    return outcomes


def prepare_notification(kind: str, recipients: list[str] | None = None):
    manager = DatabaseConnectionManager(DB_PATH)
    with manager.connect() as conn:
        actual_recipients = recipients or configured_recipients(conn, kind)
        return build_notification_message(conn, kind, actual_recipients)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("type", choices=("scheduler", "rationnaire", "spa"))
    parser.add_argument("--dry-run", action="store_true", help="Prépare le message sans le transmettre.")
    parser.add_argument("--to", help="Destinataire temporaire pour vérifier un message ; ne modifie pas la configuration.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.type == "scheduler":
            if args.dry_run or args.to:
                parser.error("--dry-run et --to ne s'appliquent pas au scheduler.")
            logger.info("Résultat du contrôle des horaires : %s", run_scheduler_tick())
            return 0
        recipients = [args.to] if args.to else None
        settings, message, attachments = prepare_notification(args.type, recipients)
        for filename, payload, _ in attachments:
            logger.info("Pièce jointe prête : %s (%s octets)", filename, len(payload))
        if args.dry_run:
            logger.info("Simulation %s : destinataires=%s, objet=%s", args.type, ", ".join(settings.recipients), message["Subject"])
            return 0
        send_message(settings, message)
        logger.info("Notification %s envoyée à %s", args.type, ", ".join(settings.recipients))
        return 0
    except Exception:
        logger.exception("Échec de la notification %s", args.type)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
