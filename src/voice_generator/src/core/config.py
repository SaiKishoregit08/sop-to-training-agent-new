"""Application settings and GxP fail-closed configuration."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MODEL_ROOT = Path(__file__).resolve().parents[2] / "models" / "tts"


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
    openai_model: str | None = None
    llm_rate_limit_max_retries: int = Field(default=6, ge=0)
    llm_rate_limit_base_delay_seconds: float = Field(default=15.0, ge=0.0)
    llm_request_interval_seconds: float = Field(default=0.0, ge=0.0)

    ingestion_provider: Literal["docling", "pdf_reader"] = "pdf_reader"

    ppt_api_url: str | None = None
    ppt_api_key: str | None = None
    pptx_render_executable: str | None = None

    max_requirements_per_slide: int = Field(default=5, ge=1)
    allow_unapproved_draft_review: bool = False

    tts_provider: Literal["kokoro_onnx", "piper_tts"] = "kokoro_onnx"
    tts_voice: str | None = None
    tts_speed: float = Field(default=1.0, ge=0.5, le=2.0)
    tts_pronunciation_locale: Literal["en-US", "en-GB"] | None = None
    tts_model_dir: str | None = None
    tts_inter_segment_pause_ms: int = Field(default=250, ge=0, le=5000)

    @property
    def narration_model(self) -> str:
        """Use OPENAI_MODEL for OpenAI narration when it is configured."""
        if self.llm_provider.lower() == "openai" and self.openai_model:
            return self.openai_model.strip() or self.llm_model
        return self.llm_model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
