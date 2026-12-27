"""Runtime configuration backed by environment variables."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from ``PYCALC_*`` environment variables."""

    model_config = SettingsConfigDict(
        env_prefix="PYCALC_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_name: str = "pycalc"
    env: Literal["development", "staging", "production"] = "production"
    host: str = "0.0.0.0"  # noqa: S104
    port: int = Field(default=8000, ge=1, le=65535)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = True

    max_expression_length: int = Field(default=256, ge=1, le=10000)
    max_ast_depth: int = Field(default=25, ge=2, le=200)
    max_ast_nodes: int = Field(default=100, ge=2, le=1000)
    max_exponent: int = Field(default=1000, ge=1, le=10000)
    max_factorial_input: int = Field(default=1000, ge=0, le=5000)
    max_batch_size: int = Field(default=50, ge=1, le=500)
    default_decimal_precision: int = Field(default=28, ge=1, le=100)
    max_decimal_precision: int = Field(default=100, ge=1, le=200)

    cors_origins: list[str] = Field(default_factory=list)
    enable_docs: bool = True
    enable_metrics: bool = True
    rate_limit_requests: int = Field(default=120, ge=1)
    rate_limit_window_seconds: int = Field(default=60, ge=1)
    trusted_proxy_headers: bool = False


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
