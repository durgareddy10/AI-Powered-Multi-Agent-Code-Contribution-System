# core/config.py
# PURPOSE: Single source of truth for all settings / API keys.
# Uses pydantic-settings — reads .env file automatically and validates
# required fields at startup (fail fast, fail loud).

from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """All configuration for the AI Code Agent system."""

    # --- LLM API Keys ---
    nvidia_planner_api_key: str = Field(..., description="NVIDIA NIM API key (Planner + Reviewer)")
    nvidia_planner_model: str = Field(default="meta/llama-3.3-70b-instruct", description="NVIDIA model for planning/reviewing")
    nvidia_api_key: str = Field(..., description="NVIDIA NIM API key (Coder)")
    nvidia_base_url: str = Field(default="https://integrate.api.nvidia.com/v1", description="NVIDIA NIM base URL")
    nvidia_model: str = Field(default="moonshotai/kimi-k2.6", description="NVIDIA NIM model")
    groq_api_key: str = Field(..., description="Groq API key (Debugger)")

    # --- OpenRouter (Prompt Optimizer) ---
    # Optional — if empty, the PromptOptimizerAgent is skipped and the
    # raw user task is passed directly to the Planner unchanged.
    openrouter_api_key: str = Field(default="", description="OpenRouter API key (Prompt Optimizer)")
    openrouter_primary_model: str = Field(
        default="qwen/qwen-2.5-72b-instruct:free",
        description="Primary OpenRouter model for prompt optimization",
    )
    openrouter_fallback_model: str = Field(
        default="deepseek/deepseek-chat",
        description="Fallback OpenRouter model if primary fails",
    )

    # --- GitHub ---
    github_token: str = Field(..., description="GitHub Personal Access Token")
    github_username: str = Field(..., description="Your GitHub username")

    # --- Pipeline ---
    max_retries: int = Field(default=3, description="Max retry attempts")

    # --- Memory ---
    chroma_db_path: str = Field(default="./chroma_db", description="ChromaDB storage path")

    # --- Security ---
    enable_bandit: bool = Field(default=True, description="Run Bandit Python security scanner")
    enable_semgrep: bool = Field(default=False, description="Run Semgrep scanner")

    # --- Logging ---
    log_level: str = Field(default="INFO", description="Logging level")
    log_format: str = Field(default="pretty", description="'json' or 'pretty'")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


# --- Lazy Singleton ---
# We lazily create the Settings instance so that importing core.config
# doesn't immediately crash if .env is missing (e.g., during unit tests).
_settings: "Settings | None" = None


def get_settings() -> "Settings":
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


# Convenience alias — most files can `from core.config import settings`
# and use it directly. The Settings() call happens once on first access.
try:
    settings = Settings()
except Exception as e:
    import logging
    logging.getLogger("config").warning(
        f"Settings could not be loaded (missing .env or invalid values): {e}. "
        "Downstream code will fail if it accesses settings attributes."
    )
    settings = None  # type: ignore
