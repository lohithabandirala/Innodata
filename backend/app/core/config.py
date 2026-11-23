"""Application configuration.

All secrets come from environment variables and never leave the backend.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_DIR.parent

GENERATOR_VERSION = "1.0.0"
QUESTION_TEMPLATE_VERSION = "1.0.0"
ANNOTATION_VERSION = "1.0.0"
SCORING_POLICY_VERSION = "1.0.0"


def _load_dotenv(path: Path) -> None:
    """Tiny .env loader (no external dependency). Existing env vars win."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(REPO_ROOT / ".env")
_load_dotenv(BACKEND_DIR / ".env")


@dataclass
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL", f"sqlite:///{(BACKEND_DIR / 'generated_data' / 'boardsight.db').as_posix()}"
        )
    )
    data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("BOARDSIGHT_DATA_DIR", str(BACKEND_DIR / "generated_data")))
    )
    config_dir: Path = field(default_factory=lambda: Path(os.getenv("BOARDSIGHT_CONFIG_DIR", str(REPO_ROOT / "config"))))
    inspector_token: str | None = field(default_factory=lambda: os.getenv("INSPECTOR_TOKEN") or None)
    cors_origins: list[str] = field(
        default_factory=lambda: os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    )
    request_timeout_s: float = field(default_factory=lambda: float(os.getenv("PROVIDER_TIMEOUT_S", "90")))
    max_retries: int = field(default_factory=lambda: int(os.getenv("PROVIDER_MAX_RETRIES", "3")))
    frontend_dist: Path = field(default_factory=lambda: REPO_ROOT / "frontend" / "dist")

    # Provider keys (backend only)
    openai_api_key: str | None = field(default_factory=lambda: os.getenv("OPENAI_API_KEY") or None)
    gemini_api_key: str | None = field(default_factory=lambda: os.getenv("GEMINI_API_KEY") or None)
    anthropic_api_key: str | None = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY") or None)
    openrouter_api_key: str | None = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY") or None)
    openai_compatible_api_key: str | None = field(default_factory=lambda: os.getenv("OPENAI_COMPATIBLE_API_KEY") or None)
    openai_compatible_base_url: str | None = field(default_factory=lambda: os.getenv("OPENAI_COMPATIBLE_BASE_URL") or None)

    def key_for(self, env_name: str | None) -> str | None:
        if not env_name:
            return None
        return os.getenv(env_name) or None


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)


def load_yaml_config(name: str) -> dict:
    path = settings.config_dir / name
    if not path.exists():
        return {}
    with path.open() as fh:
        return yaml.safe_load(fh) or {}
