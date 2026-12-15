"""Administration API adapted to the application's session and database architecture."""
import json
import sqlite3
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from db.connection import DatabaseConnectionManager


class PlaceCreate(BaseModel):
    libelle: str = Field(min_length=1, max_length=120)


class PlaceUpdate(BaseModel):
    libelle: Optional[str] = Field(default=None, min_length=1, max_length=120)
    actif: Optional[bool] = None
    update_positions: bool = False


class RoleUpdate(BaseModel):
    code_role: str = Field(min_length=1, max_length=80)


class ForcePosition(BaseModel):
    id_agent: int = Field(gt=0)
    id_type_position: int = Field(gt=0)
    date_debut: date
    date_fin: date
    motif: Optional[str] = Field(default=None, max_length=500)


def _require_admin(conn: sqlite3.Connection, agent: dict) -> int:
    row = conn.execute(
        """SELECT a.id_agent, r.code_role, COALESCE(r.acces_admin, 0) AS acces_admin
           FROM agents a LEFT JOIN roles r ON r.id_role = a.id_role
           WHERE a.id_agent = ? AND COALESCE(a.actif, 1) = 1""",
        (int(agent["id_agent"]),),
    ).fetchone()
    if row is None or (str(row["code_role"] or "").upper() != "ADMIN" and not row["acces_admin"]):
        raise HTTPException(status_code=403, detail="Accès administrateur requis.")
    return int(row["id_agent"])


def _audit(conn, actor_id: int, action: str, table: str, target_id: Optional[int],
           old: Optional[dict], new: Optional[dict], details: str) -> None:
    conn.execute(
        """INSERT INTO historique_audit
           (id_auteur, type_action, cible_table, id_enregistrement_cible,
            anciennes_valeurs, nouvelles_valeurs, details)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (actor_id, action, table, target_id,
         json.dumps(old, ensure_ascii=False) if old is not None else None,
         json.dumps(new, ensure_ascii=False) if new is not None else None,
         details),
    )


def build_admin_router(*, get_db_manager: Callable, get_current_agent: Callable) -> APIRouter:
    router = APIRouter()

    @router.get("/api/admin/dashboard")
    def admin_dashboard(agent: dict = Depends(get_current_agent),
                        db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect() as conn:
            _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            agents = [dict(r) for r in conn.execute(
                """SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
                          a.email, a.actif, a.id_role, a.id_service, a.id_responsable_n1,
                          r.code_role, r.libelle AS role, s.nom_service,
                          s.code_section, n1.nom AS n1_nom, n1.prenom AS n1_prenom
                   FROM agents a LEFT JOIN roles r ON r.id_role=a.id_role
                   LEFT JOIN services s ON s.id_service=a.id_service
                   LEFT JOIN agents n1 ON n1.id_agent=a.id_responsable_n1
                   ORDER BY a.nom, a.prenom"""
            ).fetchall()]
            services = [dict(r) for r in conn.execute(
                "SELECT id_service, nom_service, code_section, id_service_parent FROM services ORDER BY nom_service"
            ).fetchall()]
            roles = [dict(r) for r in conn.execute(
                "SELECT id_role, code_role, libelle, peut_valider, vue_globale, acces_admin FROM roles ORDER BY libelle"
            ).fetchall()]
            types_positions = [dict(r) for r in conn.execute(
                """SELECT id_type_position, code_type, libelle, categorie, couleur_hex,
                          compte_rationnaire, necessite_validation, actif
                   FROM types_positions ORDER BY libelle"""
            ).fetchall()]
            lieux = [dict(r) for r in conn.execute(
                "SELECT id_lieu, libelle, actif FROM lieux_autorises ORDER BY libelle"
            ).fetchall()]
            absence_requests = [dict(r) for r in conn.execute(
                """SELECT p.id_position, p.id_agent, p.date_debut, p.date_fin, p.statut_global,
                          p.motif, a.nom, a.prenom, t.libelle AS type_position
                   FROM positions_administratives p
                   JOIN agents a ON a.id_agent=p.id_agent
                   JOIN types_positions t ON t.id_type_position=p.id_type_position
                   WHERE p.statut_global IN ('EN_ATTENTE','A_REVOIR')
                   ORDER BY p.date_debut DESC LIMIT 500"""
            ).fetchall()]
            audit = [dict(r) for r in conn.execute(
                """SELECT h.id_historique, h.date_action, h.type_action, h.cible_table,
                          h.id_enregistrement_cible, h.details, h.anciennes_valeurs,
                          h.nouvelles_valeurs, a.nom, a.prenom
                   FROM historique_audit h LEFT JOIN agents a ON a.id_agent=h.id_auteur
                   ORDER BY h.id_historique DESC LIMIT 500"""
            ).fetchall()]
            today = date.today().isoformat()
            kpis = {
                "vue_globale_effectifs": len([a for a in agents if a["actif"]]),
                "en_conges": conn.execute(
                    """SELECT COUNT(DISTINCT id_agent) FROM positions_administratives
                       WHERE statut_global='VALIDE' AND date_debut<=? AND date_fin>=?
                       AND id_type_position IN (SELECT id_type_position FROM types_positions WHERE categorie='ABSENCE_EXCEPTIONNELLE')""",
                    (today, today)).fetchone()[0],
                "en_mission": conn.execute(
                    """SELECT COUNT(DISTINCT id_agent) FROM positions_administratives
                       WHERE statut_global='VALIDE' AND date_debut<=? AND date_fin>=?
                       AND id_type_position IN (SELECT id_type_position FROM types_positions WHERE categorie='ACTIVITE_EXT')""",
                    (today, today)).fetchone()[0],
                "absent_exceptionnel": conn.execute(
                    """SELECT COUNT(DISTINCT id_agent) FROM positions_administratives
                       WHERE statut_global='VALIDE' AND date_debut<=? AND date_fin>=?
                       AND id_type_position IN (SELECT id_type_position FROM types_positions WHERE code_type='ABS_EXCEP')""",
                    (today, today)).fetchone()[0],
            }
            return {"kpis": kpis, "agents": agents, "services": services,
                    "roles": roles, "types_positions": types_positions, "lieux": lieux,
                    "absence_requests": absence_requests, "audit": audit, "rationnaire_s1": []}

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

    @router.patch("/api/admin/agents/{id_agent}/role")
    def update_agent_role(id_agent: int, payload: RoleUpdate,
                          agent: dict = Depends(get_current_agent),
                          db: DatabaseConnectionManager = Depends(get_db_manager)):
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            target = conn.execute(
                "SELECT id_agent, id_role, login_windows FROM agents WHERE id_agent=? AND COALESCE(actif,1)=1",
                (id_agent,)).fetchone()
            role = conn.execute("SELECT id_role, code_role FROM roles WHERE UPPER(code_role)=UPPER(?)", (payload.code_role.strip(),)).fetchone()
            if target is None or role is None:
                raise HTTPException(status_code=404, detail="Agent actif ou rôle introuvable.")
            old = dict(target)
            conn.execute("UPDATE agents SET id_role=? WHERE id_agent=?", (role["id_role"], id_agent))
            _audit(conn, actor, "MODIFICATION_ROLE_AGENT", "agents", id_agent, old,
                   {"id_agent": id_agent, "id_role": role["id_role"], "code_role": role["code_role"]},
                   "Modification du rôle d'un agent.")
            return {"updated": True, "id_agent": id_agent, "code_role": role["code_role"]}

    @router.post("/api/admin/positions/force", status_code=201)
    def force_position(payload: ForcePosition, agent: dict = Depends(get_current_agent),
                       db: DatabaseConnectionManager = Depends(get_db_manager)):
        if payload.date_fin < payload.date_debut:
            raise HTTPException(status_code=400, detail="La date de fin précède la date de début.")
        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
            target = conn.execute("SELECT id_agent FROM agents WHERE id_agent=? AND COALESCE(actif,1)=1", (payload.id_agent,)).fetchone()
            typ = conn.execute("SELECT id_type_position, code_type FROM types_positions WHERE id_type_position=? AND COALESCE(actif,1)=1", (payload.id_type_position,)).fetchone()
            if target is None or typ is None:
                raise HTTPException(status_code=404, detail="Agent ou type de position introuvable/inactif.")
            cur = conn.execute(
                """INSERT INTO positions_administratives
                   (id_agent,id_type_position,date_debut,date_fin,motif,statut_global,saisi_par)
                   VALUES (?,?,?,?,?,'VALIDE',?)""",
                (payload.id_agent,payload.id_type_position,payload.date_debut.isoformat(),
                 payload.date_fin.isoformat(),payload.motif or "Saisie / forçage Administrateur",actor))
            position_id = int(cur.lastrowid)
            _audit(conn, actor, "FORCAGE_POSITION_ADMIN", "positions_administratives", position_id,
                   None, {"id_agent":payload.id_agent,"id_type_position":payload.id_type_position,
                          "date_debut":payload.date_debut.isoformat(),"date_fin":payload.date_fin.isoformat(),
                          "statut_global":"VALIDE"}, "Position créée directement par l'administration.")
            return {"created": True, "id_position": position_id}

    return router
