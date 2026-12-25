"""Pruebas de autenticación, permisos, bcrypt y anti-inyección SQL."""

import hashlib
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.services import auth_db, security
from app.services.permissions import (
    can_access_order,
    can_query_users_collection,
    check_permission,
    required_permission,
)

ADMIN = {"id": 1, "username": "admin", "role": "admin", "is_active": True}
USER = {"id": 2, "username": "ana", "role": "user", "is_active": True}


def test_bcrypt_hash_and_verify():
    h1 = security.hash_password("ClaveSegura123!")
    h2 = security.hash_password("ClaveSegura123!")
    assert h1.startswith("$2")
    assert h1 != h2  # salt aleatorio
    assert security.verify_password("ClaveSegura123!", h1)
    assert not security.verify_password("OtraClave123!", h1)
    assert not security.verify_password_or_dummy("ClaveSegura123!", None)

    with pytest.raises(security.PasswordError):
        security.hash_password("corta")
    with pytest.raises(security.PasswordError):
        security.hash_password("A" * 90)


def test_permissions_explicit_if_logic():
    assert required_permission("/api/payments/webhook") == "public"
    assert required_permission("/api/auth/login") == "public"
    assert required_permission("/docs") == "admin"
    assert required_permission("/chat/graph") == "admin"
    assert required_permission("/api/auth/admin/users") == "admin"
    assert required_permission("/chat") == "user"
    assert required_permission("/ruta_no_declarada") == "admin"

    assert check_permission(None, "user")[:2] == (False, 401)
    assert check_permission(USER, "admin")[:2] == (False, 403)
    assert check_permission({**USER, "is_active": False}, "user")[:2] == (False, 403)
    assert check_permission({**USER, "role": "superadmin"}, "user")[:2] == (False, 403)
    assert check_permission(ADMIN, "admin")[0] is True
    assert check_permission(USER, "user")[0] is True

    assert can_query_users_collection(USER) is False
    assert can_query_users_collection(ADMIN) is True
    assert can_access_order(USER, {"user_id": 2}) is True
    assert can_access_order(USER, {"user_id": 99}) is False
    assert can_access_order(ADMIN, {"user_id": 99}) is True


def test_public_and_protected_routes_without_db_session():
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/demo").status_code == 401
    assert client.get("/docs").status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/payments/orders/ORD-2001").status_code == 401
    # Webhook sin firma válida => 401 (no depende de sesión ni de MySQL)
    assert client.post("/api/payments/webhook", json={}).status_code == 401
    # CORS: origen no confiable con credenciales se rechaza
    r = client.options(
        "/chat",
        headers={
            "Origin": "https://sitio-malicioso.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert r.status_code == 400


def test_sql_injection_payload_is_parameterized(monkeypatch):
    """Verifica que el payload jamás se interpola en SQL (sin MySQL real)."""
    executed = []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def execute(self, sql, params=None):
            executed.append((sql, params))

        def fetchone(self):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    @contextmanager
    def fake_connection(use_database=True):
        yield FakeConn()

    monkeypatch.setattr(auth_db, "get_connection", fake_connection)
    monkeypatch.setattr(security, "check_login_rate_limit", lambda ip_key: (True, 0))

    payload = "' OR '1'='1' --"
    client = TestClient(app)
    # El usuario con caracteres SQL se rechaza en la validación de esquema
    assert client.post(
        "/api/auth/login", json={"username": payload, "password": "ClaveSegura123!"}
    ).status_code == 422

    # Una contraseña con payload SQL pasa el esquema y siempre se parametriza
    r = client.post("/api/auth/login", json={"username": "ana_popy", "password": payload})
    assert r.status_code == 401
    assert r.json()["detail"] == "Credenciales inválidas"

    sql_text = " ".join(sql for sql, _ in executed)
    assert "%s" in sql_text
    assert payload not in sql_text


@pytest.mark.skipif(
    not settings.mysql_is_configured,
    reason="Requiere MYSQL_USER / MYSQL_PASSWORD en .env",
)
def test_mysql_end_to_end_auth():
    """Integración real contra MySQL: registro, login, roles, único admin y rate limit."""
    client = TestClient(app)
    auth_db.init_db()
    auth_db.bootstrap_admin()

    username = "test_user_popy"
    existing = auth_db.get_user_by_username(username)
    if existing:
        auth_db.set_user_active(existing["id"], False)

    r = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "password": "ClaveSegura123!",
            "role": "admin",  # campo extra prohibido
        },
    )
    assert r.status_code == 422

    r = client.post("/api/auth/register", json={"username": username, "password": "ClaveSegura123!"})
    assert r.status_code == 201
    assert r.json()["role"] == "user"

    # Usuario normal: sin acceso a rutas de admin
    assert client.get("/api/auth/me").json()["role"] == "user"
    assert client.get("/docs").status_code == 403
    assert client.get("/chat/graph").status_code == 403
    assert client.get("/api/auth/admin/users").status_code == 403
    assert client.get("/api/auth/me").status_code == 200

    # No se puede crear un segundo administrador en MySQL
    with pytest.raises(auth_db.AuthDBError):
        auth_db.create_user("otro_admin", security.hash_password("ClaveSegura123!"), "admin")

    # Inyección SQL en login
    r = client.post(
        "/api/auth/login",
        json={"username": "' OR '1'='1' --", "password": "ClaveSegura123!"},
    )
    assert r.status_code == 401

    # Rate limit por IP tras 5 fallidos
    for _ in range(settings.RATE_LIMIT_LOGIN_MAX):
        resp = client.post("/api/auth/login", json={"username": username, "password": "Incorrecta123!"})
        assert resp.status_code == 401
    resp = client.post("/api/auth/login", json={"username": username, "password": "ClaveSegura123!"})
    assert resp.status_code == 429

    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401

    # Webhook firmado sigue siendo público
    values = ["txn-test-auth", "APPROVED", "1800000"]
    timestamp = "1798138000"
    checksum = hashlib.sha256(
        ("".join(values) + timestamp + (settings.WOMPI_EVENTS_SECRET or "")).encode()
    ).hexdigest()
    r = client.post(
        "/api/payments/webhook",
        json={
            "event": "transaction.updated",
            "data": {"transaction": {
                "id": "txn-test-auth", "status": "APPROVED",
                "amount_in_cents": 1800000, "reference": "test_xxx_123",
            }},
            "signature": {
                "properties": [
                    "transaction.id", "transaction.status", "transaction.amount_in_cents"
                ],
                "timestamp": timestamp,
                "checksum": checksum,
            },
        },
    )
    assert r.status_code == 200
