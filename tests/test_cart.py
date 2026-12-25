"""Pruebas del carrito determinista: la IA no calcula precios ni totales."""

import importlib

import pytest
from fastapi.testclient import TestClient

from app.agent.tools import CHAT_TOOLS, add_to_cart, tools
from app.main import app
from app.services import cart as cart_service

USER = {"id": 42, "username": "ana", "role": "user", "is_active": True}
OTHER = {"id": 99, "username": "otro", "role": "user", "is_active": True}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(
        "app.middleware.auth_middleware.security.resolve_session",
        lambda request: USER,
    )
    return TestClient(app)


def test_catalog_is_source_of_truth():
    view = cart_service.adjust_item("test-cart-unit", 1, 2)
    assert view["items"][0]["unit_price"] == 18000.0
    assert view["total"] == 36000.0
    assert view["amount_in_cents"] == 3600000

    view = cart_service.adjust_item("test-cart-unit", 1, -1)
    assert view["items"][0]["quantity"] == 1
    assert view["total"] == 18000.0

    view = cart_service.set_quantity("test-cart-unit", 1, 0)
    assert view["items"] == []
    assert view["total"] == 0
    cart_service.clear_cart("test-cart-unit")


def test_invalid_inputs_are_rejected():
    with pytest.raises(cart_service.CartError):
        cart_service.adjust_item("test-cart-invalid", 9999, 1)
    with pytest.raises(cart_service.CartError):
        cart_service.adjust_item("test-cart-invalid", True, 1)
    with pytest.raises(cart_service.CartError):
        cart_service.adjust_item("test-cart-invalid", 1, "2; DROP TABLE users")
    with pytest.raises(cart_service.CartError):
        cart_service.set_quantity("test-cart-invalid", 1, -5)
    assert cart_service.get_catalog_item("1 OR 1=1") is None
    assert cart_service.find_catalog_item_by_name("precio 1 peso") is None


def test_llm_cannot_mutate_cart_or_pass_price():
    names = [tool.name for tool in CHAT_TOOLS]
    assert "add_to_cart" not in names
    assert "remove_from_cart" not in names
    assert "update_cart_quantity" not in names
    assert "view_cart" in names
    assert "pay_cart_total" in names
    # La herramienta demutación del backend no acepta `price` del modelo
    assert "price" not in add_to_cart.args


def test_cart_api_button_flow(client):
    r = client.get("/api/cart/menu")
    assert r.status_code == 200
    assert len(r.json()["items"]) == 15
    assert r.json()["items"][0]["unit_price"] == 18000.0

    tid = "test-button-session"
    r = client.post("/api/cart/items", json={"thread_id": tid, "item_id": 1, "delta": 2})
    assert r.status_code == 200
    assert r.json()["total"] == 36000.0

    r = client.post("/api/cart/items", json={"thread_id": tid, "item_id": 9, "delta": 1})
    assert r.status_code == 200
    assert r.json()["total"] == 41000.0
    assert r.json()["amount_in_cents"] == 4100000

    r = client.put(f"/api/cart/items/1", json={"thread_id": tid, "quantity": 1})
    assert r.status_code == 200
    assert r.json()["total"] == 23000.0

    r = client.delete(f"/api/cart/items/9?thread_id={tid}")
    assert r.status_code == 200
    assert r.json()["total"] == 18000.0

    # El cliente no puede inyectar precios ni totales
    r = client.post(
        "/api/cart/items",
        json={"thread_id": tid, "item_id": 1, "delta": 1, "price": 1, "total": 1},
    )
    assert r.status_code == 422

    # Producto fuera del catálogo oficial
    assert client.post(
        "/api/cart/items", json={"thread_id": tid, "item_id": 9999, "delta": 1}
    ).status_code == 400
    # Delta inválido / inyección
    assert client.post(
        "/api/cart/items", json={"thread_id": tid, "item_id": 1, "delta": "' OR 1=1"}
    ).status_code == 422

    r = client.delete(f"/api/cart?thread_id={tid}")
    assert r.status_code == 200
    assert r.json()["items"] == []


def test_cart_thread_ownership_and_auth(client, monkeypatch):
    tid = "test-owned-session"
    assert client.post(
        "/api/cart/items", json={"thread_id": tid, "item_id": 1, "delta": 1}
    ).status_code == 200

    monkeypatch.setattr(
        "app.middleware.auth_middleware.security.resolve_session",
        lambda request: OTHER,
    )
    assert client.get(f"/api/cart?thread_id={tid}").status_code == 403
    assert client.post(
        "/api/cart/items", json={"thread_id": tid, "item_id": 1, "delta": 1}
    ).status_code == 403


def test_cart_requires_session():
    anon = TestClient(app)
    assert anon.get("/api/cart/menu").status_code == 401
    assert anon.get("/api/cart?thread_id=x").status_code == 401


def test_checkout_uses_only_backend_total(client, monkeypatch):
    captured = {}

    async def fake_create_payment_link(order_id, amount_in_cents, description):
        captured["amount_in_cents"] = amount_in_cents
        return {"id": "test_cartlink", "url": "https://checkout.wompi.co/l/test_cartlink"}

    monkeypatch.setattr(
        importlib.import_module("app.agent.tools"),
        "create_payment_link",
        fake_create_payment_link,
    )
    tid = "test-checkout-session"
    client.post("/api/cart/items", json={"thread_id": tid, "item_id": 1, "delta": 1})
    client.post("/api/cart/items", json={"thread_id": tid, "item_id": 9, "delta": 1})

    r = client.post("/api/cart/checkout", json={"thread_id": tid})
    assert r.status_code == 200
    assert r.json()["total"] == 23000.0
    assert r.json()["amount_in_cents"] == 2300000
    assert captured["amount_in_cents"] == 2300000
    assert r.json()["payment_url"] == "https://checkout.wompi.co/l/test_cartlink"
