"""Admin-only configuration and test delivery for scheduled notifications."""

import json
import os
import re
import smtplib
import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager
from routers.admin_common import _require_admin
from services.email_notifications import MailSettings, build_message, send_message
from services.mail_configuration import get_mail_config, get_runtime_mail_config, save_mail_config
from services.notification_config import get_notification_config, save_notification_config
from services.notification_content import build_notification_message


class NotificationScheduleUpdate(BaseModel):
    enabled: bool
    hour: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    recipient_agent_ids: list[int]


class NotificationConfigUpdate(BaseModel):
    rationnaire: NotificationScheduleUpdate
    spa: NotificationScheduleUpdate


class NotificationTestRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class MailConfigUpdate(BaseModel):
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: int = Field(default=25, ge=1, le=65535)
    smtp_security: str = Field(default="none")
    sender_address: str = Field(default="", max_length=254)
    auth_enabled: bool = False
    smtp_username: str = Field(default="", max_length=254)
    smtp_password: str | None = Field(default=None, max_length=4096)


class MailTestRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


def build_admin_notifications_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/notifications/config")
    def read_notification_config(
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        with db.connect() as conn:
            _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            config = get_notification_config(conn)
            agents = [
                {
                    "id_agent": int(row["id_agent"]),
                    "nom": row["nom"],
                    "prenom": row["prenom"],
                    "email": row["email"],
                }
                for row in conn.execute(
                    """SELECT id_agent,nom,prenom,email FROM agents
                       WHERE COALESCE(actif,1)=1 ORDER BY nom,prenom,id_agent"""
                ).fetchall()
            ]
            return {
                "config": config,
                "agents": agents,
                "smtp_configured": bool(get_mail_config(conn)["smtp_host"] and get_mail_config(conn)["sender_address"]),
                "mail_config": get_mail_config(conn),
            }

    @router.put("/api/admin/notifications/mail-config")
    def write_mail_config(
        payload: MailConfigUpdate,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        submitted = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
        with db.connect(immediate=True) as conn:
            actor_id = _require_admin(conn, agent)
            try:
                config = save_mail_config(conn, submitted, actor_id)
            except (ValueError, RuntimeError, OSError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"mail_config": config}

    @router.post("/api/admin/notifications/mail-config/test")
    def send_mail_config_test(
        payload: MailTestRequest,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        address = payload.email.strip()
        if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", address):
            raise HTTPException(status_code=422, detail="Adresse e-mail invalide.")
        with db.connect() as conn:
            actor_id = _require_admin(conn, agent)
            try:
                stored = get_runtime_mail_config(conn)
            except (RuntimeError, OSError, ValueError) as exc:
                raise HTTPException(status_code=503, detail="Impossible de déchiffrer les identifiants Exchange sur ce serveur.") from exc
        if not stored:
            raise HTTPException(status_code=409, detail="Configurez d'abord le relais Exchange.")
        settings = MailSettings(
            host=stored["host"], port=stored["port"], sender=stored["sender"],
            recipients=(address,), security=stored["security"],
            username=stored.get("username"), password=stored.get("password"),
        )
        try:
            message = build_message(settings, subject="Test PlanningGénie - Exchange",
                                    body="Cet e-mail confirme le bon fonctionnement du relais Exchange de PlanningGénie.",
                                    attachments=[])
            send_message(settings, message)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise HTTPException(status_code=502, detail="Échec du test SMTP. Vérifiez le relais Exchange et les journaux du serveur.") from exc
        with db.connect(immediate=True) as conn:
            conn.execute(
                """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
                   VALUES(?, 'TEST_RELAIS_EXCHANGE', 'system_mail_config', ?, ?)""",
                (actor_id, json.dumps({"destinataire_test": address}, ensure_ascii=False),
                 f"Test du relais Exchange envoyé à {address}."),
            )
        return {"status": "ok", "message": f"E-mail de test envoyé à {address}."}

    @router.put("/api/admin/notifications/config")
    def write_notification_config(
        payload: NotificationConfigUpdate,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        submitted = payload.model_dump() if hasattr(payload, "model_dump") else payload.dict()
        with db.connect(immediate=True) as conn:
            actor_id = _require_admin(conn, agent)
            try:
                config = save_notification_config(conn, submitted, actor_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"config": config}

    @router.post("/api/admin/notifications/{kind}/test")
    def send_notification_test(
        kind: str,
        payload: NotificationTestRequest,
        agent: dict = Depends(get_current_agent),
        db: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        if kind not in {"rationnaire", "spa"}:
            raise HTTPException(status_code=404, detail="Type de notification inconnu.")
        address = payload.email.strip()
        if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+", address):
            raise HTTPException(status_code=422, detail="Adresse e-mail invalide.")
        with db.connect() as conn:
            actor_id = _require_admin(conn, agent)
            try:
                settings, message, attachments = build_notification_message(conn, kind, [address])
            except ValueError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        try:
            send_message(settings, message)
        except ValueError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except (OSError, smtplib.SMTPException) as exc:
            raise HTTPException(status_code=502, detail="Échec de l'envoi SMTP. Vérifiez le relais et les journaux du serveur.") from exc

        with db.connect(immediate=True) as conn:
            conn.execute(
                """INSERT INTO historique_audit(id_auteur,type_action,cible_table,nouvelles_valeurs,details)
                   VALUES(?, 'TEST_NOTIFICATION', ?, ?, ?)""",
                (
                    actor_id,
                    kind,
                    json.dumps({"destinataire_test": address, "pieces_jointes": [name for name, _, _ in attachments]}, ensure_ascii=False),
                    f"E-mail de test {kind} envoyé à {address}.",
                ),
            )
        return {"status": "ok", "message": f"E-mail de test {kind} envoyé à {address}.", "attachments": [name for name, _, _ in attachments]}

    return router
