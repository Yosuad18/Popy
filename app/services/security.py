"""Primitivas de seguridad: bcrypt, tokens de sesión, IP y rate limiting."""

import hashlib
import hmac
import ipaddress
import secrets
from typing import Optional, Tuple

import bcrypt
from fastapi import Request

from app.config import settings
from app.services import auth_db

_BCRYPT_ROUNDS = 12
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # límite de bcrypt
_DUMMY_PASSWORD_HASH: Optional[str] = None


class PasswordError(ValueError):
    """Contraseña fuera de los límites seguros."""


def _dummy_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = bcrypt.hashpw(
            secrets.token_urlsafe(24).encode("utf-8"),
            bcrypt.gensalt(rounds=_BCRYPT_ROUNDS),
        ).decode("utf-8")
    return _DUMMY_PASSWORD_HASH


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordError(
            f"La contraseña debe tener al menos {MIN_PASSWORD_LENGTH} caracteres"
        )
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise PasswordError(
            f"La contraseña no puede superar {MAX_PASSWORD_BYTES} bytes"
        )


def hash_password(password: str) -> str:
    """Genera un hash bcrypt con salt aleatorio (rounds=12)."""
    validate_password(password)
    return bcrypt.hashpw(
        password.encode("utf-8"), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)
    ).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verifica con bcrypt en tiempo constante."""
    try:
        raw_hash = password_hash.encode("utf-8")
        return bcrypt.checkpw(password.encode("utf-8"), raw_hash)
    except (ValueError, TypeError):
        return False


def verify_password_or_dummy(password: str, password_hash: Optional[str]) -> bool:
    """Evita enumeración de cuentas ejecutando siempre un check bcrypt."""
    if password_hash is None:
        verify_password(password, _dummy_hash())
        return False
    return verify_password(password, password_hash)


def generate_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(raw_token: str) -> str:
    """Deriva el hash almacenado en MySQL con HMAC-SHA256 y AUTH_SECRET."""
    return hmac.new(
        settings.auth_secret.encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def client_ip(request: Request) -> str:
    """IP del cliente; X-Forwarded-For solo si TRUST_PROXY está activo."""
    if settings.TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            candidate = forwarded.split(",")[0].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit_key(request: Request) -> str:
    """Clave por IP para rate limit (IPv6 agrupado en /64)."""
    ip = client_ip(request)
    try:
        parsed = ipaddress.ip_address(ip)
    except ValueError:
        return ip[:64]
    if isinstance(parsed, ipaddress.IPv6Address):
        network = ipaddress.IPv6Network(f"{parsed}/64", strict=False)
        return str(network)
    return str(parsed)


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:255]


def check_login_rate_limit(ip_key: str) -> Tuple[bool, int]:
    """Devuelve (permitido, intentos_fallidos_recientes)."""
    failed = auth_db.count_recent_login_attempts(
        ip_key, settings.RATE_LIMIT_LOGIN_WINDOW
    )
    return failed < settings.RATE_LIMIT_LOGIN_MAX, failed


def create_session(user_id: int, ip_address: str, agent: str) -> str:
    raw_token = generate_session_token()
    auth_db.create_session(
        token_hash=hash_session_token(raw_token),
        user_id=user_id,
        ip_address=ip_address,
        user_agent=agent,
        ttl_hours=settings.SESSION_TTL_HOURS,
    )
    return raw_token


def revoke_session(raw_token: str) -> None:
    auth_db.revoke_session(hash_session_token(raw_token))


def resolve_session(request: Request) -> Optional[dict]:
    """Resuelve la cookie de sesión y devuelve el usuario activo o None."""
    raw_token = request.cookies.get(settings.SESSION_COOKIE_NAME)
    if not raw_token:
        return None
    session = auth_db.get_active_session(hash_session_token(raw_token))
    if not session:
        return None
    if int(session.get("is_active", 0)) != 1:
        return None
    return {
        "id": session["user_id"],
        "username": session["username"],
        "role": session["role"],
        "is_active": True,
        "token": raw_token,
    }
