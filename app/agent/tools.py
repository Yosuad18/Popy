"""Herramientas del restaurante Popy que el agente LangGraph puede invocar."""

import asyncio
import concurrent.futures
import time
from typing import Dict, List
from langchain_core.tools import tool
from langchain_core.runnables import RunnableConfig

# Importamos la función RAG multi-colección de Chroma Cloud
from app.rag.retriever import ask_popy_bot
from app.config import settings
from app.services.wompi_mcp import create_payment_link

# Almacén de carritos en memoria, keyed por thread_id/sesión
_CART_STORAGE: Dict[str, List[dict]] = {}

# Almacén de pedidos en memoria, keyed por order_id
_ORDER_STORAGE: Dict[str, dict] = {}
_ORDER_COUNTER = 1000

# Relación link de pago de Wompi -> order_id, y deduplicación de eventos webhook
_PAYMENT_LINK_ORDERS: Dict[str, str] = {}
_PROCESSED_WOMPI_EVENTS: set[str] = set()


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


def _format_product_line(item: dict) -> str:
    """Formats a product line for display."""
    subtotal = item["price"] * item["quantity"]
    return f"   - {item['name']} - ${item['price']:.2f} x {item['quantity']} = ${subtotal:.2f}"


def _cart_total(cart: List[dict]) -> float:
    """Computes the total price of the cart."""
    return sum(item["price"] * item["quantity"] for item in cart)


@tool
def search_catalog(query: str) -> str:
    """Busca en la base de datos vectorial de Popy: menú (comida, bebidas, precios), usuarios (CC, nombres, edad, género), pedidos (detalle, cantidades, total, estado) y descuentos vigentes.
    Ejemplos: 'bandeja paisa', 'precio del ajiaco', 'plato 3', 'pedido ORD-2001', 'descuento de estudiantes', 'usuario Carlos'."""
    q = query.strip()
    if not q:
        return "Por favor especifica qué deseas buscar en la base de datos."

    # Consulta semántica directa a Chroma Cloud
    return ask_popy_bot(q)


@tool
def add_to_cart(product_name: str, price: float, quantity: int, config: RunnableConfig) -> str:
    """Añade un producto al carrito de compras del usuario.
    Args:
        product_name: Nombre del producto.
        price: Precio unitario del producto.
        quantity: Cantidad de unidades a añadir.
    """
    if quantity < 1:
        return "La cantidad debe ser al menos 1."

    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)

    for item in cart:
        if item["name"].lower() == product_name.lower():
            item["quantity"] += quantity
            return f"🛒 '{product_name}' actualizado en el carrito (cantidad total: {item['quantity']})."

    cart.append({
        "name": product_name,
        "price": price,
        "quantity": quantity
    })
    return f"🛒 '{product_name}' añadido al carrito (cantidad: {quantity}). Precio unitario: ${price:.2f}."


@tool
def view_cart(config: RunnableConfig) -> str:
    """Muestra el contenido actual del carrito de compras y el total a pagar."""
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    if not cart:
        return "Tu carrito está vacío. Busca productos y pídeme añadirlos al carrito."
    
    lines = ["🛒 Tu carrito:"]
    for item in cart:
        lines.append(_format_product_line(item))
    
    total = _cart_total(cart)
    lines.append(f"\nTotal: ${total:.2f}")
    lines.append("¿Deseas eliminar algún artículo o proceder a realizar el pedido?")
    return "\n".join(lines)


@tool
def remove_from_cart(product_name: str, config: RunnableConfig) -> str:
    """Elimina un producto del carrito indicando su nombre."""
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    for item in cart:
        if item["name"].lower() == product_name.lower():
            cart.remove(item)
            return f"'{product_name}' fue eliminado del carrito."
    return f"El producto '{product_name}' no está en tu carrito."


@tool
def place_order(config: RunnableConfig) -> str:
    """Realiza el pedido con los productos del carrito y genera el cobro en Wompi (Web Checkout)."""
    global _ORDER_COUNTER
    thread_id = config.get("configurable", {}).get("thread_id", "default")
    cart = _get_cart(thread_id)
    if not cart:
        return "No puedes hacer un pedido con el carrito vacío. Primero añade productos."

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
    }
    _ORDER_STORAGE[order_id] = order
    _CART_STORAGE[thread_id] = []

    payment_url = _generate_checkout(order)
    lines = [
        f"✅ ¡Pedido {order_id} creado!",
        f"   Total: ${order['total']:.2f} COP ({order['amount_in_cents']} centavos)",
        f"   Estado: {order['status']}",
    ]
    if order.get("payment_url"):
        lines.append(f"   💳 Paga con Wompi: {payment_url}")
        lines.append("   Tu pago se confirmará automáticamente cuando Wompi notifique el resultado.")
    else:
        lines.append(f"   {payment_url}")
        lines.append(f"   Puedes pedirme «generar enlace de pago para {order_id}» cuando esté listo.")
    lines.append("   Tu carrito ahora está vacío.")
    return "\n".join(lines)


@tool
def pay_with_wompi(order_id: str) -> str:
    """Genera o vuelve a enviar el enlace de pago de Wompi para un pedido existente."""
    oid = order_id.strip().upper()
    order = _ORDER_STORAGE.get(oid)
    if not order:
        return f"No encontré el pedido {oid}."

    if order.get("wompi_status") == "APPROVED":
        return f"El pedido {oid} ya está pagado (APPROVED)."

    if order.get("payment_url"):
        return f"💳 Enlace de pago del pedido {oid}: {order['payment_url']}"

    payment_url = _generate_checkout(order)
    if order.get("payment_url"):
        return f"💳 Enlace de pago generado para {oid}: {payment_url}"
    return f"No se pudo generar el enlace de pago para {oid}: {payment_url}"


@tool
def get_order_status(order_id: str) -> str:
    """Consulta el estado de un pedido por su número de orden (ej. ORD-2001).
    Busca primero en los pedidos de la sesión actual y luego en la base de datos de Chroma."""
    oid = order_id.strip().upper()
    order = _ORDER_STORAGE.get(oid)
    if order:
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

    # Fallback: buscar en la colección Pedidos de Chroma Cloud
    return ask_popy_bot(f"pedido {oid}: detalle, cantidades, precio total y estado")


# Lista completa de herramientas exportadas para LangGraph
tools = [
    search_catalog,
    add_to_cart,
    view_cart,
    remove_from_cart,
    place_order,
    pay_with_wompi,
    get_order_status,
]