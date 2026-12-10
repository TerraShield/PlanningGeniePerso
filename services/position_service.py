import json
import sqlite3
from datetime import date, datetime
from typing import Optional

from repositories.agent_repository import AgentRepository
from repositories.position_repository import PositionRepository


class PositionService:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.position_repo = PositionRepository(conn)
        self.agent_repo = AgentRepository(conn)

    def _resolve_workflow_id(self, default_workflow_id: Optional[int]) -> Optional[int]:
        if default_workflow_id:
            return default_workflow_id
        row = self.conn.execute(
            "SELECT id_workflow FROM workflows WHERE actif = 1 ORDER BY id_workflow LIMIT 1;"
        ).fetchone()
        return row["id_workflow"] if row else None

    def _create_validation_steps(
        self, id_position: int, requester: dict, default_workflow_id: Optional[int]
    ) -> None:
        workflow_id = self._resolve_workflow_id(default_workflow_id)
        if not workflow_id:
            return

        etapes = self.conn.execute(
            """
            SELECT ordre_etape, type_valideur, id_role_cible
            FROM workflow_etapes
            WHERE id_workflow = ?
            ORDER BY ordre_etape;
            """,
            (workflow_id,),
        ).fetchall()

        n1_id = requester.get("id_responsable_n1")
        n2_id = self.agent_repo.get_n2_id(n1_id)

        for etape in etapes:
            valideur_id: Optional[int] = None
            if etape["type_valideur"] == "N+1":
                valideur_id = n1_id
            elif etape["type_valideur"] == "N+2":
                valideur_id = n2_id
            elif etape["type_valideur"] == "ROLE_SPECIFIQUE" and etape["id_role_cible"]:
                valideur_id = self.agent_repo.find_first_active_by_role(etape["id_role_cible"])

            if valideur_id:
                self.conn.execute(
                    """
                    INSERT INTO validations_suivi (
                        id_position, ordre_etape, id_valideur_attendu, statut_etape
                    )
                    VALUES (?, ?, ?, 'EN_ATTENTE');
                    """,
                    (id_position, etape["ordre_etape"], valideur_id),
                )

    def _record_overlaps(
        self, id_agent: int, id_position: int, date_debut: str, date_fin: str
    ) -> int:
        overlapping_ids = self.position_repo.find_overlapping_ids(
            id_agent=id_agent,
            id_position=id_position,
            date_debut=date_debut,
            date_fin=date_fin,
        )
        for other_id in overlapping_ids:
            self.conn.execute(
                """
                INSERT INTO anomalies (
                    id_agent, id_position_1, id_position_2,
                    type_anomalie, description, statut_resolution
                )
                VALUES (?, ?, ?, 'CHEVAUCHEMENT', ?, 'A_VERIFIER');
                """,
                (
                    id_agent,
                    id_position,
                    other_id,
                    f"Chevauchement détecté entre le {date_debut} et le {date_fin}.",
                ),
            )
        return len(overlapping_ids)

    def _log_audit(
        self,
        id_auteur: int,
        id_position: int,
        details: str,
        nouvelles_valeurs: dict,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO historique_audit (
                date_action, id_auteur, type_action, cible_table,
                id_enregistrement_cible, nouvelles_valeurs, details
            )
            VALUES (?, ?, 'CREATION_DEMANDE', 'positions_administratives', ?, ?, ?);
            """,
            (
                datetime.now().isoformat(sep=" ", timespec="seconds"),
                id_auteur,
                id_position,
                json.dumps(nouvelles_valeurs, ensure_ascii=False),
                details,
            ),
        )

    def create_position(
        self,
        agent: dict,
        code_type: str,
        date_debut: date,
        date_fin: date,
        demi_journee_debut: str = "MATIN",
        demi_journee_fin: str = "APRES_MIDI",
        motif: Optional[str] = None,
    ) -> dict:
        if date_fin < date_debut:
            raise ValueError("La date de fin doit être supérieure ou égale à la date de début.")

        tp = self.position_repo.get_active_type_by_code(code_type)
        if not tp:
            raise LookupError("Type de position inconnu ou inactif.")

        necessite_val = bool(tp["necessite_validation"])
        statut_global = "EN_ATTENTE" if necessite_val else "VALIDE"
        etape_courante = 1 if necessite_val else 0

        d_debut = date_debut.isoformat()
        d_fin = date_fin.isoformat()

        id_position = self.position_repo.create(
            id_agent=agent["id_agent"],
            id_type_position=tp["id_type_position"],
            date_debut=d_debut,
            demi_journee_debut=demi_journee_debut,
            date_fin=d_fin,
            demi_journee_fin=demi_journee_fin,
            motif=motif,
            statut_global=statut_global,
            etape_courante=etape_courante,
            saisi_par=agent["id_agent"],
        )

        overlap_count = self._record_overlaps(
            id_agent=agent["id_agent"],
            id_position=id_position,
            date_debut=d_debut,
            date_fin=d_fin,
        )

        if necessite_val:
            self._create_validation_steps(
                id_position=id_position,
                requester=agent,
                default_workflow_id=tp["id_workflow_defaut"],
            )

        self._log_audit(
            id_auteur=agent["id_agent"],
            id_position=id_position,
            details=f"Création position {tp['code_type']} ({d_debut} -> {d_fin})",
            nouvelles_valeurs={
                "id_position": id_position,
                "code_type": tp["code_type"],
                "date_debut": d_debut,
                "date_fin": d_fin,
                "statut_global": statut_global,
            },
        )

        self.conn.commit()

        return {
            "id_position": id_position,
            "statut_global": statut_global,
            "necessite_validation": necessite_val,
            "chevauchement_detecte": overlap_count > 0,
        }