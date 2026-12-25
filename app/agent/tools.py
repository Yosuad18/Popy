"""Herramientas del restaurante Popy que el agente LangGraph puede invocar."""

import asyncio
import concurrent.futures
import hashlib
import json
import re
import time
from typing import Dict, List, Optional

from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

# Importamos la función RAG multi-colección de Chroma Cloud
from app.rag.retriever import ask_popy_bot
from app.config import settings
from app.services.permissions import can_access_order
from app.services.wompi_mcp import create_payment_link

# Almacén de carritos en memoria, keyed por thread_id/sesión
_CART_STORAGE: Dict[str, List[dict]] = {}

# Propietario de cada hilo (thread_id -> user_id), evita secuestro de carritos
_THREAD_OWNERS: Dict[str, int] = {}

# Almacén de pedidos en memoria, keyed por order_id
_ORDER_STORAGE: Dict[str, dict] = {}
_ORDER_COUNTER = 1000

# Relación link de pago de Wompi -> order_id, y deduplicación de eventos webhook
_PAYMENT_LINK_ORDERS: Dict[str, str] = {}
_PROCESSED_WOMPI_EVENTS: set[str] = set()

# Checkout vigente por sesión, ligado a la firma exacta del carrito
_CART_CHECKOUTS: Dict[str, dict] = {}

# Wompi exige un monto mínimo en centavos para crear links de pago
WOMPI_MIN_AMOUNT_IN_CENTS = 150000

_CART_GUIDANCE = (
    "¿Todo listo? Dime «pagar total» para generar el pago, "
    "o dime qué sumar o quitar antes."
)

_ROLES_PERMITIDOS = ("user", "admin")
_PII_PATTERN = re.compile(
    r"\b(usuario|usuarios|cc|c[eé]dula|identificaci[oó]n|apellido|g[eé]nero|edad)\b",
    re.IGNORECASE,
)


def ensure_thread_owner(thread_id: str, user_id: int) -> bool:
    """Valida con if/elif que el hilo pertenezca al usuario autenticado."""
    if not thread_id or len(thread_id) > 64:
        return False
    elif thread_id not in _THREAD_OWNERS:
        _THREAD_OWNERS[thread_id] = user_id
        return True
    elif _THREAD_OWNERS[thread_id] != user_id:
        return False
    else:
        return True


def _actor_from_config(config: RunnableConfig) -> dict:
    conf = config.get("configurable", {}) if config else {}
    return {
        "id": conf.get("user_id"),
        "role": conf.get("role", "user"),
    }


def _check_tool_permissions(config: RunnableConfig, require_admin: bool = False) -> Optional[str]:
    """Validación explícita de rol dentro del agente (defensa en profundidad)."""
    actor = _actor_from_config(config)
    role = actor["role"]
    if role not in _ROLES_PERMITIDOS:
        return "Rol no autorizado para ejecutar esta herramienta."
    elif require_admin and role != "admin":
        return "Esta información está restringida al administrador."
    else:
        return None


def _clean_product_name(product_name: str, max_len: int = 100) -> str:
    """Normaliza y limita textos de herramientas para evitar entradas maliciosas."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", str(product_name or "")).strip()
    return cleaned[:max_len]


def _run_async(coro):
    """Ejecuta una corutina tanto desde contexto síncrono como async."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _generate_checkout(order: dict) -> str:
    """Genera el Web Checkout de Wompi vía MCP para un pedido existente."""
    order_id = order["order_id"]
    amount_in_cents = round(float(order["total"]) * 100)

    # Modo demo Sandbox: reutilizar siempre un link fijo configurado en .env
    if settings.WOMPI_FIXED_CHECKOUT_URL:
        fixed_url = settings.WOMPI_FIXED_CHECKOUT_URL.strip()
        link_id = fixed_url.rstrip("/").split("/")[-1]
        order["payment_link_id"] = link_id
        order["payment_url"] = fixed_url
        order["amount_in_cents"] = amount_in_cents
        order.pop("payment_error", None)
        _PAYMENT_LINK_ORDERS[link_id] = order_id
        return fixed_url

    if not settings.wompi_is_configured:
        order["payment_error"] = "Credenciales de Wompi no configuradas en .env"
        return "⚠️ Wompi no está configurado todavía (faltan WOMPI_PUBLIC_KEY / WOMPI_PRIVATE_KEY)."

    try:
        link = _run_async(create_payment_link(
            order_id=order_id,
            amount_in_cents=amount_in_cents,
            description=f"Pedido {order_id} - Restaurante Popy",
        ))
    except Exception as exc:
        order["payment_error"] = str(exc)
        return f"⚠️ No se pudo generar el enlace de pago en Wompi: {exc}"

    order["payment_link_id"] = link["id"]
    order["payment_url"] = link["url"]
    order["amount_in_cents"] = amount_in_cents
    order.pop("payment_error", None)
    _PAYMENT_LINK_ORDERS[link["id"]] = order_id
    return link["url"]


def _get_cart(thread_id: str) -> List[dict]:
    """Returns the cart for the given session, creating it if needed."""
    return _CART_STORAGE.setdefault(thread_id, [])


def _cart_total(cart: List[dict]) -> float:
    return sum(float(item["price"]) * int(item["quantity"]) for item in cart)


def _format_product_line(item: dict) -> str:
    subtotal = item["price"] * item["quantity"]
    return f"   - {item['name']} - ${item['price']:.2f} x {item['quantity']} = ${subtotal:.2f}"


def _cart_fingerprint(cart: List[dict]) -> str:
    """Firma determinista del carrito (productos, cantidades y precios)."""
    payload = [
        {
            "name": str(item["name"]).strip().lower(),
            "price": round(float(item["price"]), 2),
            "quantity": int(item["quantity"]),
        }
        for item in cart
    ]
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _format_cart(cart: List[dict]) -> str:
    """Muestra el carrito con el total sumado automáticamente y la guía de pago."""
    if not cart:
        return (
            "Tu carrito está vacío. Puedes pedirme «ver menú» para elegir productos "
            "y luego añadirlos al carrito."
        )
    lines = ["🛒 Tu carrito:"]
    for item in cart:
        lines.append(_format_product_line(item))
    total = _cart_total(cart)
    cents = round(total * 100)
    lines.append(f"\n💰 Total: ${total:.2f} COP")
    if cents < WOMPI_MIN_AMOUNT_IN_CENTS:
        lines.append(
            f"   ⚠️ Wompi requiere un mínimo de ${WOMPI_MIN_AMOUNT_IN_CENTS / 100:.2f} COP para generar el cobro."
        )
    lines.append(f"\n{_CART_GUIDANCE}")
    return "\n".join(lines)


def _invalidate_cart_checkout(thread_id: str) -> None:
    """Descarta el checkout cacheado cuando el carrito cambia (sin borrar el mapping del webhook)."""
    _CART_CHECKOUTS.pop(thread_id, None)


def _find_cart_item(cart: List[dict], product_name: str):
    """Busca un producto por coincidencia exacta o única parcial."""
    needle = product_name.strip().lower()
    for item in cart:
        if item["name"].lower() == needle:
            return item
    matches = [
        item for item in cart
        if needle in item["name"].lower() or item["name"].lower() in needle
    ]
    return matches[0] if len(matches) == 1 else None


def _parse_price(text: str) -> Optional[float]:
    """Extrae un precio en COP de una respuesta del catálogo."""
    for match in re.finditer(r"\$\s*(\d[\d.,]*)", text):
        raw = match.group(1)
        if "." in raw and "," in raw:
            raw = raw.replace(".", "").replace(",", ".")
        elif "," in raw and re.search(r",\d{3}\b", raw):
            raw = raw.replace(",", "")
        elif "." in raw and re.search(r"\.\d{3}\b", raw):
            raw = raw.replace(".", "")
        else:
            raw = raw.replace(",", ".")
        try:
            value = float(raw)
        except ValueError:
            continue
        if value > 0:
            return round(value, 2)
    return None


def _lookup_product_price(product_name: str) -> Optional[float]:
    """Busca el precio unitario en el catálogo RAG para no inventar precios."""
    try:
        answer = ask_popy_bot(
            f"Precio unitario en COP del producto '{product_name}' en el menú. "
            "Indica el nombre exacto del plato o bebida y su precio numérico."
        )
    except Exception:
        return None
    text = str(answer or "")
    needle = product_name.strip().lower()
    lines = [ln for ln in text.splitlines() if needle in ln.lower()] or text.splitlines()
    for line in lines:
        price = _parse_price(line)
        if price is not None:
            return price
    return None


def _create_order(thread_id: str, cart: List[dict], user_id: Optional[int] = None) -> dict:
    """Registra un pedido con el total exacto del carrito, sin vaciarlo."""
    global _ORDER_COUNTER
    total = _cart_total(cart)
    _ORDER_COUNTER += 1
    order_id = f"ORD-{int(time.time())}-{_ORDER_COUNTER}"
    order = {
        "order_id": order_id,
        "items": [dict(item) for item in cart],
        "total": round(total, 2),
        "amount_in_cents": round(total * 100),
        "status": "Pendiente de pago",
        "payment_link_id": None,
        "payment_url": None,
        "wompi_status": None,
        "transaction_id": None,
        "thread_id": thread_id,
        "user_id": user_id,
    }
    _ORDER_STORAGE[order_id] = order
    return order


def _ensure_cart_checkout(thread_id: str, cart: List[dict], user_id: Optional[int] = None):
    """Devuelve (pedido, url) para el total exacto del carrito.

    Reutiliza el link vigente si el carrito no cambió; si cambió, crea uno nuevo vía MCP.
    """
    if not cart:
        return None, "Tu carrito está vacío. Primero añade productos."
    amount_in_cents = round(_cart_total(cart) * 100)
    if amount_in_cents < WOMPI_MIN_AMOUNT_IN_CENTS:
        return None, (
            f"El total del carrito es ${amount_in_cents / 100:.2f} COP, pero Wompi requiere "
            f"un mínimo de ${WOMPI_MIN_AMOUNT_IN_CENTS / 100:.2f} COP. "
            "Suma más productos y dime «pagar total» de nuevo."
        )

    fingerprint = _cart_fingerprint(cart)
    cached = _CART_CHECKOUTS.get(thread_id)
    if cached and cached.get("cart_fingerprint") == fingerprint and cached.get("payment_url"):
        order = _ORDER_STORAGE.get(cached["order_id"])
        if order and order.get("wompi_status") != "APPROVED":
            return order, cached["payment_url"]

    order = _create_order(thread_id, cart, user_id)
    payment_url = _generate_checkout(order)
    if not order.get("payment_url"):
        return None, payment_url

    _CART_CHECKOUTS[thread_id] = {
        "order_id": order["order_id"],
        "payment_link_id": order["payment_link_id"],
        "payment_url": order["payment_url"],
        "amount_in_cents": amount_in_cents,
        "cart_fingerprint": fingerprint,
    }
    return order, order["payment_url"]


@tool
def search_catalog(query: str, config: RunnableConfig) -> str:
    """Busca en la base de datos vectorial de Popy: menú (comida, bebidas, precios), pedidos (detalle, cantidades, total, estado) y descuentos vigentes.
    Los datos personales de usuarios (CC, nombres, edad, género) solo están disponibles para el administrador.
    Ejemplos: 'bandeja paisa', 'precio del ajiaco', 'plato 3', 'pedido ORD-2001', 'descuento de estudiantes'."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial

    q = _clean_product_name(query, max_len=400)
    if not q:
        return "Por favor especifica qué deseas buscar en la base de datos."

    # Validación explícita de permisos sobre datos personales
    actor = _actor_from_config(config)
    if actor["role"] != "admin" and _PII_PATTERN.search(q):
        return "La consulta de datos personales de usuarios está restringida al administrador."

    return ask_popy_bot(q, role=actor["role"])


@tool
def add_to_cart(product_name: str, quantity: int, config: RunnableConfig, price: Optional[float] = None) -> str:
    """Añade un producto al carrito o suma unidades si ya está.
    Args:
        product_name: Nombre del producto (ej. 'Ajiaco').
        quantity: Cantidad de unidades a añadir (debe ser >= 1).
        price: Precio unitario en COP. Si se omite, se consulta en el menú de ChromaDB.
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if quantity < 1 or quantity > 99:
        return "La cantidad debe estar entre 1 y 99."

    name = _clean_product_name(product_name)
    if not name:
        return "Indica el nombre del producto."
    if price is None:
        price = _lookup_product_price(name)
        if price is None:
            return (
                f"No encontré el precio de '{name}' en el menú. "
                "Dime el precio unitario o elige un producto de la carta."
            )
    if price <= 0 or price > 100_000_000:
        return "El precio unitario debe ser mayor a 0 y dentro de un rango válido."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)

    for item in cart:
        if item["name"].lower() == name.lower():
            item["quantity"] += quantity
            _invalidate_cart_checkout(thread_id)
            return (
                f"🛒 '{name}' actualizado en el carrito (+{quantity}, cantidad total: {item['quantity']})."
                f"\n\n{_format_cart(cart)}"
            )

    cart.append({"name": name, "price": round(float(price), 2), "quantity": quantity})
    _invalidate_cart_checkout(thread_id)
    return (
        f"🛒 '{name}' añadido al carrito (cantidad: {quantity}). Precio unitario: ${price:.2f}."
        f"\n\n{_format_cart(cart)}"
    )


@tool
def view_cart(config: RunnableConfig) -> str:
    """Muestra el contenido actual del carrito y el total exacto a pagar, con las instrucciones para editarlo o pagarlo.
    Úsala cuando el usuario pida 'mi carrito', 'ver carrito', 'cuánto debo' o 'el total'.
    Esta herramienta NO genera el enlace de pago: para eso usa pay_cart_total."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    return _format_cart(_get_cart(thread_id))


@tool
def remove_from_cart(product_name: str, config: RunnableConfig, quantity: Optional[int] = None) -> str:
    """Quita un producto del carrito o reduce su cantidad.
    Args:
        product_name: Nombre del producto a quitar.
        quantity: Unidades a quitar. Si se omite o es mayor a la cantidad actual, se elimina el producto completo.
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if quantity is not None and (quantity < 1 or quantity > 99):
        return "La cantidad a quitar debe estar entre 1 y 99."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    item = _find_cart_item(cart, _clean_product_name(product_name))
    if not item:
        return f"El producto '{product_name}' no está en tu carrito."

    if quantity is None or quantity >= item["quantity"]:
        cart.remove(item)
        msg = f"🗑️ '{item['name']}' fue eliminado del carrito."
    else:
        item["quantity"] -= quantity
        msg = f"🗑️ Se quitaron {quantity} unidad(es) de '{item['name']}' (quedan {item['quantity']})."

    _invalidate_cart_checkout(thread_id)
    return f"{msg}\n\n{_format_cart(cart)}"


@tool
def update_cart_quantity(product_name: str, quantity: int, config: RunnableConfig) -> str:
    """Fija la cantidad exacta de un producto en el carrito (ej. 'pon 2 ajiacos', 'cambia la limonada a 3').
    Args:
        product_name: Nombre del producto.
        quantity: Cantidad total deseada. Si es 0, elimina el producto del carrito.
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if quantity < 0 or quantity > 99:
        return "La cantidad debe estar entre 0 y 99."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    item = _find_cart_item(cart, _clean_product_name(product_name))
    if not item:
        return f"El producto '{product_name}' no está en tu carrito."

    if quantity == 0:
        cart.remove(item)
        msg = f"🗑️ '{item['name']}' fue eliminado del carrito (cantidad 0)."
    else:
        previous = item["quantity"]
        item["quantity"] = quantity
        msg = f"🔢 '{item['name']}' cambió de {previous} a {quantity} unidad(es)."

    _invalidate_cart_checkout(thread_id)
    return f"{msg}\n\n{_format_cart(cart)}"


@tool
def pay_cart_total(config: RunnableConfig) -> str:
    """Genera (o reutiliza) el enlace de Wompi para pagar el total exacto del carrito.
    Úsala cuando el usuario diga 'pagar total', 'pagar el total', 'pagar mi carrito' o 'generar el cobro'.
    No vacía el carrito: este se vacía cuando Wompi confirma el pago."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    actor = _actor_from_config(config)
    order, result = _ensure_cart_checkout(thread_id, cart, actor["id"])
    if order is None:
        return f"⚠️ {result}"

    return "\n".join([
        f"💳 Pagar ${order['total']:.2f} COP con Wompi: {result}",
        "El carrito se vacía al confirmarse el pago.",
    ])


@tool
def place_order(config: RunnableConfig) -> str:
    """Registra el pedido del carrito y genera el cobro en Wompi por el total exacto.
    El carrito permanece editable hasta que Wompi confirme el pago."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    actor = _actor_from_config(config)
    order, result = _ensure_cart_checkout(thread_id, cart, actor["id"])
    if order is None:
        return f"⚠️ {result}"

    return "\n".join([
        f"💳 Pagar ${order['total']:.2f} COP con Wompi: {result}",
        "El carrito se vacía al confirmarse el pago.",
    ])


@tool
def pay_with_wompi(order_id: str, config: RunnableConfig) -> str:
    """Genera o vuelve a enviar el enlace de pago de Wompi para un pedido existente."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    oid = _clean_product_name(order_id, max_len=48).upper()
    order = _ORDER_STORAGE.get(oid)
    if not order:
        return f"No encontré el pedido {oid}."
    if not can_access_order(_actor_from_config(config), order):
        return "No tienes permiso para acceder a este pedido."

    if order.get("wompi_status") == "APPROVED":
        return f"El pedido {oid} ya está pagado (APPROVED)."

    if order.get("payment_url"):
        return f"💳 Enlace de pago del pedido {oid}: {order['payment_url']}"

    payment_url = _generate_checkout(order)
    if order.get("payment_url"):
        return f"💳 Enlace de pago generado para {oid}: {payment_url}"
    return f"No se pudo generar el enlace de pago para {oid}: {payment_url}"


@tool
def get_order_status(order_id: str, config: RunnableConfig) -> str:
    """Consulta el estado de un pedido por su número de orden (ej. ORD-2001).
    Busca primero en los pedidos de la sesión actual y luego en la base de datos de Chroma."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    actor = _actor_from_config(config)
    oid = _clean_product_name(order_id, max_len=48).upper()
    order = _ORDER_STORAGE.get(oid)
    if order:
        if not can_access_order(actor, order):
            return "No tienes permiso para consultar este pedido."
        lines = [
            f"📦 Pedido {order['order_id']}",
            f"   Estado: {order['status']}",
            f"   Total: ${order['total']:.2f}",
        ]
        if order.get("payment_url"):
            lines.append(f"   💳 Pago pendiente: {order['payment_url']}")
        if order.get("wompi_status"):
            lines.append(f"   Estado Wompi: {order['wompi_status']}")
        lines.append("   Artículos:")
        for item in order["items"]:
            lines.append(f"    - {item['name']} x {item['quantity']}")
        return "\n".join(lines)

    # Fallback: buscar en la colección Pedidos de Chroma Cloud (con rol del usuario)
    return ask_popy_bot(
        f"pedido {oid}: detalle, cantidades, precio total y estado",
        role=actor["role"],
    )


# Lista completa de herramientas exportadas para LangGraph
tools = [
    search_catalog,
    add_to_cart,
    view_cart,
    remove_from_cart,
    update_cart_quantity,
    place_order,
    pay_cart_total,
    pay_with_wompi,
    get_order_status,
]
