"""Administration API adapted to the application's session and database architecture."""
import csv
import io
import json
import re
import sqlite3
import unicodedata
from datetime import date
from typing import Callable, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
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
                          a.email, COALESCE(a.actif, 1) AS actif, a.id_role, a.id_service, a.id_responsable_n1,
                          COALESCE(r.code_role, 'AGENT') AS code_role, COALESCE(r.libelle, 'Agent') AS libelle_role, s.nom_service,
                          s.code_section, n1.nom AS n1_nom, n1.prenom AS n1_prenom,
                          (n1.nom || ' ' || n1.prenom) AS superieur_n1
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
                """SELECT p.id_position, p.id_agent, a.nom AS agent_nom, a.prenom AS agent_prenom,
                          a.login_windows, t.code_type, t.libelle AS type_libelle, t.categorie,
                          p.date_debut, p.date_fin, p.motif, p.statut_global,
                          p.date_saisie, p.date_derniere_modif,
                          v.nom AS valideur_nom, v.prenom AS valideur_prenom
                   FROM positions_administratives p
                   JOIN agents a ON a.id_agent=p.id_agent
                   JOIN types_positions t ON t.id_type_position=p.id_type_position
                   LEFT JOIN validations_suivi vs ON vs.id_position=p.id_position
                     AND vs.ordre_etape=COALESCE(p.etape_courante,1)
                   LEFT JOIN agents v ON v.id_agent=vs.id_valideur_effectif
                   WHERE (UPPER(COALESCE(t.categorie,'')) LIKE '%ABS%'
                     OR UPPER(COALESCE(t.code_type,'')) LIKE '%ABS%'
                     OR UPPER(COALESCE(t.libelle,'')) LIKE '%ABSENCE%'
                     OR UPPER(COALESCE(t.libelle,'')) LIKE '%PERMISSION%'
                     OR UPPER(COALESCE(t.libelle,'')) LIKE '%CONG%'
                     OR UPPER(COALESCE(t.libelle,'')) LIKE '%RTT%')
                   ORDER BY COALESCE(p.date_derniere_modif,p.date_saisie) DESC, p.id_position DESC
                   LIMIT 50"""
            ).fetchall()]
            audit = [dict(r) for r in conn.execute(
                """SELECT h.id_historique, h.date_action, h.type_action, h.cible_table,
                          h.id_enregistrement_cible, h.details, h.anciennes_valeurs,
                          h.nouvelles_valeurs, a.nom AS auteur_nom, a.prenom AS auteur_prenom
                   FROM historique_audit h LEFT JOIN agents a ON a.id_agent=h.id_auteur
                   ORDER BY h.id_historique DESC LIMIT 500"""
            ).fetchall()]
            today = date.today().isoformat()
            active_positions = conn.execute(
                """SELECT p.id_agent, UPPER(COALESCE(t.code_type,'')) AS code_type,
                          UPPER(COALESCE(t.categorie,'')) AS categorie,
                          UPPER(COALESCE(t.libelle,'')) AS libelle
                   FROM positions_administratives p
                   JOIN agents a ON a.id_agent=p.id_agent
                   JOIN types_positions t ON t.id_type_position=p.id_type_position
                   WHERE COALESCE(a.actif,1)=1 AND p.date_debut<=? AND p.date_fin>=?
                     AND UPPER(TRIM(COALESCE(p.statut_global,''))) NOT IN
                       ('REFUSE','REFUSEE','REFUSÉ','ANNULE','ANNULEE')""",
                (today, today)).fetchall()
            conges_ids, mission_ids, absent_excep_ids = set(), set(), set()
            for row in active_positions:
                agent_id = int(row["id_agent"])
                blob = f'{row["code_type"]} {row["categorie"]} {row["libelle"]}'
                if any(k in blob for k in ("CONGE", "CONGÉ", "RTT", "PERMISSION")):
                    conges_ids.add(agent_id)
                if any(k in blob for k in ("MISSION", "STAGE", "DEPLACEMENT", "DÉPLACEMENT")):
                    mission_ids.add(agent_id)
                if "EXCEPTIONNEL" in blob or "ABS_EXCEPTIONNELLE" in row["code_type"]:
                    absent_excep_ids.add(agent_id)
            kpis = {
                "vue_globale_effectifs": sum(1 for row in agents if row["actif"]),
                "en_conges": len(conges_ids),
                "en_mission": len(mission_ids),
                "absent_exceptionnel": len(absent_excep_ids),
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


    @router.post("/api/admin/agents/import-csv")
    async def import_agents_csv(file: UploadFile = File(...),
                                agent: dict = Depends(get_current_agent),
                                db: DatabaseConnectionManager = Depends(get_db_manager)):
        if not file.filename or not file.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Veuillez sélectionner un fichier .csv.")
        raw = await file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Le fichier CSV dépasse la limite de 5 Mo.")
        if not raw:
            raise HTTPException(status_code=400, detail="Le fichier CSV est vide.")
        try:
            decoded = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Le fichier CSV doit être encodé en UTF-8.")
        sample = "\n".join(decoded.splitlines()[:10])
        delimiter = ";" if sample.count(";") >= sample.count(",") else ","
        reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)
        if not reader.fieldnames:
            raise HTTPException(status_code=400, detail="En-têtes CSV introuvables.")

        def norm(value):
            value = unicodedata.normalize("NFKD", str(value or ""))
            value = "".join(ch for ch in value if not unicodedata.combining(ch))
            return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")

        headers = {norm(h) for h in reader.fieldnames if h}
        if not ({"login_windows", "login"} & headers) or "nom" not in headers or "prenom" not in headers:
            raise HTTPException(status_code=400, detail="Colonnes obligatoires : login_windows (ou login), nom, prenom.")

        with db.connect(immediate=True) as conn:
            actor = _require_admin(conn, agent)
            conn.row_factory = sqlite3.Row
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
                for value in (row["login_windows"], row["matricule"],
                              f'{row["nom"] or ""} {row["prenom"] or ""}',
                              f'{row["prenom"] or ""} {row["nom"] or ""}'):
                    if value:
                        n1_lookup.setdefault(norm(value), int(row["id_agent"]))

            staged = []
            errors = []
            seen_logins = set()
            for line_no, raw_row in enumerate(reader, start=2):
                row = {norm(k): (v or "").strip() for k, v in raw_row.items() if k}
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
                    "login": login, "nom": nom, "prenom": prenom,
                    "matricule": row.get("matricule") or None, "email": row.get("email") or None,
                    "role_id": role_id, "service_id": service_id, "n1_id": n1_id, "actif": actif,
                })
            if errors:
                raise HTTPException(status_code=422, detail={"message": "Import annulé : corrigez les lignes signalées.", "errors": errors[:100]})
            if not staged:
                raise HTTPException(status_code=400, detail="Aucune ligne exploitable dans le fichier CSV.")

            created = updated = 0
            try:
                for row in staged:
                    existing = conn.execute(
                        "SELECT id_agent FROM agents WHERE LOWER(login_windows)=LOWER(?)",
                        (row["login"],)).fetchone()
                    values = (row["matricule"], row["nom"], row["prenom"], row["email"],
                              row["role_id"], row["service_id"], row["n1_id"], row["actif"])
                    if existing:
                        conn.execute(
                            """UPDATE agents SET matricule=COALESCE(?,matricule), nom=?, prenom=?,
                               email=COALESCE(?,email), id_role=?, id_service=?, id_responsable_n1=?,
                               actif=? WHERE id_agent=?""",
                            (*values, int(existing["id_agent"])))
                        updated += 1
                    else:
                        conn.execute(
                            """INSERT INTO agents
                               (matricule,login_windows,nom,prenom,email,id_role,id_service,
                                id_responsable_n1,actif,date_import)
                               VALUES (?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)""",
                            (row["matricule"], row["login"], row["nom"], row["prenom"],
                             row["email"], row["role_id"], row["service_id"], row["n1_id"], row["actif"]))
                        created += 1
            except sqlite3.IntegrityError as exc:
                raise HTTPException(status_code=409, detail=f"Import annulé : conflit de données (login ou matricule unique). {exc}")
            _audit(conn, actor, "IMPORT_CSV", "agents", None, None,
                   {"created": created, "updated": updated, "rows": len(staged)},
                   f"Import CSV atomique ({file.filename}) : {created} création(s), {updated} mise(s) à jour.")
            return {"status": "ok", "created": created, "updated": updated,
                    "created_sections": [], "created_roles": [], "errors": []}

    return router
