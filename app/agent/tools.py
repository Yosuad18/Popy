"""Herramientas del restaurante Popy que el agente LangGraph puede invocar."""

import asyncio
import concurrent.futures
import re
import time
from typing import Dict, List, Optional

from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

# Importamos la función RAG multi-colección de Chroma Cloud
from app.rag.retriever import ask_popy_bot
from app.config import settings
from app.services import cart as cart_service
from app.services.permissions import can_access_order
from app.services.wompi_mcp import create_payment_link

# El carrito y el catálogo oficial viven en app.services.cart (nunca los calcula el LLM)
_CART_STORAGE = cart_service._CART_STORAGE
_THREAD_OWNERS = cart_service._THREAD_OWNERS
ensure_thread_owner = cart_service.ensure_thread_owner

# Almacén de pedidos en memoria, keyed por order_id
_ORDER_STORAGE: Dict[str, dict] = {}
_ORDER_COUNTER = 1000

# Relación link de pago de Wompi -> order_id, y deduplicación de eventos webhook
_PAYMENT_LINK_ORDERS: Dict[str, str] = {}
_PROCESSED_WOMPI_EVENTS: set[str] = set()

# Checkout vigente por sesión, ligado a la firma exacta del carrito
_CART_CHECKOUTS: Dict[str, dict] = {}

# Wompi exige un monto mínimo en centavos para crear links de pago
WOMPI_MIN_AMOUNT_IN_CENTS = cart_service.WOMPI_MIN_AMOUNT_IN_CENTS

_ROLES_PERMITIDOS = ("user", "admin")
_PII_PATTERN = re.compile(
    r"\b(usuario|usuarios|cc|c[eé]dula|identificaci[oó]n|apellido|g[eé]nero|edad)\b",
    re.IGNORECASE,
)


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
    """Devuelve el carrito del hilo (fuente: app.services.cart)."""
    return cart_service.get_cart(thread_id)


def _cart_fingerprint(view: dict) -> str:
    """Firma determinista del carrito calculado por el backend."""
    return cart_service.cart_fingerprint(view)


def _invalidate_cart_checkout(thread_id: str) -> None:
    """Descarta el checkout cacheado cuando el carrito cambia (sin borrar el mapping del webhook)."""
    _CART_CHECKOUTS.pop(thread_id, None)


cart_service.register_change_hook(_invalidate_cart_checkout)


def _create_order(thread_id: str, view: dict, user_id: Optional[int] = None) -> dict:
    """Registra un pedido con el total exacto calculado por el backend, sin vaciarlo."""
    global _ORDER_COUNTER
    _ORDER_COUNTER += 1
    order_id = f"ORD-{int(time.time())}-{_ORDER_COUNTER}"
    order = {
        "order_id": order_id,
        "items": [dict(item) for item in view["items"]],
        "total": view["total"],
        "amount_in_cents": view["amount_in_cents"],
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
    """Devuelve (pedido, url) para el total exacto calculado por el backend.

    Reutiliza el link vigente si el carrito no cambió; si cambió, crea uno nuevo vía MCP.
    """
    view = cart_service.get_cart_view(thread_id)
    if not view["items"]:
        return None, "Tu carrito está vacío. Primero añade productos con los botones del menú."
    amount_in_cents = view["amount_in_cents"]
    if amount_in_cents < WOMPI_MIN_AMOUNT_IN_CENTS:
        return None, (
            f"El total del carrito es ${amount_in_cents / 100:.2f} COP, pero Wompi requiere "
            f"un mínimo de ${WOMPI_MIN_AMOUNT_IN_CENTS / 100:.2f} COP. "
            "Suma más productos y pulsa «Pagar total» de nuevo."
        )

    fingerprint = _cart_fingerprint(view)
    cached = _CART_CHECKOUTS.get(thread_id)
    if cached and cached.get("cart_fingerprint") == fingerprint and cached.get("payment_url"):
        order = _ORDER_STORAGE.get(cached["order_id"])
        if order and order.get("wompi_status") != "APPROVED":
            return order, cached["payment_url"]

    order = _create_order(thread_id, view, user_id)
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


def _catalog_item_from_name(product_name: str) -> Optional[dict]:
    """Resuelve el producto ONLY en el catálogo oficial (precio jamás del LLM ni del RAG)."""
    return cart_service.find_catalog_item_by_name(_clean_product_name(product_name))


@tool
def add_to_cart(product_name: str, quantity: int, config: RunnableConfig) -> str:
    """Suma unidades de un producto del catálogo oficial; precio y total los calcula el backend.
    Args:
        product_name: Nombre exacto del producto del menú (ej. 'Ajiaco Santafereño').
        quantity: Unidades enteras a sumar (1..99).
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if isinstance(quantity, bool) or quantity < 1 or quantity > 99:
        return "La cantidad debe estar entre 1 y 99."

    item = _catalog_item_from_name(product_name)
    if item is None:
        return "Ese producto no existe en el menú oficial. Usa los botones del menú para elegir uno."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    try:
        view = cart_service.adjust_item(thread_id, item["item_id"], int(quantity))
    except cart_service.CartError as exc:
        return str(exc)
    return f"🛒 '{item['name']}' actualizado.\n\n{cart_service.format_cart_view(view)}"


@tool
def view_cart(config: RunnableConfig) -> str:
    """Muestra el carrito con el total calculado por el backend; el asistente debe mostrarlo literalmente.
    Úsala cuando el usuario pida 'mi carrito', 'ver carrito', 'cuánto debo' o 'el total'.
    Esta herramienta NO genera el enlace de pago: para eso usa pay_cart_total."""
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    return cart_service.format_cart_view(cart_service.get_cart_view(thread_id))


@tool
def remove_from_cart(product_name: str, config: RunnableConfig, quantity: Optional[int] = None) -> str:
    """Quita unidades de un producto del carrito mediante el backend.
    Args:
        product_name: Nombre del producto a quitar.
        quantity: Unidades a restar. Si se omite, se elimina el producto completo.
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if quantity is not None and (isinstance(quantity, bool) or quantity < 1 or quantity > 99):
        return "La cantidad a quitar debe estar entre 1 y 99."

    item = _catalog_item_from_name(product_name)
    if item is None:
        return "Ese producto no existe en el menú oficial."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    current = 0
    for entry in cart_service.get_cart(thread_id):
        if entry["item_id"] == item["item_id"]:
            current = int(entry["quantity"])
            break
    if current == 0:
        return f"El producto '{item['name']}' no está en tu carrito."

    delta = -current if quantity is None or quantity >= current else -int(quantity)
    try:
        view = cart_service.adjust_item(thread_id, item["item_id"], delta)
    except cart_service.CartError as exc:
        return str(exc)
    return f"🗑️ '{item['name']}' actualizado.\n\n{cart_service.format_cart_view(view)}"


@tool
def update_cart_quantity(product_name: str, quantity: int, config: RunnableConfig) -> str:
    """Fija la cantidad exacta de un producto del catálogo oficial (0 elimina el producto).
    Args:
        product_name: Nombre del producto.
        quantity: Cantidad total deseada (0..99), calculada y validada por el backend.
    """
    denial = _check_tool_permissions(config)
    if denial:
        return denial
    if isinstance(quantity, bool) or quantity < 0 or quantity > 99:
        return "La cantidad debe estar entre 0 y 99."

    item = _catalog_item_from_name(product_name)
    if item is None:
        return "Ese producto no existe en el menú oficial."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    try:
        view = cart_service.set_quantity(thread_id, item["item_id"], int(quantity))
    except cart_service.CartError as exc:
        return str(exc)
    return f"🔢 '{item['name']}' actualizado.\n\n{cart_service.format_cart_view(view)}"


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


# Lista completa de herramientas del backend (mutaciones de carrito solo vía botones/API)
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

# Herramientas expuestas al LLM: sin mutación de carrito ni aritmética controlable por prompt.
# El carrito se edita exclusivamente mediante los botones que llaman a /api/cart.
CHAT_TOOLS = [
    search_catalog,
    view_cart,
    pay_cart_total,
    get_order_status,
]
