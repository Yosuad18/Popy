"""Validación explícita de autenticación y permisos mediante if/elif y bucles.

La autorización no depende únicamente de decoradores: cada petición atraviesa
un bucle de reglas de ruta y un bloque if/elif/else con auditoría de denegaciones.
"""

from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request

from app.services import auth_db

# (prefijo, permiso requerido, coincidencia exacta). Orden: más específico primero.
ROUTE_PERMISSIONS: List[Tuple[str, str, bool]] = [
    ("/api/payments/webhook", "public", True),  # protegido por firma de Wompi, no por sesión
    ("/api/auth/login", "public", True),
    ("/api/auth/register", "public", True),
    ("/health", "public", False),
    ("/static", "public", False),
    ("/favicon.ico", "public", True),
    ("/docs", "admin", False),
    ("/redoc", "admin", False),
    ("/openapi.json", "admin", True),
    ("/chat/graph", "admin", False),
    ("/chat/tools", "admin", False),
    ("/api/auth/admin", "admin", False),
    ("/api/auth/me", "user", True),
    ("/api/auth/logout", "user", True),
    ("/api/payments", "user", False),
    ("/api/cart", "user", False),
    ("/chat", "user", False),
    ("/demo", "user", False),
    ("/", "public", True),
]

ROLES_VALIDOS = ("user", "admin")


def required_permission(path: str) -> str:
    """Recorre las reglas con un bucle for + if y devuelve el permiso requerido."""
    for prefix, permission, exact in ROUTE_PERMISSIONS:
        if exact:
            if path == prefix:
                return permission
        else:
            if path == prefix or path.startswith(prefix + "/"):
                return permission
    # Denegar por defecto cualquier ruta no declarada
    return "admin"


def check_permission(user: Optional[dict], required: str) -> Tuple[bool, int, str]:
    """Bloque explícito if/elif/else de autenticación y autorización."""
    if required == "public":
        return True, 200, "Público"
    elif user is None:
        return False, 401, "Autenticación requerida"
    elif not user.get("is_active"):
        return False, 403, "Cuenta desactivada"
    elif user.get("role") not in ROLES_VALIDOS:
        return False, 403, "Rol no reconocido"
    elif required == "admin" and user.get("role") != "admin":
        return False, 403, "Se requiere permiso de administrador"
    elif required in ("user", "admin"):
        return True, 200, "Autorizado"
    else:
        return False, 403, "Permiso desconocido"


def can_query_users_collection(user: Optional[dict]) -> bool:
    """Los datos personales de la colección Usuarios son exclusivos del admin."""
    if user is None:
        return False
    elif user.get("role") != "admin":
        return False
    else:
        return True


def can_access_order(user: Optional[dict], order: Dict[str, Any]) -> bool:
    """Un usuario solo consulta sus propios pedidos; el admin puede consultar todos."""
    if user is None:
        return False
    elif user.get("role") == "admin":
        return True
    elif order.get("user_id") is None:
        # Pedido anterior a la autenticación: accesible solo por su sesión
        return True
    elif order.get("user_id") != user.get("id"):
        return False
    else:
        return True


def audit_denial(
    request: Request, user: Optional[dict], status_code: int, reason: str
) -> None:
    try:
        auth_db.log_event(
            event="access_denied",
            ip_address=getattr(request.state, "client_ip", "unknown"),
            user_agent=getattr(request.state, "user_agent", ""),
            success=False,
            username=user.get("username") if user else None,
            user_id=user.get("id") if user else None,
            role=user.get("role") if user else None,
            path=request.url.path,
            detail=f"{status_code}: {reason}",
        )
    except Exception:
        # La auditoría no debe impedir responder el 401/403
        pass


def require_user(request: Request) -> dict:
    """Dependencia FastAPI para rutas de usuario autenticado."""
    user = getattr(request.state, "user", None)
    allowed, status_code, reason = check_permission(user, "user")
    if not allowed:
        audit_denial(request, user, status_code, reason)
        raise HTTPException(status_code=status_code, detail=reason)
    return user


def require_admin(request: Request) -> dict:
    """Dependencia FastAPI para rutas exclusivas del administrador."""
    user = getattr(request.state, "user", None)
    allowed, status_code, reason = check_permission(user, "admin")
    if not allowed:
        audit_denial(request, user, status_code, reason)
        raise HTTPException(status_code=status_code, detail=reason)
    return user
