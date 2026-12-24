"""Cliente del servidor MCP de Wompi (@codespar/mcp-wompi).

Todas las llamadas a la API de Wompi se hacen a través de las herramientas
expuestas por el MCP, usando llaves desde variables de entorno.
"""

import json
import logging
import os
import shutil
from typing import Any, Dict, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.config import settings

logger = logging.getLogger(__name__)


class WompiMCPError(RuntimeError):
    """Error al iniciar o invocar una herramienta del MCP de Wompi."""


def _mcp_command() -> str:
    if settings.WOMPI_MCP_COMMAND:
        return settings.WOMPI_MCP_COMMAND
    return shutil.which("npx") or shutil.which("npx.cmd") or "npx.cmd"


def _mcp_env() -> Dict[str, str]:
    """Hereda el entorno del proceso y añade solo las credenciales de Wompi."""
    env = os.environ.copy()
    env.update({
        "WOMPI_PUBLIC_KEY": settings.WOMPI_PUBLIC_KEY or "",
        "WOMPI_PRIVATE_KEY": settings.WOMPI_PRIVATE_KEY or "",
        "WOMPI_EVENTS_SECRET": settings.WOMPI_EVENTS_SECRET or "",
        "WOMPI_SANDBOX": "true" if settings.wompi_is_sandbox else "false",
    })
    return env


async def call_wompi_tool(
    tool_name: str, arguments: Optional[Dict[str, Any]] = None
) -> Any:
    """Invoca una herramienta del MCP de Wompi por stdio y devuelve su resultado."""
    if not settings.wompi_is_configured:
        raise WompiMCPError(
            "Wompi no está configurado: define WOMPI_PUBLIC_KEY y WOMPI_PRIVATE_KEY en .env"
        )

    params = StdioServerParameters(
        command=_mcp_command(),
        args=["-y", settings.WOMPI_MCP_PACKAGE],
        env=_mcp_env(),
    )

    try:
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments or {})
    except Exception as exc:
        logger.exception("Error al comunicarse con el MCP de Wompi (%s)", tool_name)
        raise WompiMCPError(f"No se pudo invocar {tool_name} en el MCP de Wompi: {exc}") from exc

    if result.is_error:
        detail = " ".join(
            getattr(block, "text", "") for block in result.content
        ).strip() or "error desconocido"
        raise WompiMCPError(f"MCP de Wompi rechazó {tool_name}: {detail}")

    for block in result.content:
        text = getattr(block, "text", None)
        if text is None:
            continue
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text

    return None


async def create_payment_link(
    order_id: str, amount_in_cents: int, description: str = ""
) -> Dict[str, Any]:
    """Crea un link de Web Checkout usando la herramienta MCP create_payment_link."""
    response = await call_wompi_tool(
        "create_payment_link",
        {
            "name": f"Pedido {order_id} - Popy",
            "description": description or f"Pedido {order_id} - Restaurante Popy",
            "single_use": True,
            "collect_shipping": False,
            "amount_in_cents": int(amount_in_cents),
            "currency": "COP",
        },
    )
    data = response.get("data", response) if isinstance(response, dict) else {}
    link_id = data.get("id")
    if not link_id:
        raise WompiMCPError(f"Wompi no devolvió id de link de pago: {response}")

    return {
        "id": str(link_id),
        "url": f"{settings.WOMPI_CHECKOUT_BASE_URL}/{link_id}",
        "raw": data,
    }


async def get_transaction(transaction_id: str) -> Any:
    """Consulta una transacción con la herramienta MCP get_transaction."""
    return await call_wompi_tool("get_transaction", {"transactionId": transaction_id})


async def validate_webhook_signature(
    properties: list[str], timestamp: str, checksum: str
) -> bool:
    """Valida la firma del evento con la herramienta MCP validate_webhook_signature."""
    response = await call_wompi_tool(
        "validate_webhook_signature",
        {
            "mode": "properties",
            "properties": properties,
            "timestamp": timestamp,
            "checksum": checksum,
        },
    )
    if isinstance(response, dict):
        return bool(response.get("valid"))
    return False
