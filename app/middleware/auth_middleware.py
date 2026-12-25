"""Middleware de autenticación, permisos por bucle/if, IP y protección CSRF."""

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import settings
from app.services import security
from app.services.permissions import (
    audit_denial,
    check_permission,
    required_permission,
)

_WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")


class SecurityMiddleware(BaseHTTPMiddleware):
    """Resuelve sesión, valida permisos y registra denegaciones en MySQL."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        ip = security.client_ip(request)
        ua = security.user_agent(request)
        request.state.client_ip = ip
        request.state.user_agent = ua
        request.state.user = None

        required = required_permission(path)

        # No consultamos MySQL en rutas públicas estáticas ni en el webhook firmado
        if required != "public":
            try:
                request.state.user = security.resolve_session(request)
            except Exception:
                request.state.user = None

        allowed, status_code, reason = check_permission(request.state.user, required)
        if not allowed:
            audit_denial(request, request.state.user, status_code, reason)
            return JSONResponse(status_code=status_code, content={"detail": reason})

        # CSRF: valida Origin en peticiones de mutación autenticadas (skill: CSRF activo)
        if request.method in _WRITE_METHODS and required != "public":
            origin = request.headers.get("origin")
            if origin is not None:
                if origin not in settings.trusted_origins_list:
                    audit_denial(request, request.state.user, 403, "Origen no confiable")
                    return JSONResponse(
                        status_code=403, content={"detail": "Origen no confiable"}
                    )
            elif request.headers.get("sec-fetch-site") == "cross-site":
                audit_denial(request, request.state.user, 403, "Petición cross-site")
                return JSONResponse(
                    status_code=403, content={"detail": "Petición cross-site"}
                )

        return await call_next(request)
