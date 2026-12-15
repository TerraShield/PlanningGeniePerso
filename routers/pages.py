"""HTML page routes for the Agent, Manager and Admin workspaces."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

HTML_DIR = Path(__file__).resolve().parents[1] / "html"
router = APIRouter()

@router.get("/")
def serve_home():
    path = HTML_DIR / "index.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier index.html introuvable.")
    return FileResponse(path)


@router.get("/dashboard/agent")
def serve_agent_dashboard():
    path = HTML_DIR / "agent" / "agent.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier agent.html introuvable.")
    return FileResponse(path)


@router.get("/admin")
@router.get("/dashboard/admin")
def serve_admin_dashboard():
    path = HTML_DIR / "admin" / "admin.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier admin.html introuvable.")
    return FileResponse(path)


@router.get("/manager")
def serve_manager_default_route():
    return serve_manager_dashboard()


@router.get("/dashboard/manager")
def serve_manager_dashboard():
    path = HTML_DIR / "manager" / "manager.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier manager.html introuvable.")
    return FileResponse(path)


@router.get("/dashboard/manager/suppleances")
def serve_manager_delegations():
    path = HTML_DIR / "manager" / "delegations.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier delegations.html introuvable.")
    return FileResponse(path)


@router.get("/secretariat")
@router.get("/dashboard/secretariat")
def serve_secretariat_dashboard():
    path = HTML_DIR / "secretariat" / "secretariat.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Fichier secretariat.html introuvable.")
    return FileResponse(path)


