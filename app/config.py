"""Application configuration settings using Pydantic Settings."""

import logging
import secrets
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application configuration loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # App
    APP_NAME: str = "Popy — Asistente Virtual"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"

    # Server
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # OpenAI / LLM Settings
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_TEMPERATURE: float = 0.7

    # Wompi (MCP: @codespar/mcp-wompi)
    WOMPI_PUBLIC_KEY: Optional[str] = None
    WOMPI_PRIVATE_KEY: Optional[str] = None
    WOMPI_INTEGRITY_SECRET: Optional[str] = None
    WOMPI_EVENTS_SECRET: Optional[str] = None
    WOMPI_ENV: str = "sandbox"  # sandbox | production
    WOMPI_MCP_COMMAND: Optional[str] = None
    WOMPI_MCP_PACKAGE: str = "@codespar/mcp-wompi"
    WOMPI_CHECKOUT_BASE_URL: str = "https://checkout.wompi.co/l"
    WOMPI_FIXED_CHECKOUT_URL: Optional[str] = None

    # MySQL (usuarios, sesiones, auditoría y límites de acceso)
    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: Optional[str] = None
    MYSQL_PASSWORD: Optional[str] = None
    MYSQL_DATABASE: str = "popy_auth"
    MYSQL_CHARSET: str = "utf8mb4"

    # Autenticación y seguridad
    AUTH_SECRET: Optional[str] = None
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD_HASH: Optional[str] = None  # bcrypt, generado con `python -m app.cli hash-password`
    SESSION_COOKIE_NAME: str = "popy_session"
    SESSION_TTL_HOURS: int = 12
    COOKIE_SECURE: Optional[bool] = None  # None => automático según ENVIRONMENT
    TRUST_PROXY: bool = False             # True solo detrás de proxy/ngrok de confianza
    TRUSTED_ORIGINS: str = "http://127.0.0.1:8000,http://localhost:8000,http://localhost:5173"
    RATE_LIMIT_LOGIN_MAX: int = 5
    RATE_LIMIT_LOGIN_WINDOW: int = 60

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in ("production", "prod")

    @property
    def trusted_origins_list(self) -> list[str]:
        return [o.strip() for o in self.TRUSTED_ORIGINS.split(",") if o.strip()]

    @property
    def cookie_secure(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.is_production

    @property
    def auth_secret(self) -> str:
        """Secreto para HMAC de tokens de sesión (nunca se escribe en Git)."""
        if self.AUTH_SECRET and len(self.AUTH_SECRET) >= 32:
            return self.AUTH_SECRET
        if self.is_production:
            raise RuntimeError(
                "AUTH_SECRET debe tener al menos 32 caracteres en producción "
                "(genera uno con: python -m app.cli generate-secret)"
            )
        if not hasattr(self, "_dev_secret"):
            self._dev_secret = secrets.token_urlsafe(32)
            logger.warning(
                "AUTH_SECRET no configurado: se usa un secreto temporal de desarrollo. "
                "Genera uno con `python -m app.cli generate-secret` y añádelo a .env."
            )
        return self._dev_secret

    @property
    def mysql_is_configured(self) -> bool:
        return bool(self.MYSQL_USER and self.MYSQL_PASSWORD is not None)

    @property
    def wompi_is_sandbox(self) -> bool:
        return self.WOMPI_ENV.lower() != "production"

    @property
    def wompi_is_configured(self) -> bool:
        return bool(self.WOMPI_PUBLIC_KEY and self.WOMPI_PRIVATE_KEY)


settings = Settings()
