"""API determinista del carrito: botones del frontend llaman a estas funciones.

El LLM no participa en la suma de precios, cantidades ni totales:
todo se calcula en app.services.cart con el catálogo oficial y centavos enteros.
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app.agent.tools import _ensure_cart_checkout
from app.services import cart as cart_service
from app.services.permissions import require_user

router = APIRouter(prefix="/api/cart", tags=["Cart"])

_THREAD_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class ThreadRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(..., min_length=1, max_length=64, pattern=_THREAD_PATTERN)


class AdjustItemRequest(ThreadRef):
    item_id: int = Field(..., ge=1, le=10000)
    delta: int = Field(..., ge=-99, le=99)


class SetQuantityRequest(ThreadRef):
    quantity: int = Field(..., ge=0, le=99)


def _validate_thread(thread_id: str, user: dict) -> str:
    """Validación explícita de sesión y dueño antes de tocar el carrito."""
    if not thread_id or len(thread_id) > 64:
        raise HTTPException(status_code=422, detail="Sesión no válida")
    elif not cart_service.ensure_thread_owner(thread_id, user["id"]):
        raise HTTPException(status_code=403, detail="Esta sesión pertenece a otro usuario")
    else:
        return thread_id


@router.get("/menu")
async def get_official_menu(_user: dict = Depends(require_user)):
    """Catálogo oficial con precios fijos del servidor (no negociables por prompt)."""
    return {"items": cart_service.get_menu()}


@router.get("")
async def get_cart(thread_id: str, user: dict = Depends(require_user)):
    """Devuelve el carrito con subtotales y total calculados por el backend."""
    _validate_thread(thread_id, user)
    return cart_service.get_cart_view(thread_id)


@router.post("/items")
async def adjust_cart_item(payload: AdjustItemRequest, user: dict = Depends(require_user)):
    """Suma (delta > 0) o resta (delta < 0) unidades de un producto del menú."""
    thread_id = _validate_thread(payload.thread_id, user)
    if payload.delta == 0:
        raise HTTPException(status_code=422, detail="La cantidad a sumar o restar no puede ser 0")
    try:
        return cart_service.adjust_item(thread_id, payload.item_id, payload.delta)
    except cart_service.CartError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/items/{item_id}")
async def set_item_quantity(
    item_id: int,
    payload: SetQuantityRequest,
    user: dict = Depends(require_user),
):
    """Fija la cantidad exacta de un producto (0 lo elimina)."""
    thread_id = _validate_thread(payload.thread_id, user)
    try:
        return cart_service.set_quantity(thread_id, item_id, payload.quantity)
    except cart_service.CartError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/items/{item_id}")
async def remove_cart_item(
    item_id: int,
    thread_id: str,
    user: dict = Depends(require_user),
):
    """Elimina un producto del carrito."""
    _validate_thread(thread_id, user)
    try:
        return cart_service.set_quantity(thread_id, item_id, 0)
    except cart_service.CartError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("")
async def clear_cart(thread_id: str, user: dict = Depends(require_user)):
    """Vacía el carrito de la sesión del usuario."""
    _validate_thread(thread_id, user)
    return cart_service.clear_cart(thread_id)


@router.post("/checkout")
async def checkout_cart(payload: ThreadRef, request: Request, user: dict = Depends(require_user)):
    """Genera el cobro de Wompi usando exclusivamente el total calculado por el backend."""
    thread_id = _validate_thread(payload.thread_id, user)
    view = cart_service.get_cart_view(thread_id)
    order, result = _ensure_cart_checkout(
        thread_id, cart_service.get_cart(thread_id), user["id"]
    )
    if order is None:
        raise HTTPException(status_code=400, detail=result)
    return {
        "order_id": order["order_id"],
        "total": view["total"],
        "amount_in_cents": view["amount_in_cents"],
        "payment_url": result,
        "status": order["status"],
    }
