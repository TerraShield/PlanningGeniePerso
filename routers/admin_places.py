"""Admin routes for authorized locations."""

import sqlite3
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException

from db.connection import DatabaseConnectionManager
from routers.admin_common import PlaceCreate, PlaceUpdate, _audit, _require_admin


def build_admin_places_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/api/admin/lieux", status_code=201)
    def create_place(payload: PlaceCreate, agent: dict = Depends(get_current_agent),
                     db: DatabaseConnectionManager = Depends(get_db_manager)):
        label = payload.libelle.strip()
        if not label:
            raise HTTPException(status_code=400, detail="Le libellé est obligatoire.")
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            try:
                cur = conn.execute("INSERT INTO lieux_autorises(libelle, actif) VALUES (?, 1)", (label,))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="Ce lieu existe déjà.")
            place_id = int(cur.lastrowid)
            _audit(conn, actor, "CREATION_LIEU", "lieux_autorises", place_id, None,
                   {"libelle": label, "actif": 1}, "Création d'un lieu autorisé.")
            return {"id_lieu": place_id, "libelle": label, "actif": True}

    @router.patch("/api/admin/lieux/{id_lieu}")
    def update_place(id_lieu: int, payload: PlaceUpdate,
                     agent: dict = Depends(get_current_agent),
                     db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT id_lieu, libelle, actif FROM lieux_autorises WHERE id_lieu=?", (id_lieu,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Lieu introuvable.")
            old = dict(row)
            label = payload.libelle.strip() if payload.libelle is not None else old["libelle"]
            if not label:
                raise HTTPException(status_code=400, detail="Le libellé ne peut pas être vide.")
            active = int(payload.actif) if payload.actif is not None else int(old["actif"])
            try:
                conn.execute("UPDATE lieux_autorises SET libelle=?, actif=? WHERE id_lieu=?", (label, active, id_lieu))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="Un autre lieu porte déjà ce libellé.")
            updated_positions = 0
            if payload.libelle is not None and payload.update_positions and label != old["libelle"]:
                cur = conn.execute(
                    "UPDATE positions_administratives SET emplacement=?, date_derniere_modif=CURRENT_TIMESTAMP, version=version+1 WHERE emplacement=?",
                    (label, old["libelle"]))
                updated_positions = cur.rowcount
            new = {"id_lieu": id_lieu, "libelle": label, "actif": active}
            _audit(conn, actor, "MODIFICATION_LIEU", "lieux_autorises", id_lieu, old, new,
                   "Modification d'un lieu autorisé.")
            return {"id_lieu": id_lieu, "libelle": label, "actif": bool(active),
                    "positions_mises_a_jour": updated_positions}

    @router.delete("/api/admin/lieux/{id_lieu}")
    def delete_place(id_lieu: int, agent: dict = Depends(get_current_agent),
                     db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            row = conn.execute("SELECT id_lieu, libelle, actif FROM lieux_autorises WHERE id_lieu=?", (id_lieu,)).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Lieu introuvable.")
            count = conn.execute("SELECT COUNT(*) FROM positions_administratives WHERE emplacement=?", (row["libelle"],)).fetchone()[0]
            if count:
                conn.execute("UPDATE lieux_autorises SET actif=0 WHERE id_lieu=?", (id_lieu,))
                mode = "desactivated"
            else:
                conn.execute("DELETE FROM lieux_autorises WHERE id_lieu=?", (id_lieu,))
                mode = "deleted"
            _audit(conn, actor, "SUPPRESSION_LIEU", "lieux_autorises", id_lieu, dict(row),
                   {"mode": mode}, "Suppression ou désactivation d'un lieu.")
            return {"deleted": mode == "deleted", "mode": "desactivated" if mode == "desactivated" else "deleted"}

    return router
