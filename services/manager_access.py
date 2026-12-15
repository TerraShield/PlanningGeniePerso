"""Authorization helpers for Manager operations.

The scope is resolved from the database for every request. Client-supplied agent
or position identifiers are never treated as proof of team membership.
"""

import sqlite3
from datetime import date
from typing import Iterable, Optional


class ManagerAccessError(Exception):
    """Expected authorization failure with an HTTP-compatible status code."""

    def __init__(self, detail: str, status_code: int = 403) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def resolve_manager_access(
    conn: sqlite3.Connection,
    actor_id: int,
    today: Optional[date] = None,
) -> dict:
    """Resolve the actor's current Manager scope and action-specific rights.

    MANAGER and ADMIN roles can validate and edit their own direct team.
    A role with only peut_valider can validate, but cannot edit planning.
    A delegated user receives only the permissions explicitly granted by the
    single active delegation. Ambiguous active delegations fail closed.
    """
    conn.row_factory = sqlite3.Row
    actor = conn.execute(
        """
        SELECT a.id_agent, a.id_responsable_n1,
               COALESCE(r.code_role, 'AGENT') AS code_role,
               COALESCE(r.peut_valider, 0) AS peut_valider,
               COALESCE(r.acces_admin, 0) AS acces_admin
        FROM agents a
        LEFT JOIN roles r ON r.id_role = a.id_role
        WHERE a.id_agent = ? AND COALESCE(a.actif, 1) = 1;
        """,
        (actor_id,),
    ).fetchone()
    if actor is None:
        raise ManagerAccessError("Compte agent inconnu ou inactif.", 403)

    role_code = str(actor["code_role"] or "").strip().upper()
    direct_manager = role_code in ("MANAGER", "ADMIN") or bool(actor["acces_admin"])
    if direct_manager or bool(actor["peut_valider"]):
        return {
            "id_titulaire": int(actor["id_agent"]),
            "id_suppleance": None,
            "delegated": False,
            "can_validate": True,
            "can_edit_planning": direct_manager,
        }

    day = (today or date.today()).isoformat()
    rows = conn.execute(
        """
        SELECT s.id_suppleance, s.id_titulaire,
               COALESCE(s.deleguer_validation, 1) AS deleguer_validation,
               COALESCE(s.deleguer_planning, 1) AS deleguer_planning
        FROM suppleances s
        JOIN agents titular ON titular.id_agent = s.id_titulaire
        WHERE s.id_suppleant = ?
          AND COALESCE(s.actif, 1) = 1
          AND COALESCE(titular.actif, 1) = 1
          AND s.date_debut <= ?
          AND s.date_fin >= ?
          AND (
              COALESCE(s.deleguer_validation, 1) = 1
              OR COALESCE(s.deleguer_planning, 1) = 1
          )
        ORDER BY s.id_suppleance;
        """,
        (actor_id, day, day),
    ).fetchall()

    if len(rows) > 1:
        raise ManagerAccessError(
            "Plusieurs suppléances actives définissent des périmètres différents. "
            "L'accès Manager est suspendu jusqu'à résolution de l'ambiguïté.",
            409,
        )
    if not rows:
        raise ManagerAccessError(
            "Accès réservé aux managers, administrateurs ou suppléants actifs.",
            403,
        )

    delegation = rows[0]
    return {
        "id_titulaire": int(delegation["id_titulaire"]),
        "id_suppleance": int(delegation["id_suppleance"]),
        "delegated": True,
        "can_validate": bool(delegation["deleguer_validation"]),
        "can_edit_planning": bool(delegation["deleguer_planning"]),
    }


def require_manager_permission(access: dict, permission: str) -> None:
    """Require one of the explicit Manager capabilities."""
    if permission not in ("can_validate", "can_edit_planning"):
        raise ValueError(f"Unknown Manager permission: {permission}")
    if not access.get(permission):
        messages = {
            "can_validate": "Votre accès Manager n'autorise pas la validation des demandes.",
            "can_edit_planning": "Votre accès Manager n'autorise pas la modification du planning.",
        }
        raise ManagerAccessError(messages[permission], 403)


def agent_belongs_to_manager_scope(
    conn: sqlite3.Connection,
    id_titulaire: int,
    id_agent: int,
) -> bool:
    row = conn.execute(
        """
        SELECT 1
        FROM agents
        WHERE id_agent = ?
          AND COALESCE(actif, 1) = 1
          AND id_responsable_n1 = ?
        LIMIT 1;
        """,
        (id_agent, id_titulaire),
    ).fetchone()
    return row is not None


def require_agent_in_manager_scope(
    conn: sqlite3.Connection,
    id_titulaire: int,
    id_agent: int,
) -> None:
    if not agent_belongs_to_manager_scope(conn, id_titulaire, id_agent):
        raise ManagerAccessError(
            "L'agent ciblé ne fait pas partie de votre équipe ou est inactif.",
            404,
        )


def require_position_in_manager_scope(
    conn: sqlite3.Connection,
    id_titulaire: int,
    id_position: int,
) -> dict:
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT p.*
        FROM positions_administratives p
        JOIN agents a ON a.id_agent = p.id_agent
        WHERE p.id_position = ?
          AND COALESCE(a.actif, 1) = 1
          AND a.id_responsable_n1 = ?
        LIMIT 1;
        """,
        (id_position, id_titulaire),
    ).fetchone()
    if row is None:
        raise ManagerAccessError(
            "Position introuvable dans votre périmètre d'équipe.",
            404,
        )
    return dict(row)


def validate_manager_agent_ids(
    conn: sqlite3.Connection,
    id_titulaire: int,
    requested_ids: Iterable[int],
) -> list[int]:
    """Validate every requested target; reject duplicates and out-of-scope IDs."""
    ids = list(requested_ids)
    if len(ids) != len(set(ids)):
        raise ManagerAccessError("La liste des agents contient des doublons.", 400)
    if not ids:
        raise ManagerAccessError("Aucun agent sélectionné.", 400)

    placeholders = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT id_agent
        FROM agents
        WHERE id_agent IN ({placeholders})
          AND COALESCE(actif, 1) = 1
          AND id_responsable_n1 = ?;
        """,
        (*ids, id_titulaire),
    ).fetchall()
    allowed = {int(row[0]) for row in rows}
    if allowed != set(ids):
        raise ManagerAccessError(
            "La sélection contient un agent hors de votre équipe ou inactif.",
            404,
        )
    return ids
