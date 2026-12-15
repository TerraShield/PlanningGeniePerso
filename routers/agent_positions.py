"""Agent position creation endpoint."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from auth.dependencies import get_current_agent, get_db_manager
from db.connection import DatabaseConnectionManager
from services.position_service import PositionService
from services.position_validation import (
    _verifier_plafond_absence_exceptionnelle,
    MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR,
)


class PositionCreateRequest(BaseModel):
    code_type: str = Field(default="ABS_EXCEPTIONNELLE", min_length=1)
    code_type: str = Field(..., min_length=1)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    duree_heures: float = Field(default=1.0, gt=0, le=MAX_HEURES_ABS_EXCEPTIONNELLE_PAR_JOUR)
    motif: Optional[str] = Field(default=None, max_length=500)


class AgentPlanningCreateRequest(BaseModel):
    code_type: str = Field(..., min_length=1, max_length=80)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    motif: str = Field(..., min_length=1, max_length=500)
    emplacement: Optional[str] = Field(default=None, max_length=120)


class PositionUpdateRequest(BaseModel):
    version: int = Field(..., ge=1)
    code_type: str = Field(..., min_length=1, max_length=80)
    date_debut: date
    date_fin: date
    demi_journee_debut: str = Field(default="MATIN")
    demi_journee_fin: str = Field(default="APRES_MIDI")
    motif: str = Field(..., min_length=1, max_length=500)
    emplacement: Optional[str] = Field(default=None, max_length=120)


def build_agent_positions_router() -> APIRouter:
    router = APIRouter()

    @router.post("/api/positions", status_code=201)
    def create_position(
        payload: PositionCreateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        with db_manager.connect(immediate=True) as conn:
            try:
                _verifier_plafond_absence_exceptionnelle(
                    conn=conn,
                    id_agent=agent["id_agent"],
                    code_type=payload.code_type,
                    date_debut=payload.date_debut,
                    date_fin=payload.date_fin,
                    duree_heures=payload.duree_heures,
                )
                service = PositionService(conn)
                return service.create_position(
                    agent=agent,
                    code_type=payload.code_type,
                    date_debut=payload.date_debut,
                    date_fin=payload.date_fin,
                    demi_journee_debut=payload.demi_journee_debut,
                    demi_journee_fin=payload.demi_journee_fin,
                    motif=payload.motif,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc))


    @router.post("/api/agent/planning/position", status_code=201)
    def create_agent_planning_position(
        payload: AgentPlanningCreateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect(immediate=True) as conn:
                return PositionService(conn).create_agent_planning_position(
                    agent=agent,
                    code_type=payload.code_type,
                    date_debut=payload.date_debut,
                    date_fin=payload.date_fin,
                    demi_journee_debut=payload.demi_journee_debut,
                    demi_journee_fin=payload.demi_journee_fin,
                    motif=payload.motif,
                    emplacement=payload.emplacement,
                )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


    @router.patch("/api/agent/planning/position/{id_position}")
    def update_agent_position(
        id_position: int,
        payload: PositionUpdateRequest,
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect(immediate=True) as conn:
                return PositionService(conn).update_agent_position(
                    agent=agent,
                    id_position=id_position,
                    expected_version=payload.version,
                    code_type=payload.code_type,
                    date_debut=payload.date_debut,
                    date_fin=payload.date_fin,
                    demi_journee_debut=payload.demi_journee_debut,
                    demi_journee_fin=payload.demi_journee_fin,
                    motif=payload.motif,
                    emplacement=payload.emplacement,
                )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            status_code = 409 if "simultanément" in str(exc) else 400
            raise HTTPException(status_code=status_code, detail=str(exc))

    @router.delete("/api/agent/planning/position/{id_position}")
    def cancel_agent_position(
        id_position: int,
        version: int = Query(..., ge=1),
        agent: dict = Depends(get_current_agent),
        db_manager: DatabaseConnectionManager = Depends(get_db_manager),
    ):
        try:
            with db_manager.connect(immediate=True) as conn:
                return PositionService(conn).cancel_agent_position(
                    agent=agent,
                    id_position=id_position,
                    expected_version=version,
                )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            status_code = 409 if "simultanément" in str(exc) else 400
            raise HTTPException(status_code=status_code, detail=str(exc))

    return router
