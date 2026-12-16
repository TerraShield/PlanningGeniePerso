"""Build and send scheduled CSV/XLSX notifications through SMTP."""

import os
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Sequence


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    sender: str
    recipients: tuple[str, ...]
    security: str
    username: str | None = None
    password: str | None = None

    @classmethod
    def from_env(cls, recipients: Sequence[str]) -> "MailSettings":
        return cls(
            host=os.environ.get("SMTP_HOST", "").strip(),
            port=int(os.environ.get("SMTP_PORT", "587")),
            sender=os.environ.get("SMTP_FROM", "").strip(),
            recipients=tuple(recipients),
            security=os.environ.get("SMTP_SECURITY", "starttls").strip().lower(),
            username=os.environ.get("SMTP_USERNAME") or None,
            password=os.environ.get("SMTP_PASSWORD") or None,
        )

    def validate(self, require_transport: bool = True) -> None:
        if not self.sender or "@" not in self.sender:
            raise ValueError("SMTP_FROM doit contenir l'adresse d'expédition.")
        if not self.recipients or any("@" not in value for value in self.recipients):
            raise ValueError("La liste des destinataires fixes est absente ou invalide.")
        if require_transport and not self.host:
            raise ValueError("SMTP_HOST n'est pas configuré.")
        if not 1 <= self.port <= 65535:
            raise ValueError("SMTP_PORT doit être compris entre 1 et 65535.")
        if self.security not in {"starttls", "ssl", "none"}:
            raise ValueError("SMTP_SECURITY doit valoir starttls, ssl ou none.")
        if bool(self.username) != bool(self.password):
            raise ValueError("SMTP_USERNAME et SMTP_PASSWORD doivent être configurés ensemble.")
        if self.username and self.security == "none":
            raise ValueError("L'authentification SMTP exige STARTTLS ou SSL.")


def build_message(
    settings: MailSettings,
    *,
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]],
) -> EmailMessage:
    settings.validate(require_transport=False)
    message = EmailMessage()
    message["From"] = settings.sender
    message["To"] = ", ".join(settings.recipients)
    message["Subject"] = subject
    message.set_content(body)
    for filename, payload, media_type in attachments:
        maintype, subtype = media_type.split("/", 1)
        message.add_attachment(
            payload,
            maintype=maintype,
            subtype=subtype.split(";", 1)[0].strip(),
            filename=filename,
        )
    return message


def send_message(settings: MailSettings, message: EmailMessage) -> None:
    settings.validate()
    context = ssl.create_default_context()
    if settings.security == "ssl":
        with smtplib.SMTP_SSL(settings.host, settings.port, context=context, timeout=30) as client:
            if settings.username:
                client.login(settings.username, settings.password)
            client.send_message(message)
        return

    with smtplib.SMTP(settings.host, settings.port, timeout=30) as client:
        client.ehlo()
        if settings.security == "starttls":
            client.starttls(context=context)
            client.ehlo()
        if settings.username:
            client.login(settings.username, settings.password)
        client.send_message(message)
