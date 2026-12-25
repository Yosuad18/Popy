"""Endpoint de webhook para eventos de Wompi.

La URL de eventos se configura en el dashboard de Wompi (Sandbox / Producción):
    POST https://<tunnel>/api/payments/webhook
"""

import hashlib
import hmac
import logging
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from app.agent.tools import (
    _CART_CHECKOUTS,
    _CART_STORAGE,
    _ORDER_STORAGE,
    _PAYMENT_LINK_ORDERS,
    _PROCESSED_WOMPI_EVENTS,
    _cart_fingerprint,
)
from app.config import settings
from app.services.permissions import can_access_order, require_user
from app.services.wompi_mcp import validate_webhook_signature

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/payments", tags=["Payments"])

_STATUS_MAP = {
    "APPROVED": "Pagado",
    "DECLINED": "Pago rechazado",
    "VOIDED": "Pago anulado",
    "ERROR": "Error de pago",
    "PENDING": "Pendiente de pago",
}


def _get_nested(data: Dict[str, Any], path: str) -> str:
    """Resuelve una ruta tipo 'transaction.id' dentro del bloque data del evento."""
    value: Any = data
    for key in path.split("."):
        value = value.get(key) if isinstance(value, dict) else None
    return "" if value is None else str(value)


def _local_checksum_valid(
    values: List[str], timestamp: str, checksum: str, secret: str
) -> bool:
    """Validación local de respaldo (firma con y sin timestamp)."""
    if not checksum or not secret:
        return False
    candidates = [
        "".join(values) + timestamp + secret,
        "".join(values) + secret,
    ]
    return any(
        hmac.compare_digest(hashlib.sha256(c.encode("utf-8")).hexdigest(), checksum)
        for c in candidates
    )


async def _verify_signature(body: Dict[str, Any]) -> bool:
    """Valida la firma del evento vía MCP, con respaldo local."""
    signature = body.get("signature") or {}
    data = body.get("data") or {}
    properties = signature.get("properties") or []
    checksum = signature.get("checksum") or ""
    timestamp = signature.get("timestamp") or ""
    secret = settings.WOMPI_EVENTS_SECRET or ""

    if not isinstance(properties, list) or not checksum or not secret:
        return False

    values = [_get_nested(data, prop) for prop in properties]

    # Intenta primero con la herramienta MCP (usa WOMPI_EVENTS_SECRET del servidor)
    try:
        if await validate_webhook_signature(values, timestamp, checksum):
            return True
    except Exception as exc:
        logger.warning("Validación MCP del webhook falló, usando respaldo local: %s", exc)

    return _local_checksum_valid(values, timestamp, checksum, secret)


def _find_order_for_transaction(txn: Dict[str, Any]) -> Optional[dict]:
    """Relaciona la transacción con un pedido por link de pago o por ID en la referencia."""
    reference = str(txn.get("reference") or "")
    description = str(txn.get("description") or "")

    for link_id, order_id in _PAYMENT_LINK_ORDERS.items():
        if link_id in reference or link_id in description:
            return _ORDER_STORAGE.get(order_id)

    match = re.search(r"ORD-\d+-\d+", f"{reference} {description}")
    if match:
        return _ORDER_STORAGE.get(match.group(0))

    return None


def _clear_cart_if_paid_order_is_current(order: dict) -> None:
    """Vacía el carrito solo si el pedido pagado coincide con el carrito vigente.

    Si el usuario editó el carrito (o generó otro checkout) después de crear el link,
    se conserva el carrito actual para no perder sus cambios.
    """
    thread_id = order.get("thread_id")
    if not thread_id:
        return

    cached = _CART_CHECKOUTS.get(thread_id)
    if cached and cached.get("order_id") != order["order_id"]:
        logger.info(
            "Pago de link anterior (%s); se conserva el carrito vigente del pedido %s",
            order["order_id"], cached.get("order_id")
        )
        return

    cart = _CART_STORAGE.get(thread_id) or []
    paid_total_cents = round(float(order.get("total", 0)) * 100)
    current_total_cents = sum(
        round(float(i["price"]) * 100) * int(i["quantity"]) for i in cart
    )
    if cart and (
        current_total_cents != paid_total_cents
        or _cart_fingerprint(cart) != _cart_fingerprint(order.get("items", []))
    ):
        logger.info(
            "El carrito cambió tras generar el link del pedido %s; no se vacía",
            order["order_id"]
        )
        return

    _CART_STORAGE.pop(thread_id, None)
    _CART_CHECKOUTS.pop(thread_id, None)
    logger.info("Carrito de la sesión %s vaciado tras pago aprobado", thread_id)


@router.post("/webhook")
async def wompi_webhook(request: Request):
    """Recibe y valida eventos `transaction.updated` de Wompi."""
    raw_body = await request.body()
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="JSON inválido")

    if not isinstance(body, dict) or not await _verify_signature(body):
        raise HTTPException(status_code=401, detail="Firma de Wompi inválida")

    if body.get("event") == "transaction.updated":
        txn = (body.get("data") or {}).get("transaction") or {}
        txn_id = txn.get("id")
        if txn_id and txn_id not in _PROCESSED_WOMPI_EVENTS:
            _PROCESSED_WOMPI_EVENTS.add(txn_id)
            order = _find_order_for_transaction(txn)
            if order:
                wompi_status = txn.get("status")
                order["wompi_status"] = wompi_status
                order["transaction_id"] = txn_id
                order["status"] = _STATUS_MAP.get(wompi_status, order["status"])
                logger.info(
                    "Pedido %s actualizado a %s (Wompi: %s)",
                    order["order_id"], order["status"], wompi_status
                )
                if wompi_status == "APPROVED":
                    _clear_cart_if_paid_order_is_current(order)
            else:
                logger.info("Evento Wompi %s sin pedido asociado (ref=%s)", txn_id, txn.get("reference"))

    return {"received": True}


@router.get("/orders/{order_id}")
async def get_payment_order(
    order_id: str,
    user: dict = Depends(require_user),
):
    """Consulta el estado de pago de un pedido propio (el admin puede ver todos)."""
    oid = re.sub(r"[^A-Za-z0-9_-]", "", order_id)[:48].upper()
    order = _ORDER_STORAGE.get(oid)
    if not order:
        raise HTTPException(status_code=404, detail="Pedido no encontrado")
    if not can_access_order(user, order):
        raise HTTPException(status_code=403, detail="No tienes permiso para este pedido")
    return order
