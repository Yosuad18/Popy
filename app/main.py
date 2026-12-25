"""FastAPI application entrypoint for LangGraph Chatbot."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from app.config import settings
from app.middleware.auth_middleware import SecurityMiddleware
from app.routers import health_router, chat_router, payments_router, auth_router, cart_router
from app.data import ingest_all
from app.services import auth_db

logger = logging.getLogger(__name__)

# Directorios de la aplicación
BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
FRONTEND_INDEX = STATIC_DIR / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Auto-aprovisiona MySQL y el administrador único al arrancar."""
    ingest_all()
    if settings.mysql_is_configured:
        try:
            auth_db.init_db()
            auth_db.bootstrap_admin()
        except Exception as exc:
            logger.error("No se pudo inicializar la base MySQL: %s", exc)
    else:
        logger.warning(
            "MYSQL_USER / MYSQL_PASSWORD no configurados: "
            "la autenticación no estará disponible hasta configurarlos en .env"
        )
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Production-ready Chatbot API built with FastAPI, LangChain, and LangGraph. "
        "Supports multi-turn memory checkpointer, tool-calling agent, streaming SSE, "
        "MySQL-backed authentication and bcrypt password hashing."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


@app.exception_handler(auth_db.AuthDBError)
async def auth_db_error_handler(_request: Request, exc: auth_db.AuthDBError):
    return JSONResponse(
        status_code=503,
        content={"detail": f"Base de datos de autenticación no disponible: {exc}"},
    )

# Seguridad primero; CORS se añade después para envolver también respuestas 401/403
app.add_middleware(SecurityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.trusted_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Registrar routers
app.include_router(health_router)
app.include_router(auth_router)
app.include_router(chat_router)
app.include_router(cart_router)
app.include_router(payments_router)

# Servir archivos estáticos del frontend
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", response_class=JSONResponse, tags=["Root"])
async def root():
    """Root endpoint providing quick links and service status."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running",
        "docs_url": "/docs",
        "health_url": "/health",
        "login_url": "/api/auth/login",
        "chat_url": "/chat",
        "chat_stream_url": "/chat/stream",
        "demo_ui_url": "/demo",
    }


@app.get("/demo", response_class=HTMLResponse, tags=["UI"])
async def demo_ui():
    """Serve the React frontend (built output from frontend/)."""
    if FRONTEND_INDEX.exists():
        return HTMLResponse(content=FRONTEND_INDEX.read_text(encoding="utf-8"))
    return HTMLResponse(
        content=(
            "<h3>Frontend no compilado.</h3>"
            "<p>Ejecuta <code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code> "
            "antes de acceder a la interfaz.</p>"
        ),
        status_code=200,
    )


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
    )
