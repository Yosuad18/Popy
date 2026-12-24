"""Application configuration settings using Pydantic Settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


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

    @property
    def wompi_is_sandbox(self) -> bool:
        return self.WOMPI_ENV.lower() != "production"

    @property
    def wompi_is_configured(self) -> bool:
        return bool(self.WOMPI_PUBLIC_KEY and self.WOMPI_PRIVATE_KEY)


settings = Settings()
