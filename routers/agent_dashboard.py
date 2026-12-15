"""Agent dashboard HTTP endpoint."""

import sqlite3
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query

from auth.dependencies import get_current_agent, get_db_manager
from db.connection import DatabaseConnectionManager


def build_agent_dashboard_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/agent/dashboard")
    def get_agent_dashboard(
        month: Optional[str] = Query(default=None, description="Format YYYY-MM"),
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        today = date.today()
        if month:
            year, m = map(int, month.split("-"))
        else:
            year, m = today.year, today.month
    
        month_start = date(year, m, 1).isoformat()
        month_end = date(year + 1, 1, 1).isoformat() if m == 12 else date(year, m + 1, 1).isoformat()
    
        n1_full_name = (
            f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
            or None
        )
        user_payload = {k: v for k, v in agent.items() if k != "_session_info"}
        user_payload["responsable_n1_nom"] = n1_full_name
        user_payload["responsable_n1"] = {
            "id_agent": agent.get("id_responsable_n1"),
            "nom_complet": n1_full_name,
        }
    
        with db_manager.connect() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
    
            types_positions = [
                dict(r)
                for r in cur.execute(
                    """
                    SELECT tp.id_type_position,
                           tp.code_type,
                           tp.libelle,
                           tp.categorie,
                           COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                           tp.couleur_hex AS couleur_hex_defaut,
                           CASE WHEN pca.id_agent IS NULL THEN 0 ELSE 1 END AS couleur_personnalisee,
                           tp.compte_rationnaire,
                           tp.necessite_validation,
                           tp.id_workflow_defaut
                    FROM types_positions tp
                    LEFT JOIN preferences_couleurs_agent pca
                      ON pca.id_type_position = tp.id_type_position
                     AND pca.id_agent = ?
                    WHERE tp.actif = 1
                      AND UPPER(tp.code_type) NOT LIKE '%CONGE%'
                      AND UPPER(tp.code_type) NOT LIKE '%RTT%'
                      AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                      AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                      AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%CONGE%'
                      AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%RTT%'
                      AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%A REVOIR%'
                      AND UPPER(COALESCE(tp.categorie, '')) NOT LIKE '%A_REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                    ORDER BY tp.id_type_position;
                    """,
                    (agent["id_agent"],),
                ).fetchall()
            ]
    
            positions = [
                dict(r)
                for r in cur.execute(
                    """
                    SELECT p.id_position,
                           p.version,
                           p.id_agent,
                           p.id_type_position,
                           tp.code_type,
                           tp.libelle AS type_libelle,
                           tp.categorie,
                           COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                           p.date_debut,
                           p.demi_journee_debut,
                           p.date_fin,
                           p.demi_journee_fin,
                           p.motif,
                           p.emplacement,
                           p.statut_global,
                           p.etape_courante,
                           p.date_saisie
                    FROM positions_administratives p
                    JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                    LEFT JOIN preferences_couleurs_agent pca
                      ON pca.id_type_position = tp.id_type_position
                     AND pca.id_agent = p.id_agent
                    WHERE p.id_agent = ?
                      AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                          'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                          'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                      )
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                      AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                      AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                      AND (
                          NOT (
                              UPPER(tp.code_type) LIKE '%EXCEP%'
                              OR UPPER(COALESCE(tp.categorie, '')) LIKE '%EXCEP%'
                              OR UPPER(tp.libelle) LIKE '%EXCEPTIONNEL%'
                          )
                          OR UPPER(TRIM(COALESCE(p.statut_global, ''))) IN (
                              'VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE'
                          )
                      )
                    ORDER BY p.date_debut DESC, p.id_position DESC;
                    """,
                    (agent["id_agent"],),
                ).fetchall()
            ]
    
            planning_rows = [
                dict(r)
                for r in cur.execute(
                    """
                    SELECT p.id_position,
                           p.version,
                           p.id_type_position,
                           tp.code_type,
                           tp.libelle,
                           tp.categorie,
                           COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                           p.date_debut,
                           p.demi_journee_debut,
                           p.date_fin,
                           p.demi_journee_fin,
                           p.statut_global,
                           p.motif,
                           p.emplacement
                    FROM positions_administratives p
                    JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                    LEFT JOIN preferences_couleurs_agent pca
                      ON pca.id_type_position = tp.id_type_position
                     AND pca.id_agent = p.id_agent
                    WHERE p.id_agent = ?
                      AND p.date_debut < ?
                      AND p.date_fin >= ?
                      AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                          'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                          'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                      )
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                      AND UPPER(tp.code_type) NOT LIKE '%A REVOIR%'
                      AND UPPER(tp.code_type) NOT LIKE '%A_REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%À REVOIR%'
                      AND UPPER(tp.libelle) NOT LIKE '%A REVOIR%'
                      AND (
                          NOT (
                              UPPER(tp.code_type) LIKE '%EXCEP%'
                              OR UPPER(COALESCE(tp.categorie, '')) LIKE '%EXCEP%'
                              OR UPPER(tp.libelle) LIKE '%EXCEPTIONNEL%'
                          )
                          OR UPPER(TRIM(COALESCE(p.statut_global, ''))) IN (
                              'VALIDE', 'VALIDEE', 'VALIDÉ', 'VALIDÉE'
                          )
                      )
                    ORDER BY p.date_debut, p.id_position;
                    """,
                    (agent["id_agent"], month_end, month_start),
                ).fetchall()
            ]
    
            absence_requests = [
                dict(r)
                for r in cur.execute(
                    """
                    SELECT p.id_position,
                           p.version,
                           p.id_agent,
                           p.id_type_position,
                           tp.code_type,
                           tp.libelle AS type_libelle,
                           tp.categorie,
                           COALESCE(pca.couleur_hex, tp.couleur_hex) AS couleur_hex,
                           p.date_debut,
                           p.demi_journee_debut,
                           p.date_fin,
                           p.demi_journee_fin,
                           p.motif,
                           p.statut_global,
                           p.etape_courante,
                           p.date_saisie
                    FROM positions_administratives p
                    JOIN types_positions tp ON p.id_type_position = tp.id_type_position
                    LEFT JOIN preferences_couleurs_agent pca
                      ON pca.id_type_position = tp.id_type_position
                     AND pca.id_agent = p.id_agent
                    WHERE p.id_agent = ?
                      AND (
                          UPPER(COALESCE(tp.categorie, '')) LIKE '%ABS%'
                          OR UPPER(COALESCE(tp.code_type, '')) LIKE '%ABS%'
                      )
                      AND UPPER(TRIM(COALESCE(p.statut_global, ''))) NOT IN (
                          'REFUSE', 'REFUSEE', 'REFUSÉ', 'REFUSÉE',
                          'ANNULE', 'ANNULEE', 'ANNULÉ', 'ANNULÉE'
                      )
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%A REVOIR%'
                      AND UPPER(COALESCE(p.statut_global, '')) NOT LIKE '%À REVOIR%'
                    ORDER BY p.date_debut DESC, p.id_position DESC;
                    """,
                    (agent["id_agent"],),
                ).fetchall()
            ]
    
        return {
            "month": f"{year:04d}-{m:02d}",
            "user": user_payload,
            "types_positions": types_positions,
            "positions": positions,
            "planning": planning_rows,
            "absence_requests": absence_requests,
        }

    return router
