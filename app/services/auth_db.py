"""Repositorio MySQL para usuarios, sesiones, auditoría y límite de intentos.

Todas las sentencias SQL son literales fijos con placeholders `%s` de PyMySQL.
Ningún dato del usuario ni de los agentes se concatena a una consulta SQL.
"""

import re
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

import pymysql
from pymysql.cursors import DictCursor

from app.config import settings

_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")


class AuthDBError(RuntimeError):
    """Error de configuración o acceso a la base MySQL de autenticación."""


def _db_name() -> str:
    name = settings.MYSQL_DATABASE
    if not _DB_NAME_RE.match(name):
        raise AuthDBError("MYSQL_DATABASE contiene caracteres no permitidos")
    return f"`{name}`"


@contextmanager
def get_connection(use_database: bool = True) -> Iterator[pymysql.connections.Connection]:
    """Abre y cierra una conexión MySQL de forma segura."""
    if not settings.mysql_is_configured:
        raise AuthDBError(
            "Faltan MYSQL_USER / MYSQL_PASSWORD en .env para conectar a MySQL"
        )
    kwargs: Dict[str, Any] = {
        "host": settings.MYSQL_HOST,
        "port": settings.MYSQL_PORT,
        "user": settings.MYSQL_USER,
        "password": settings.MYSQL_PASSWORD or "",
        "charset": settings.MYSQL_CHARSET,
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 5,
    }
    if use_database:
        kwargs["database"] = settings.MYSQL_DATABASE
    conn = pymysql.connect(**kwargs)
    try:
        yield conn
    finally:
        conn.close()


_SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS users (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(32) NOT NULL COLLATE utf8mb4_bin UNIQUE,
        password_hash VARCHAR(60) NOT NULL,
        role ENUM('user', 'admin') NOT NULL DEFAULT 'user',
        is_active TINYINT(1) NOT NULL DEFAULT 1,
        admin_slot TINYINT(1)
            GENERATED ALWAYS AS (IF(role = 'admin', 1, NULL)) STORED,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        last_login_at TIMESTAMP NULL DEFAULT NULL,
        UNIQUE KEY ux_single_admin (admin_slot)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        token_hash CHAR(64) NOT NULL PRIMARY KEY,
        user_id BIGINT UNSIGNED NOT NULL,
        ip_address VARCHAR(64) NOT NULL,
        user_agent VARCHAR(255) NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        expires_at TIMESTAMP NOT NULL,
        revoked_at TIMESTAMP NULL DEFAULT NULL,
        KEY ix_sessions_user (user_id),
        CONSTRAINT fk_sessions_user FOREIGN KEY (user_id)
            REFERENCES users(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        event VARCHAR(48) NOT NULL,
        username VARCHAR(32) NULL,
        user_id BIGINT UNSIGNED NULL,
        role VARCHAR(16) NULL,
        ip_address VARCHAR(64) NOT NULL,
        user_agent VARCHAR(255) NOT NULL,
        path VARCHAR(255) NULL,
        success TINYINT(1) NOT NULL,
        detail VARCHAR(255) NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY ix_audit_created (created_at),
        KEY ix_audit_ip_event (ip_address, event, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS login_attempts (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        ip_key VARCHAR(64) NOT NULL,
        username VARCHAR(32) NULL,
        success TINYINT(1) NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        KEY ix_login_ip_time (ip_key, created_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
)


def init_db() -> None:
    """Crea la base de datos y las tablas si no existen (auto-aprovisionamiento)."""
    db = _db_name()
    with get_connection(use_database=False) as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS {db} "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        conn.commit()

    with get_connection() as conn:
        with conn.cursor() as cur:
            for statement in _SCHEMA_STATEMENTS:
                cur.execute(statement)
        conn.commit()


def bootstrap_admin() -> None:
    """Crea el único administrador desde .env si todavía no existe."""
    if not settings.ADMIN_PASSWORD_HASH:
        return
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS total FROM users WHERE role = %s", ("admin",))
            row = cur.fetchone() or {}
            if int(row.get("total", 0)) > 0:
                return
            cur.execute(
                "INSERT INTO users (username, password_hash, role, is_active) "
                "VALUES (%s, %s, %s, %s)",
                (settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD_HASH, "admin", 1),
            )
        conn.commit()


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, role, is_active, last_login_at "
                "FROM users WHERE username = %s LIMIT 1",
                (username,),
            )
            return cur.fetchone()


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, role, is_active FROM users WHERE id = %s LIMIT 1",
                (user_id,),
            )
            return cur.fetchone()


def create_user(username: str, password_hash: str, role: str = "user") -> Dict[str, Any]:
    """Inserta un usuario. MySQL impide un segundo admin mediante ux_single_admin."""
    if role not in ("user", "admin"):
        raise AuthDBError("Rol no permitido")
    with get_connection() as conn:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users (username, password_hash, role, is_active) "
                    "VALUES (%s, %s, %s, %s)",
                    (username, password_hash, role, 1),
                )
                user_id = cur.lastrowid
            conn.commit()
        except pymysql.err.IntegrityError as exc:
            conn.rollback()
            if exc.args and exc.args[0] == 1062:
                raise AuthDBError(
                    "El usuario ya existe o ya existe un único administrador"
                ) from exc
            raise
        return {
            "id": user_id,
            "username": username,
            "role": role,
            "is_active": True,
        }


def set_user_active(user_id: int, is_active: bool) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET is_active = %s WHERE id = %s",
                (1 if is_active else 0, user_id),
            )
            affected = cur.rowcount
        conn.commit()
    return affected > 0


def list_users() -> List[Dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, role, is_active, created_at, last_login_at "
                "FROM users ORDER BY id"
            )
            return list(cur.fetchall() or [])


def touch_last_login(user_id: int) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE users SET last_login_at = CURRENT_TIMESTAMP WHERE id = %s",
                (user_id,),
            )
        conn.commit()


def create_session(
    token_hash: str, user_id: int, ip_address: str, user_agent: str, ttl_hours: int
) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO sessions (token_hash, user_id, ip_address, user_agent, expires_at) "
                "VALUES (%s, %s, %s, %s, DATE_ADD(NOW(), INTERVAL %s HOUR))",
                (token_hash, user_id, ip_address[:64], user_agent[:255], int(ttl_hours)),
            )
        conn.commit()


def get_active_session(token_hash: str) -> Optional[Dict[str, Any]]:
    """Devuelve la sesión vigente junto con los datos del usuario."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT s.token_hash, s.expires_at, u.id AS user_id, u.username, "
                "u.role, u.is_active "
                "FROM sessions s INNER JOIN users u ON u.id = s.user_id "
                "WHERE s.token_hash = %s AND s.revoked_at IS NULL "
                "AND s.expires_at > NOW() LIMIT 1",
                (token_hash,),
            )
            return cur.fetchone()


def revoke_session(token_hash: str) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE sessions SET revoked_at = NOW() "
                "WHERE token_hash = %s AND revoked_at IS NULL",
                (token_hash,),
            )
        conn.commit()


def revoke_all_user_sessions(user_id: int) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE sessions SET revoked_at = NOW() "
                "WHERE user_id = %s AND revoked_at IS NULL",
                (user_id,),
            )
        conn.commit()


def log_event(
    event: str,
    ip_address: str,
    user_agent: str,
    success: bool,
    username: Optional[str] = None,
    user_id: Optional[int] = None,
    role: Optional[str] = None,
    path: Optional[str] = None,
    detail: Optional[str] = None,
) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_logs "
                "(event, username, user_id, role, ip_address, user_agent, path, success, detail) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    event[:48],
                    username[:32] if username else None,
                    user_id,
                    role[:16] if role else None,
                    ip_address[:64],
                    user_agent[:255],
                    path[:255] if path else None,
                    1 if success else 0,
                    detail[:255] if detail else None,
                ),
            )
        conn.commit()


def record_login_attempt(ip_key: str, username: Optional[str], success: bool) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO login_attempts (ip_key, username, success) "
                "VALUES (%s, %s, %s)",
                (ip_key[:64], username[:32] if username else None, 1 if success else 0),
            )
        conn.commit()


def count_recent_login_attempts(ip_key: str, window_seconds: int) -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS total FROM login_attempts "
                "WHERE ip_key = %s AND success = 0 "
                "AND created_at >= DATE_SUB(NOW(), INTERVAL %s SECOND)",
                (ip_key[:64], int(window_seconds)),
            )
            row = cur.fetchone() or {}
            return int(row.get("total", 0))


def list_audit_logs(limit: int = 100) -> List[Dict[str, Any]]:
    limit = max(1, min(int(limit), 500))
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, event, username, role, ip_address, path, success, detail, created_at "
                "FROM audit_logs ORDER BY id DESC LIMIT %s",
                (limit,),
            )
            return list(cur.fetchall() or [])
