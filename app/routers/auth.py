"""Endpoints de autenticación rápida, registro y administración (MySQL + bcrypt)."""

import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.config import settings
from app.services import auth_db, security
from app.services.permissions import require_admin, require_user

router = APIRouter(prefix="/api/auth", tags=["Auth"])

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class Credentials(BaseModel):
    """Esquema estricto: no acepta campos extra como `role`."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(..., min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]{3,32}$")
    password: str = Field(..., min_length=8, max_length=72)


class CreateUserRequest(Credentials):
    pass


def _set_session_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.SESSION_TTL_HOURS * 3600,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )


@router.post("/register", status_code=201)
async def register(payload: Credentials, request: Request, response: Response):
    """Registro público rápido: siempre crea una cuenta con rol 'user'."""
    ip = security.client_ip(request)
    ip_key = security.rate_limit_key(request)
    ua = security.user_agent(request)

    allowed, failed = security.check_login_rate_limit(ip_key)
    if not allowed:
        auth_db.log_event(
            "register_rate_limited", ip, ua, False,
            username=payload.username, path=request.url.path,
            detail=f"{failed} intentos fallidos en {settings.RATE_LIMIT_LOGIN_WINDOW}s",
        )
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos. Espera un momento e inténtalo de nuevo.",
            headers={"Retry-After": str(settings.RATE_LIMIT_LOGIN_WINDOW)},
        )

    if not _USERNAME_RE.match(payload.username):
        raise HTTPException(status_code=422, detail="Usuario no válido")

    try:
        password_hash = security.hash_password(payload.password)
    except security.PasswordError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = auth_db.get_user_by_username(payload.username)
    if existing is not None:
        auth_db.log_event(
            "register_failed", ip, ua, False,
            username=payload.username, path=request.url.path, detail="Usuario ya existe",
        )
        raise HTTPException(status_code=409, detail="El usuario ya existe")

    # El rol jamás se toma del payload: siempre 'user'
    user = auth_db.create_user(payload.username, password_hash, "user")
    raw_token = security.create_session(user["id"], ip, ua)
    auth_db.log_event(
        "register_success", ip, ua, True,
        username=user["username"], user_id=user["id"], role=user["role"],
        path=request.url.path,
    )
    _set_session_cookie(response, raw_token)
    return {"username": user["username"], "role": user["role"]}


@router.post("/login")
async def login(payload: Credentials, request: Request, response: Response):
    """Login con bcrypt, rate limit por IP y mensaje genérico ante credenciales inválidas."""
    ip = security.client_ip(request)
    ip_key = security.rate_limit_key(request)
    ua = security.user_agent(request)

    allowed, failed = security.check_login_rate_limit(ip_key)
    if not allowed:
        auth_db.log_event(
            "login_rate_limited", ip, ua, False,
            username=payload.username, path=request.url.path,
            detail=f"{failed} intentos fallidos en {settings.RATE_LIMIT_LOGIN_WINDOW}s",
        )
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos. Espera un momento e inténtalo de nuevo.",
            headers={"Retry-After": str(settings.RATE_LIMIT_LOGIN_WINDOW)},
        )

    user = auth_db.get_user_by_username(payload.username)
    password_ok = security.verify_password_or_dummy(
        payload.password, user["password_hash"] if user else None
    )

    if user is None or not password_ok:
        auth_db.record_login_attempt(ip_key, payload.username, False)
        auth_db.log_event(
            "login_failed", ip, ua, False,
            username=payload.username, path=request.url.path,
            detail="Credenciales inválidas",
        )
        raise HTTPException(status_code=401, detail="Credenciales inválidas")
    elif int(user["is_active"]) != 1:
        auth_db.log_event(
            "login_disabled", ip, ua, False,
            username=user["username"], user_id=user["id"], role=user["role"],
            path=request.url.path, detail="Cuenta desactivada",
        )
        raise HTTPException(status_code=403, detail="Cuenta desactivada")
    elif user["role"] not in ("user", "admin"):
        auth_db.log_event(
            "login_failed", ip, ua, False,
            username=user["username"], path=request.url.path, detail="Rol no reconocido",
        )
        raise HTTPException(status_code=401, detail="Credenciales inválidas")
    else:
        raw_token = security.create_session(user["id"], ip, ua)
        auth_db.touch_last_login(user["id"])
        auth_db.log_event(
            "login_success", ip, ua, True,
            username=user["username"], user_id=user["id"], role=user["role"],
            path=request.url.path,
        )
        _set_session_cookie(response, raw_token)
        return {"username": user["username"], "role": user["role"]}


@router.get("/me")
async def me(request: Request):
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Autenticación requerida")
    return {"username": user["username"], "role": user["role"]}


@router.post("/logout")
async def logout(request: Request, response: Response):
    user = getattr(request.state, "user", None)
    raw_token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if raw_token:
        security.revoke_session(raw_token)
    auth_db.log_event(
        "logout", security.client_ip(request), security.user_agent(request), True,
        username=user.get("username") if user else None,
        user_id=user.get("id") if user else None,
        role=user.get("role") if user else None,
        path=request.url.path,
    )
    _clear_session_cookie(response)
    return {"ok": True}


# --- Endpoints exclusivos del administrador ---


@router.get("/admin/users")
async def admin_list_users(_admin: dict = Depends(require_admin)) -> List[Dict[str, Any]]:
    return auth_db.list_users()


@router.post("/admin/users", status_code=201)
async def admin_create_user(
    payload: CreateUserRequest,
    request: Request,
    _admin: dict = Depends(require_admin),
):
    if payload.username == settings.ADMIN_USERNAME:
        raise HTTPException(status_code=400, detail="Ese usuario está reservado al administrador")

    try:
        password_hash = security.hash_password(payload.password)
        user = auth_db.create_user(payload.username, password_hash, "user")
    except security.PasswordError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except auth_db.AuthDBError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    auth_db.log_event(
        "admin_user_created", security.client_ip(request), security.user_agent(request),
        True, username=_admin["username"], user_id=_admin["id"], role="admin",
        path=request.url.path, detail=f"Nuevo usuario: {user['username']}",
    )
    return user


@router.post("/admin/users/{user_id}/disable")
async def admin_disable_user(
    user_id: int,
    request: Request,
    admin: dict = Depends(require_admin),
):
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="No puedes desactivar tu propia cuenta")
    target = auth_db.get_user_by_id(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if target["role"] == "admin":
        raise HTTPException(status_code=400, detail="No se puede desactivar al administrador")
    auth_db.set_user_active(user_id, False)
    auth_db.revoke_all_user_sessions(user_id)
    auth_db.log_event(
        "admin_user_disabled", security.client_ip(request), security.user_agent(request),
        True, username=admin["username"], user_id=admin["id"], role="admin",
        path=request.url.path, detail=f"Usuario desactivado: {target['username']}",
    )
    return {"ok": True}


@router.post("/admin/users/{user_id}/enable")
async def admin_enable_user(
    user_id: int,
    request: Request,
    admin: dict = Depends(require_admin),
):
    if not auth_db.set_user_active(user_id, True):
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    auth_db.log_event(
        "admin_user_enabled", security.client_ip(request), security.user_agent(request),
        True, username=admin["username"], user_id=admin["id"], role="admin",
        path=request.url.path, detail=f"Usuario activado: {user_id}",
    )
    return {"ok": True}


@router.get("/admin/audit")
async def admin_audit(
    limit: int = 100,
    _admin: dict = Depends(require_admin),
) -> List[Dict[str, Any]]:
    return auth_db.list_audit_logs(limit)
