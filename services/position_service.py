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

        return {
            "id_position": id_position,
            "statut_global": statut_global,
            "necessite_validation": necessite_val,
            "chevauchement_detecte": overlap_count > 0,
        }

    def create_agent_planning_position(
        self,
        *,
        agent: dict,
        code_type: str,
        date_debut: date,
        date_fin: date,
        demi_journee_debut: str,
        demi_journee_fin: str,
        motif: str,
        emplacement: Optional[str] = None,
    ) -> dict:
        """Create a self-managed planning entry without starting an approval workflow."""
        if date_fin < date_debut:
            raise ValueError("La date de fin doit être supérieure ou égale à la date de début.")
        start_half = self._normalize_half_day(demi_journee_debut, "La demi-journée de début")
        end_half = self._normalize_half_day(demi_journee_fin, "La demi-journée de fin")
        if date_debut == date_fin and start_half == "APRES_MIDI" and end_half == "MATIN":
            raise ValueError("La demi-journée de fin doit être postérieure ou égale à celle du début.")

        clean_motif = " ".join(str(motif or "").split())
        if not clean_motif:
            raise ValueError("Le motif est obligatoire.")
        if len(clean_motif) > 500:
            raise ValueError("Le motif ne peut pas dépasser 500 caractères.")

        tp = self.position_repo.get_active_type_by_code(str(code_type or "").strip())
        if not tp:
            raise LookupError("Type de position inconnu ou inactif.")
        type_marker = f"{tp.get('code_type', '')} {tp.get('categorie', '')}".upper()
        if "EXCEP" in type_marker:
            raise ValueError(
                "Les absences exceptionnelles doivent être saisies dans l'onglet Mes demandes."
            )

        clean_place = " ".join(str(emplacement or "").split()) or None
        if clean_place:
            place_row = self.conn.execute(
                """
                SELECT libelle FROM lieux_autorises
                WHERE COALESCE(actif, 1) = 1
                  AND LOWER(TRIM(libelle)) = LOWER(?);
                """,
                (clean_place,),
            ).fetchone()
            if place_row is None:
                raise ValueError("Lieu non autorisé.")
            clean_place = place_row["libelle"]

        start = date_debut.isoformat()
        end = date_fin.isoformat()
        id_agent = int(agent["id_agent"])
        id_position = self.position_repo.create(
            id_agent=id_agent,
            id_type_position=int(tp["id_type_position"]),
            date_debut=start,
            demi_journee_debut=start_half,
            date_fin=end,
            demi_journee_fin=end_half,
            motif=clean_motif,
            statut_global="VALIDE",
            etape_courante=0,
            saisi_par=id_agent,
        )
        overlap_count = self._record_overlaps(
            id_agent=id_agent,
            id_position=id_position,
            date_debut=start,
            date_fin=end,
        )
        values = {
            "id_position": id_position,
            "code_type": tp["code_type"],
            "date_debut": start,
            "demi_journee_debut": start_half,
            "date_fin": end,
            "demi_journee_fin": end_half,
            "motif": clean_motif,
            "emplacement": clean_place,
            "statut_global": "VALIDE",
        }
        self.conn.execute(
            """
            INSERT INTO historique_audit (
                id_auteur, type_action, cible_table, id_enregistrement_cible,
                nouvelles_valeurs, details
            ) VALUES (?, 'CREATION_PLANNING_AGENT', 'positions_administratives', ?, ?, ?);
            """,
            (
                id_agent,
                id_position,
                json.dumps(values, ensure_ascii=False),
                f"Création directe de la position #{id_position} par son agent titulaire.",
            ),
        )
        return {
            "id_position": id_position,
            "statut_global": "VALIDE",
            "version": 1,
            "necessite_validation": False,
            "chevauchement_detecte": overlap_count > 0,
        }

    @staticmethod
    def _normalize_half_day(value: str, field_name: str) -> str:
        normalized = str(value or "").strip().upper()
        if normalized not in {"MATIN", "APRES_MIDI"}:
            raise ValueError(f"{field_name} doit être MATIN ou APRES_MIDI.")
        return normalized

    def update_agent_position(
        self,
        *,
        agent: dict,
        id_position: int,
        expected_version: int,
        code_type: str,
        date_debut: date,
        date_fin: date,
        demi_journee_debut: str,
        demi_journee_fin: str,
        motif: Optional[str],
        emplacement: Optional[str] = None,
    ) -> dict:
        if date_fin < date_debut:
            raise ValueError("La date de fin doit être supérieure ou égale à la date de début.")

        start_half = self._normalize_half_day(demi_journee_debut, "La demi-journée de début")
        end_half = self._normalize_half_day(demi_journee_fin, "La demi-journée de fin")
        if date_debut == date_fin and start_half == "APRES_MIDI" and end_half == "MATIN":
            raise ValueError("La demi-journée de fin doit être postérieure ou égale à celle du début.")

        clean_motif = " ".join(str(motif or "").split())
        if not clean_motif:
            raise ValueError("Le motif est obligatoire.")
        if len(clean_motif) > 500:
            raise ValueError("Le motif ne peut pas dépasser 500 caractères.")

        current = self.position_repo.find_owned(id_position, int(agent["id_agent"]))
        if current is None:
            raise LookupError("Position introuvable.")

        status = str(current.get("statut_global") or "").strip().upper()
        if status in {"ANNULE", "ANNULEE", "ANNULÉ", "ANNULÉE"}:
            raise ValueError("Une position annulée ne peut plus être modifiée.")
        if status not in {"EN_ATTENTE", "VALIDE", "VALIDEE", "VALIDÉ", "VALIDÉE", "REFUSE", "REFUSÉ", "REFUSEE", "REFUSÉE"}:
            raise ValueError("Le statut actuel de cette position ne permet pas sa modification.")

        tp = self.position_repo.get_active_type_by_code(code_type.strip())
        if not tp:
            raise LookupError("Type de position inconnu ou inactif.")

        clean_place = " ".join(str(emplacement or "").split()) or None
        if clean_place:
            place_row = self.conn.execute(
                """
                SELECT libelle FROM lieux_autorises
                WHERE COALESCE(actif, 1) = 1
                  AND LOWER(TRIM(libelle)) = LOWER(?);
                """,
                (clean_place,),
            ).fetchone()
            if place_row is None:
                raise ValueError("Lieu non autorisé.")
            clean_place = place_row["libelle"]

        # Une modification effectuée par le titulaire est immédiate :
        # elle conserve le statut et l'étape courants, sans relancer de validation.
        new_status = current["statut_global"]
        new_step = int(current.get("etape_courante") or 0)
        start = date_debut.isoformat()
        end = date_fin.isoformat()

        updated = self.position_repo.update_agent_position(
            id_position=id_position,
            expected_version=expected_version,
            id_type_position=int(tp["id_type_position"]),
            date_debut=start,
            demi_journee_debut=start_half,
            date_fin=end,
            demi_journee_fin=end_half,
            motif=clean_motif,
            emplacement=clean_place,
            statut_global=new_status,
            etape_courante=new_step,
            saisi_par=int(agent["id_agent"]),
        )
        if not updated:
            raise ValueError("La position a été modifiée simultanément. Rechargez le planning.")

        overlap_count = self._record_overlaps(
            id_agent=int(agent["id_agent"]),
            id_position=id_position,
            date_debut=start,
            date_fin=end,
        )

        old_values = {
            key: current.get(key)
            for key in (
                "id_type_position", "date_debut", "demi_journee_debut",
                "date_fin", "demi_journee_fin", "motif", "emplacement",
                "statut_global", "version",
            )
        }
        new_values = {
            "id_type_position": int(tp["id_type_position"]),
            "code_type": tp["code_type"],
            "date_debut": start,
            "demi_journee_debut": start_half,
            "date_fin": end,
            "demi_journee_fin": end_half,
            "motif": clean_motif,
            "emplacement": clean_place,
            "statut_global": new_status,
            "version": int(current["version"]) + 1,
        }
        self.conn.execute(
            """
            INSERT INTO historique_audit (
                id_auteur, type_action, cible_table, id_enregistrement_cible,
                anciennes_valeurs, nouvelles_valeurs, details
            ) VALUES (?, 'MODIF_PLANNING', 'positions_administratives', ?, ?, ?, ?);
            """,
            (
                int(agent["id_agent"]),
                id_position,
                json.dumps(old_values, ensure_ascii=False),
                json.dumps(new_values, ensure_ascii=False),
                f"Modification de la position #{id_position} par son agent titulaire.",
            ),
        )

        return {
            "id_position": id_position,
            "statut_global": new_status,
            "version": int(current["version"]) + 1,
            "necessite_validation": False,
            "chevauchement_detecte": overlap_count > 0,
        }

    def cancel_agent_position(
        self, *, agent: dict, id_position: int, expected_version: int
    ) -> dict:
        current = self.position_repo.find_owned(id_position, int(agent["id_agent"]))
        if current is None:
            raise LookupError("Position introuvable.")

        status = str(current.get("statut_global") or "").strip().upper()
        if status in {"ANNULE", "ANNULEE", "ANNULÉ", "ANNULÉE"}:
            raise ValueError("Cette position est déjà annulée.")
        if status in {"REFUSE", "REFUSÉ", "REFUSEE", "REFUSÉE"}:
            raise ValueError("Une position refusée ne peut pas être annulée.")
        if status not in {"EN_ATTENTE", "VALIDE", "VALIDEE", "VALIDÉ", "VALIDÉE"}:
            raise ValueError("Le statut actuel de cette position ne permet pas son annulation.")

        updated = self.position_repo.cancel_agent_position(
            id_position=id_position,
            expected_version=expected_version,
            saisi_par=int(agent["id_agent"]),
        )
        if not updated:
            raise ValueError("La position a été modifiée simultanément. Rechargez le planning.")

        self.conn.execute(
            """
            UPDATE validations_suivi
            SET statut_etape = 'A_REVOIR',
                commentaire = CASE
                    WHEN commentaire IS NULL OR TRIM(commentaire) = ''
                    THEN 'Étape invalidée par l’annulation de la position.'
                    ELSE commentaire || char(10) || 'Étape invalidée par l’annulation de la position.'
                END,
                date_decision = CURRENT_TIMESTAMP
            WHERE id_position = ? AND statut_etape = 'EN_ATTENTE';
            """,
            (id_position,),
        )

        old_values = {
            key: current.get(key)
            for key in (
                "date_debut", "date_fin", "motif", "emplacement",
                "statut_global", "version",
            )
        }
        new_values = {
            "statut_global": "ANNULE",
            "version": int(current["version"]) + 1,
        }
        self.conn.execute(
            """
            INSERT INTO historique_audit (
                id_auteur, type_action, cible_table, id_enregistrement_cible,
                anciennes_valeurs, nouvelles_valeurs, details
            ) VALUES (?, 'ANNULATION_POSITION', 'positions_administratives', ?, ?, ?, ?);
            """,
            (
                int(agent["id_agent"]),
                id_position,
                json.dumps(old_values, ensure_ascii=False),
                json.dumps(new_values, ensure_ascii=False),
                f"Annulation de la position #{id_position} par son agent titulaire.",
            ),
        )
        return {
            "id_position": id_position,
            "statut_global": "ANNULE",
            "version": int(current["version"]) + 1,
        }
