"""Carrito determinista del backend: catálogo y aritmética nunca los realiza el LLM.

Todos los precios provienen de MENU_ITEMS (dataset del servidor) y los cálculos
se hacen en enteros (centavos) con validación explícita if/elif/else.
"""

import hashlib
import json
import re
from typing import Callable, Dict, List, Optional

from app.data.restaurant_data import MENU_ITEMS

WOMPI_MIN_AMOUNT_IN_CENTS = 150000
MAX_QUANTITY_PER_ITEM = 99
_THREAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class CartError(ValueError):
    """Entrada inválida o producto fuera del catálogo oficial."""


def _build_catalog() -> Dict[int, dict]:
    catalog: Dict[int, dict] = {}
    for entry in MENU_ITEMS:
        item_id = int(entry["item_id"])
        price_cents = round(float(entry["precio"]) * 100)
        if price_cents <= 0:
            raise CartError(f"Precio inválido en el catálogo para item_id={item_id}")
        catalog[item_id] = {
            "item_id": item_id,
            "name": str(entry["nombre"]).strip(),
            "price_cents": price_cents,
            "unit_price": price_cents / 100,
            "tipo": str(entry["tipo"]),
            "descripcion": str(entry["descripcion"]),
        }
    return catalog


CATALOG: Dict[int, dict] = _build_catalog()

# Almacén en memoria por hilo/sesión, propiedad exclusiva del backend
_CART_STORAGE: Dict[str, List[dict]] = {}
_THREAD_OWNERS: Dict[str, int] = {}
_CHANGE_HOOKS: List[Callable[[str], None]] = []


def register_change_hook(fn: Callable[[str], None]) -> None:
    """Permite invalidar checkouts cacheados cuando cambia el carrito."""
    _CHANGE_HOOKS.append(fn)


def _notify_change(thread_id: str) -> None:
    for hook in _CHANGE_HOOKS:
        hook(thread_id)


def validate_thread_id(thread_id: str, user_id: int) -> str:
    """Valida formato y propiedad del hilo con if/elif/else."""
    if not isinstance(thread_id, str) or not _THREAD_ID_RE.match(thread_id):
        raise CartError("Identificador de sesión no válido")
    elif thread_id not in _THREAD_OWNERS:
        _THREAD_OWNERS[thread_id] = int(user_id)
        return thread_id
    elif _THREAD_OWNERS[thread_id] != int(user_id):
        raise CartError("Esta sesión pertenece a otro usuario")
    else:
        return thread_id


def ensure_thread_owner(thread_id: str, user_id: int) -> bool:
    """Compatibilidad con la validación del router de chat."""
    try:
        validate_thread_id(thread_id, user_id)
        return True
    except CartError:
        return False


def get_menu() -> List[dict]:
    """Devuelve el catálogo oficial (sin precios negociables)."""
    return [
        {k: v for k, v in CATALOG[iid].items() if k != "price_cents"}
        for iid in sorted(CATALOG)
    ]


def get_catalog_item(item_id) -> Optional[dict]:
    """Solo acepta IDs enteros del catálogo; rechaza booleanos y strings inyectados."""
    if isinstance(item_id, bool) or not isinstance(item_id, int):
        return None
    if item_id not in CATALOG:
        return None
    return CATALOG[item_id]


def find_catalog_item_by_name(name: str) -> Optional[dict]:
    """Resuelve un nombre a un único producto del catálogo oficial (sin precios del LLM)."""
    needle = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip().casefold()
    if not needle or len(needle) > 100:
        return None
    exact = [item for item in CATALOG.values() if item["name"].casefold() == needle]
    if len(exact) == 1:
        return exact[0]
    partial = [
        item for item in CATALOG.values()
        if needle in item["name"].casefold() or item["name"].casefold() in needle
    ]
    return partial[0] if len(partial) == 1 else None


def get_cart(thread_id: str) -> List[dict]:
    return _CART_STORAGE.setdefault(thread_id, [])


def clear_cart(thread_id: str) -> dict:
    _CART_STORAGE[thread_id] = []
    _notify_change(thread_id)
    return get_cart_view(thread_id)


def get_cart_view(thread_id: str) -> dict:
    """Calcula subtotales y total en centavos enteros: única fuente de verdad."""
    total_cents = 0
    items: List[dict] = []
    for entry in get_cart(thread_id):
        item_id = int(entry["item_id"])
        catalog_item = CATALOG.get(item_id)
        if catalog_item is None:
            continue
        unit_cents = catalog_item["price_cents"]
        quantity = int(entry["quantity"])
        subtotal_cents = unit_cents * quantity
        total_cents += subtotal_cents
        items.append({
            "item_id": item_id,
            "name": catalog_item["name"],
            "unit_price": unit_cents / 100,
            "quantity": quantity,
            "subtotal": subtotal_cents / 100,
            "subtotal_cents": subtotal_cents,
        })

    items.sort(key=lambda row: row["item_id"])
    return {
        "items": items,
        "total": total_cents / 100,
        "total_cents": total_cents,
        "amount_in_cents": total_cents,
        "min_amount_in_cents": WOMPI_MIN_AMOUNT_IN_CENTS,
        "can_checkout": total_cents >= WOMPI_MIN_AMOUNT_IN_CENTS,
    }


def fingerprint_items(items: List[dict]) -> str:
    """Firma determinista para comparar carrito vigente vs. pedido pagado."""
    payload = []
    for row in items:
        quantity = int(row["quantity"])
        if "subtotal_cents" in row:
            cents = int(row["subtotal_cents"])
        else:
            unit_cents = int(row.get("price_cents", round(float(row.get("price", 0)) * 100)))
            cents = unit_cents * quantity
        payload.append({
            "id": int(row.get("item_id", 0)),
            "qty": quantity,
            "cents": cents,
        })
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def cart_fingerprint(view: dict) -> str:
    return fingerprint_items(view.get("items", []))


def format_cart_view(view: dict) -> str:
    """Texto canónico del carrito: el agente debe mostrarlo literalmente."""
    items = view.get("items", [])
    if not items:
        return (
            "Tu carrito está vacío. Usa los botones «+» / «−» del menú "
            "para sumar o quitar productos: el servidor calcula el total."
        )
    lines = ["🛒 Tu carrito:"]
    for item in items:
        lines.append(
            f"   - {item['name']} - ${item['unit_price']:.2f} x {item['quantity']} "
            f"= ${item['subtotal']:.2f}"
        )
    lines.append(f"\n💰 Total: ${view['total']:.2f} COP")
    if not view["can_checkout"]:
        lines.append(
            f"   ⚠️ Wompi requiere un mínimo de "
            f"${view['min_amount_in_cents'] / 100:.2f} COP para generar el cobro."
        )
    lines.append("\n¿Todo listo? Usa «Pagar total» o los botones del carrito.")
    return "\n".join(lines)


def _apply_delta(thread_id: str, item_id: int, delta: int) -> dict:
    """Suma o resta unidades enteras de un producto del catálogo oficial."""
    catalog_item = get_catalog_item(item_id)
    if catalog_item is None:
        raise CartError("Ese producto no existe en el menú oficial.")
    if isinstance(delta, bool) or not isinstance(delta, int):
        raise CartError("La cantidad debe ser un número entero.")
    if delta < -MAX_QUANTITY_PER_ITEM or delta > MAX_QUANTITY_PER_ITEM:
        raise CartError(f"La cantidad debe estar entre -{MAX_QUANTITY_PER_ITEM} y {MAX_QUANTITY_PER_ITEM}.")

    cart = get_cart(thread_id)
    existing = None
    for entry in cart:
        if entry["item_id"] == catalog_item["item_id"]:
            existing = entry
            break

    current = int(existing["quantity"]) if existing else 0
    new_quantity = current + delta
    if new_quantity < 0 or new_quantity > MAX_QUANTITY_PER_ITEM:
        raise CartError(
            f"Cantidad no válida: {product_phrase(catalog_item['name'], current, delta)}"
        )

    if new_quantity == 0:
        if existing is not None:
            cart.remove(existing)
    elif existing is not None:
        existing["quantity"] = new_quantity
        existing["price_cents"] = catalog_item["price_cents"]
    else:
        cart.append({
            "item_id": catalog_item["item_id"],
            "name": catalog_item["name"],
            "price_cents": catalog_item["price_cents"],
            "quantity": new_quantity,
        })

    _notify_change(thread_id)
    return get_cart_view(thread_id)


def product_phrase(name: str, current: int, delta: int) -> str:
    return f"{name} tiene {current} unidad(es); no se puede {'restar' if delta < 0 else 'sumar'} {abs(delta)}."


def adjust_item(thread_id: str, item_id: int, delta: int) -> dict:
    """Suma (delta > 0) o resta (delta < 0) unidades; el backend calcula el total."""
    return _apply_delta(thread_id, item_id, delta)


def set_quantity(thread_id: str, item_id: int, quantity: int) -> dict:
    """Fija la cantidad exacta (0 elimina el producto)."""
    catalog_item = get_catalog_item(item_id)
    if catalog_item is None:
        raise CartError("Ese producto no existe en el menú oficial.")
    if isinstance(quantity, bool) or not isinstance(quantity, int):
        raise CartError("La cantidad debe ser un número entero.")
    if quantity < 0 or quantity > MAX_QUANTITY_PER_ITEM:
        raise CartError(f"La cantidad debe estar entre 0 y {MAX_QUANTITY_PER_ITEM}.")

    cart = get_cart(thread_id)
    existing = None
    for entry in cart:
        if entry["item_id"] == catalog_item["item_id"]:
            existing = entry
            break
    delta = quantity - (int(existing["quantity"]) if existing else 0)
    if delta == 0:
        return get_cart_view(thread_id)
    return _apply_delta(thread_id, item_id, delta)
