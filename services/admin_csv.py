"""Parsing and validation helpers for the administrative agent CSV import.

This module contains no FastAPI dependencies; database lookups are performed
against the caller's existing transaction connection.
"""

import csv
import io
import re
import unicodedata
import sqlite3


def normalize_csv_value(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def parse_agent_csv(raw: bytes) -> list[dict]:
    """Decode CSV bytes, detect the delimiter and normalize row keys."""
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Le fichier CSV doit être encodé en UTF-8.") from exc

    sample = "\n".join(decoded.splitlines()[:10])
    delimiter = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("En-têtes CSV introuvables.")

    headers = {normalize_csv_value(header) for header in reader.fieldnames if header}
    if not ({"login_windows", "login"} & headers) or "nom" not in headers or "prenom" not in headers:
        raise ValueError("Colonnes obligatoires : login_windows (ou login), nom, prenom.")

    rows = []
    for line_no, raw_row in enumerate(reader, start=2):
        row = {
            normalize_csv_value(key): (value or "").strip()
            for key, value in raw_row.items()
            if key
        }
        rows.append((line_no, row))
    return rows


def stage_agent_import(rows: list[dict], conn: sqlite3.Connection) -> tuple[list[dict], list[str]]:
    """Resolve role/service/N+1 references and validate rows without writing."""
    def norm(value):
        return normalize_csv_value(value)

    roles = {}
    for row in conn.execute("SELECT id_role, code_role, libelle FROM roles"):
        for value in (row["code_role"], row["libelle"], str(row["id_role"])):
            roles[norm(value)] = int(row["id_role"])
    default_role = roles.get("agent")

    services = {}
    for row in conn.execute("SELECT id_service, nom_service, code_section FROM services"):
        for value in (row["nom_service"], row["code_section"], str(row["id_service"])):
            if value:
                services[norm(value)] = int(row["id_service"])

    n1_lookup = {}
    for row in conn.execute("SELECT id_agent, login_windows, matricule, nom, prenom FROM agents"):
        for value in (
            row["login_windows"],
            row["matricule"],
            f'{row["nom"] or ""} {row["prenom"] or ""}',
            f'{row["prenom"] or ""} {row["nom"] or ""}',
        ):
            if value:
                n1_lookup.setdefault(norm(value), int(row["id_agent"]))

    staged = []
    errors = []
    seen_logins = set()
    for line_no, row in rows:
        if not any(row.values()):
            continue
        login = row.get("login_windows") or row.get("login") or ""
        nom, prenom = row.get("nom", ""), row.get("prenom", "")
        if not login or not nom or not prenom:
            errors.append(f"Ligne {line_no} : login_windows, nom et prenom sont obligatoires.")
            continue

        key = norm(login)
        if key in seen_logins:
            errors.append(f"Ligne {line_no} : login dupliqué dans le fichier ({login}).")
            continue
        seen_logins.add(key)

        role_raw = row.get("code_role") or row.get("role") or row.get("profil") or row.get("id_role") or ""
        role_id = roles.get(norm(role_raw)) if role_raw else default_role
        if role_id is None:
            errors.append(f"Ligne {line_no} : rôle inconnu ({role_raw}).")
            continue

        service_raw = row.get("code_section") or row.get("section") or row.get("service") or row.get("id_service") or ""
        service_id = services.get(norm(service_raw)) if service_raw else None
        if service_raw and service_id is None:
            errors.append(f"Ligne {line_no} : service/section inconnu ({service_raw}).")
            continue

        n1_raw = row.get("responsable_n1") or row.get("superieur_n1") or row.get("n1") or row.get("id_responsable_n1") or ""
        n1_id = n1_lookup.get(norm(n1_raw)) if n1_raw else None
        if n1_raw and n1_id is None:
            errors.append(f"Ligne {line_no} : responsable N+1 introuvable ({n1_raw}).")
            continue

        actif_raw = norm(row.get("actif") or "1")
        actif = 0 if actif_raw in {"0", "false", "non", "inactif"} else 1
        staged.append({
            "login": login,
            "nom": nom,
            "prenom": prenom,
            "matricule": row.get("matricule") or None,
            "email": row.get("email") or None,
            "role_id": role_id,
            "service_id": service_id,
            "n1_id": n1_id,
            "actif": actif,
        })

    return staged, errors
