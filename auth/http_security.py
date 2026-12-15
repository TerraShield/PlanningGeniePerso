"""HTTP authentication cookie, origin, CSRF and profile helpers."""

import hmac
import ipaddress
from typing import Optional
from urllib.parse import urlsplit

from fastapi import Request

SESSION_COOKIE_NAME = "planning_genie_session"
CSRF_COOKIE_NAME = "planning_genie_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_COOKIE_MAX_AGE = 30 * 60


def _set_auth_cookies(response, session_token: str, csrf_token: str, *, secure: bool = True) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response, *, secure: bool = True) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME, path="/", secure=secure,
        httponly=True, samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME, path="/", secure=secure,
        httponly=False, samesite="lax",
    )


def _is_loopback_hostname(hostname: Optional[str]) -> bool:
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _normalize_origin(
    origin: Optional[str], *, allow_local_http: bool = False
) -> Optional[str]:
    """Canonicalize HTTPS origins, or explicitly enabled loopback HTTP origins."""
    if not origin:
        return None
    parsed = urlsplit(origin)
    scheme = parsed.scheme.lower()
    valid_scheme = scheme == "https" or (
        scheme == "http"
        and allow_local_http
        and _is_loopback_hostname(parsed.hostname)
    )
    if (
        not valid_scheme
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return None
    return f"{scheme}://{parsed.netloc.lower()}"


def _csrf_tokens_match(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    return bool(
        cookie_token
        and header_token
        and hmac.compare_digest(cookie_token, header_token)
    )


def _profile_payload(agent: dict) -> dict:
    role_code = agent["code_role"]
    default_route = "/dashboard/agent"
    if role_code == "ADMIN":
        default_route = "/admin"
    elif role_code == "SECRETARIAT":
        default_route = "/secretariat"
    elif role_code == "MANAGER":
        default_route = "/manager"

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
        or None
    )
    return {
        "authenticated": True,
        "default_route": default_route,
        "user": {
            "id_agent": agent["id_agent"],
            "matricule": agent["matricule"],
            "login_windows": agent["login_windows"],
            "nom": agent["nom"],
            "prenom": agent["prenom"],
            "email": agent["email"],
            "service": {
                "id_service": agent["id_service"],
                "nom_service": agent["nom_service"],
                "code_section": agent["code_section"],
            },
            "id_responsable_n1": agent["id_responsable_n1"],
            "responsable_n1_nom": n1_full_name,
            "responsable_n1": {
                "id_agent": agent["id_responsable_n1"],
                "nom_complet": n1_full_name,
            },
            "role": {
                "id_role": agent["id_role"],
                "code_role": agent["code_role"],
                "libelle": agent["libelle_role"],
                "permissions": {
                    "peut_valider": bool(agent["peut_valider"]),
                    "vue_globale": bool(agent["vue_globale"]),
                    "acces_admin": bool(agent["acces_admin"]),
                },
            },
        },
    }


def _set_auth_cookies(response, session_token: str, csrf_token: str, *, secure: bool = True) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=SESSION_COOKIE_MAX_AGE,
        httponly=False,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _clear_auth_cookies(response, *, secure: bool = True) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME, path="/", secure=secure,
        httponly=True, samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME, path="/", secure=secure,
        httponly=False, samesite="lax",
    )


def _is_loopback_hostname(hostname: Optional[str]) -> bool:
    if not hostname:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _normalize_origin(
    origin: Optional[str], *, allow_local_http: bool = False
) -> Optional[str]:
    """Canonicalize HTTPS origins, or explicitly enabled loopback HTTP origins."""
    if not origin:
        return None
    parsed = urlsplit(origin)
    scheme = parsed.scheme.lower()
    valid_scheme = scheme == "https" or (
        scheme == "http"
        and allow_local_http
        and _is_loopback_hostname(parsed.hostname)
    )
    if (
        not valid_scheme
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        return None
    return f"{scheme}://{parsed.netloc.lower()}"


def _csrf_tokens_match(request: Request) -> bool:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    return bool(
        cookie_token
        and header_token
        and hmac.compare_digest(cookie_token, header_token)
    )


def _profile_payload(agent: dict) -> dict:
    role_code = agent["code_role"]
    default_route = "/dashboard/agent"
    if role_code == "ADMIN":
        default_route = "/admin"
    elif role_code == "SECRETARIAT":
        default_route = "/secretariat"
    elif role_code == "MANAGER":
        default_route = "/manager"

    n1_full_name = (
        f"{agent.get('n1_prenom') or ''} {agent.get('n1_nom') or ''}".strip()
        or None
    )
    return {
        "authenticated": True,
        "default_route": default_route,
        "user": {
            "id_agent": agent["id_agent"],
            "matricule": agent["matricule"],
            "login_windows": agent["login_windows"],
            "nom": agent["nom"],
            "prenom": agent["prenom"],
            "email": agent["email"],
            "service": {
                "id_service": agent["id_service"],
                "nom_service": agent["nom_service"],
                "code_section": agent["code_section"],
            },
            "id_responsable_n1": agent["id_responsable_n1"],
            "responsable_n1_nom": n1_full_name,
            "responsable_n1": {
                "id_agent": agent["id_responsable_n1"],
                "nom_complet": n1_full_name,
            },
            "role": {
                "id_role": agent["id_role"],
                "code_role": agent["code_role"],
                "libelle": agent["libelle_role"],
                "permissions": {
                    "peut_valider": bool(agent["peut_valider"]),
                    "vue_globale": bool(agent["vue_globale"]),
                    "acces_admin": bool(agent["acces_admin"]),
                },
            },
        },
    }


