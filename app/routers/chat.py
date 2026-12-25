"""FastAPI router for handling chat endpoints."""

from typing import Dict
import json
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from langchain_core.messages import HumanMessage

from app.agent.graph import graph, get_graph_mermaid
from app.agent.tools import ensure_thread_owner
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.permissions import audit_denial, require_admin, require_user

router = APIRouter(prefix="/chat", tags=["Chat"])


def _run_config(payload: ChatRequest, user: dict) -> dict:
    """Construye el config de LangGraph con identidad y permisos del usuario."""
    thread_id = payload.thread_id or str(uuid.uuid4())
    return {
        "configurable": {
            "thread_id": thread_id,
            "role": user["role"],
            "user_id": user["id"],
        }
    }


def _check_thread(request: Request, user: dict, thread_id: str) -> None:
    """Validación explícita: un usuario no puede usar el hilo de otro."""
    if not ensure_thread_owner(thread_id, user["id"]):
        audit_denial(request, user, 403, "El hilo pertenece a otro usuario")
        raise HTTPException(status_code=403, detail="El hilo pertenece a otro usuario")


@router.post("/", response_model=ChatResponse)
async def chat_endpoint(
    payload: ChatRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    """Endpoint principal de conversación con el agente de LangGraph."""
    config = _run_config(payload, user)
    _check_thread(request, user, config["configurable"]["thread_id"])
    thread_id = config["configurable"]["thread_id"]

    try:
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content=payload.message)]},
            config=config
        )

        last_message = result["messages"][-1]

        return ChatResponse(
            response=last_message.content,
            thread_id=thread_id,
            model="gpt-4o-mini",
            metadata={"total_messages": len(result["messages"])}
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error executing chat graph: {str(e)}")


@router.post("/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    request: Request,
    user: dict = Depends(require_user),
):
    """Return a chat response using the frontend's server-sent event protocol."""
    config = _run_config(payload, user)
    _check_thread(request, user, config["configurable"]["thread_id"])
    thread_id = config["configurable"]["thread_id"]

    async def events():
        try:
            result = await graph.ainvoke(
                {"messages": [HumanMessage(content=payload.message)]},
                config=config
            )
            response = result["messages"][-1].content
            yield f"event: thread\ndata: {json.dumps({'thread_id': thread_id})}\n\n"
            yield f"event: token\ndata: {json.dumps({'token': response})}\n\n"
            yield f"event: done\ndata: {json.dumps({'thread_id': thread_id})}\n\n"
        except Exception as e:
            yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@router.get("/graph", response_model=Dict[str, str])
async def get_graph(_admin: dict = Depends(require_admin)):
    """Devuelve el diagrama Mermaid del grafo (solo administrador)."""
    return {"mermaid": get_graph_mermaid()}
