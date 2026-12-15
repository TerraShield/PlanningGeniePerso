"""Read model for the administrative dashboard."""

import sqlite3
from datetime import date


def build_admin_dashboard(conn: sqlite3.Connection) -> dict:
    """Build the existing Admin dashboard payload using the caller's connection."""
    agents = [dict(r) for r in conn.execute(
        """SELECT a.id_agent, a.matricule, a.login_windows, a.nom, a.prenom,
                  a.id_grade, g.code_grade, g.libelle AS libelle_grade,
                  g.categorie AS categorie_grade, g.ordre_hierarchique AS ordre_grade,
                  a.email, COALESCE(a.actif, 1) AS actif, a.id_role, a.id_service, a.id_responsable_n1,
                  COALESCE(r.code_role, 'AGENT') AS code_role, COALESCE(r.libelle, 'Agent') AS libelle_role, s.nom_service,
                  s.code_section, n1.nom AS n1_nom, n1.prenom AS n1_prenom,
                  (n1.nom || ' ' || n1.prenom) AS superieur_n1
           FROM agents a LEFT JOIN grades g ON g.id_grade=a.id_grade
           LEFT JOIN roles r ON r.id_role=a.id_role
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
