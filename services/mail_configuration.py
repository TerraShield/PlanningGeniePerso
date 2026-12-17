"""Exchange SMTP configuration stored in SQLite with Windows machine DPAPI protection."""

import base64
import json
import ctypes
import os
import re
import sqlite3
from datetime import datetime, timezone


EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+$")
_ENTROPY = b"PlanningGenie:SystemMailConfig:v1"


def _dpapi_transform(value: bytes, *, decrypt: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("La protection DPAPI des identifiants SMTP nécessite Windows.")
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    def blob(data: bytes):
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        return DATA_BLOB(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer

    source, source_buffer = blob(value)
    entropy, entropy_buffer = blob(_ENTROPY)
    output = DATA_BLOB()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        function = crypt32.CryptUnprotectData
        function.argtypes = [ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(DATA_BLOB)]
        ok = function(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0x1, ctypes.byref(output))
    else:
        function = crypt32.CryptProtectData
        function.argtypes = [ctypes.POINTER(DATA_BLOB), ctypes.c_wchar_p, ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(DATA_BLOB)]
        ok = function(ctypes.byref(source), "PlanningGenie SMTP credentials", ctypes.byref(entropy), None, None, 0x5, ctypes.byref(output))
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(output.pbData)


def protect_password(password: str) -> str:
    if not password:
        return ""
    return base64.b64encode(_dpapi_transform(password.encode("utf-8"), decrypt=False)).decode("ascii")


def unprotect_password(ciphertext: str | None) -> str | None:
    if not ciphertext:
        return None
    raw = base64.b64decode(ciphertext, validate=True)
    return _dpapi_transform(raw, decrypt=True).decode("utf-8")


def _row(conn: sqlite3.Connection):
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='system_mail_config'").fetchone()
    if not exists:
        return None
    return conn.execute(
        """SELECT smtp_host,smtp_port,smtp_security,sender_address,auth_enabled,
                  smtp_username,smtp_password_encrypted,updated_at
           FROM system_mail_config WHERE id=1"""
    ).fetchone()


def get_mail_config(conn: sqlite3.Connection) -> dict:
    row = _row(conn)
    if row is None:
        return {
            "smtp_host": "", "smtp_port": 25, "smtp_security": "none",
            "sender_address": "", "auth_enabled": False, "smtp_username": "",
            "password_configured": False, "updated_at": None,
        }
    return {
        "smtp_host": row[0], "smtp_port": int(row[1]), "smtp_security": row[2],
        "sender_address": row[3], "auth_enabled": bool(row[4]),
        "smtp_username": row[5], "password_configured": bool(row[6]),
        "updated_at": row[7],
    }


def get_runtime_mail_config(conn: sqlite3.Connection) -> dict:
    row = _row(conn)
    if row is None:
        return {}
    password = unprotect_password(row[6]) if row[6] else None
    return {
        "host": row[0], "port": int(row[1]), "security": row[2],
        "sender": row[3], "username": row[5] if row[4] else None,
        "password": password if row[4] else None,
    }


def save_mail_config(conn: sqlite3.Connection, payload: dict, actor_id: int) -> dict:
    host = str(payload.get("smtp_host", "")).strip()
    port = int(payload.get("smtp_port", 25))
    security = str(payload.get("smtp_security", "none")).strip().lower()
    sender = str(payload.get("sender_address", "")).strip()
    auth_enabled = bool(payload.get("auth_enabled", False))
    username = str(payload.get("smtp_username", "")).strip()
    password = payload.get("smtp_password")
    if not host or len(host) > 253 or any(ch.isspace() for ch in host):
        raise ValueError("Nom du serveur Exchange invalide.")
    if not 1 <= port <= 65535:
        raise ValueError("Le port SMTP doit être compris entre 1 et 65535.")
    if security not in {"starttls", "ssl", "none"}:
        raise ValueError("Mode de sécurité SMTP invalide.")
    if not EMAIL_RE.fullmatch(sender):
        raise ValueError("L'adresse d'expédition est invalide.")
    if auth_enabled and (not username or len(username) > 254):
        raise ValueError("L'identifiant SMTP est obligatoire lorsque l'authentification est activée.")
    if auth_enabled and security == "none":
        raise ValueError("L'authentification SMTP exige STARTTLS ou SSL.")
    current_public = get_mail_config(conn)
    current = _row(conn)
    existing_ciphertext = current[6] if current else None
    if auth_enabled:
        if password:
            encrypted = protect_password(str(password))
        elif existing_ciphertext:
            encrypted = existing_ciphertext
        else:
            raise ValueError("Le mot de passe SMTP est obligatoire lors du premier enregistrement.")
    else:
        encrypted = None
    conn.execute(
        """INSERT INTO system_mail_config
           (id,smtp_host,smtp_port,smtp_security,sender_address,auth_enabled,
            smtp_username,smtp_password_encrypted,updated_at,updated_by)
           VALUES(1,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             smtp_host=excluded.smtp_host,smtp_port=excluded.smtp_port,
             smtp_security=excluded.smtp_security,sender_address=excluded.sender_address,
             auth_enabled=excluded.auth_enabled,smtp_username=excluded.smtp_username,
             smtp_password_encrypted=excluded.smtp_password_encrypted,
             updated_at=excluded.updated_at,updated_by=excluded.updated_by""",
        (host, port, security, sender, int(auth_enabled), username, encrypted,
         datetime.now(timezone.utc).isoformat(timespec="seconds"), actor_id),
    )
    updated = get_mail_config(conn)
    conn.execute(
        """INSERT INTO historique_audit
           (id_auteur,type_action,cible_table,anciennes_valeurs,nouvelles_valeurs,details)
           VALUES(?, 'MODIFICATION_RELAIS_EXCHANGE', 'system_mail_config', ?, ?, ?)""",
        (actor_id, json.dumps(current_public, ensure_ascii=False),
         json.dumps(updated, ensure_ascii=False),
         "Configuration du relais Exchange modifiée (aucun secret dans la trace)."),
    )
    return updated
