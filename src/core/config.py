"""Application settings and GxP fail-closed configuration."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    llm_provider: str = "openai"
    llm_api_key: str = ""
    llm_base_url: str | None = None
    llm_model: str = "gpt-4o"
    llm_rate_limit_max_retries: int = Field(default=6, ge=0)
    llm_rate_limit_base_delay_seconds: float = Field(default=15.0, ge=0.0)
    llm_request_interval_seconds: float = Field(default=0.0, ge=0.0)

    ingestion_provider: Literal["docling", "pdf_reader"] = "pdf_reader"

    ppt_api_url: str | None = None
    ppt_api_key: str | None = None
    pptx_render_executable: str | None = None

    max_requirements_per_slide: int = Field(default=5, ge=1)
    allow_unapproved_draft_review: bool = False

    # Seven-agent hybrid. "legacy" keeps it switched off. "production_hybrid" stays refused until separately authorized.
    hybrid_mode: Literal["legacy", "shadow", "staging", "production_hybrid"] = "legacy"
    hybrid_workspace: str = "output/hybrid"
    # Staging only: JSON file with the written approval for live model calls.
    hybrid_authorization_path: str | None = None

    avatar_profile_path: str = "config/ai_avatar_profile.json"
    presentation_catalog_path: str = "config/presentation_catalog.json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
