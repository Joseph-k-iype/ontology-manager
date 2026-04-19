"""Runtime configuration.

Loads `config.yaml` at startup and overlays env-var overrides using the
double-underscore convention: `LLM__AGENTS__NL2CYPHER__MODEL=openai/gpt-5`.

Secrets (API keys) are read from env via pydantic-settings; they never live
in config.yaml. See `.env.example` for the full list.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# ---------- Typed config models (shape of config.yaml) ----------


class AgentConfig(BaseModel):
    model: str
    temperature: float = 0.1
    max_tokens: int = 2048
    use_prompt_cache: bool = False


class ProviderConfig(BaseModel):
    api_key_env: str | None = None
    base_url_env: str | None = None
    base_url: str | None = None
    api_version: str | None = None


class EmbeddingsConfig(BaseModel):
    model: str = "openai/text-embedding-3-large"
    dimensions: int = 3072
    batch_size: int = 512


class NL2CypherGuardrails(BaseModel):
    max_cypher_retries: int = 2
    query_timeout_seconds: int = 5
    default_limit: int = 1000
    read_only: bool = True
    deny_patterns: list[str] = Field(default_factory=list)


class GuardrailsConfig(BaseModel):
    nl2cypher: NL2CypherGuardrails = Field(default_factory=NL2CypherGuardrails)


class ReasonerConfig(BaseModel):
    profile: str = "owl_rl"
    debounce_seconds: float = 0.5
    nightly_cron: str = "0 2 * * *"


class OntologySeed(BaseModel):
    slug: str
    role: str
    file: str
    label: str | None = None


class OntologiesConfig(BaseModel):
    default_hub: str = "gist"
    seeds: list[OntologySeed] = Field(default_factory=list)


class AuthConfig(BaseModel):
    roles: dict[str, list[str]] = Field(default_factory=dict)


class LLMConfig(BaseModel):
    agents: dict[str, AgentConfig]
    providers: dict[str, ProviderConfig]


class AppConfig(BaseModel):
    llm: LLMConfig
    embeddings: EmbeddingsConfig = Field(default_factory=EmbeddingsConfig)
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)
    reasoner: ReasonerConfig = Field(default_factory=ReasonerConfig)
    ontologies: OntologiesConfig = Field(default_factory=OntologiesConfig)
    auth: AuthConfig = Field(default_factory=AuthConfig)


# ---------- Env-only settings (secrets, endpoint coords) ----------


class Settings(BaseSettings):
    """Process-level settings pulled from environment (secrets + service coords)."""

    # env_file is a tuple of candidates — pydantic-settings walks them in
    # order and merges. This lets us run `python -m app.main` from either
    # the repo root or backend/ without losing .env. Docker compose still
    # overrides FALKOR_HOST etc. via its own `environment:` block.
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Deployment environment: "dev" (default), "staging", "prod" | "production".
    # Controls fail-fast checks (e.g., reject default JWT secret outside dev).
    env: str = "dev"

    # Service coords — host-friendly defaults. docker-compose.yml overrides
    # FALKOR_HOST=falkordb via its own environment block for the container case.
    falkor_host: str = "127.0.0.1"
    falkor_port: int = 6379
    falkor_password: str = ""

    # Auth
    jwt_secret: str = "dev-only-change-me"
    jwt_expire_minutes: int = 1440

    # CORS
    backend_cors_origins: str = "http://localhost:5173"

    # Logging
    log_level: str = "INFO"

    # If the service sits behind a trusted reverse proxy (nginx, ALB, etc.),
    # enable this to use X-Forwarded-For as the client IP for rate limiting.
    # Leave false when exposed directly — clients can forge the header.
    trust_forwarded_for: bool = False

    # Config file path — empty/missing falls through to the auto-discovery
    # logic in get_config() which walks the repo for config.yaml.
    config_path: str = "config.yaml"

    @field_validator("backend_cors_origins")
    @classmethod
    def _coerce_cors(cls, v: str) -> str:
        return v


# ---------- Loader ----------


def _apply_env_overrides(cfg: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Walk a nested dict and override leaves with env vars in `A__B__C` form."""
    for key, val in list(cfg.items()):
        full = f"{prefix}{key.upper()}"
        if isinstance(val, dict):
            _apply_env_overrides(val, full + "__")
        else:
            env_val = os.environ.get(full)
            if env_val is not None:
                # Coerce simple types — YAML-ish: int/float/bool/string.
                if isinstance(val, bool):
                    cfg[key] = env_val.lower() in ("1", "true", "yes", "on")
                elif isinstance(val, int):
                    cfg[key] = int(env_val)
                elif isinstance(val, float):
                    cfg[key] = float(env_val)
                else:
                    cfg[key] = env_val
    return cfg


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    settings = get_settings()
    path = Path(settings.config_path)
    if not path.exists():
        # Fallback: repo-local during direct-run / pytest.
        here = Path(__file__).resolve()
        candidates = [
            here.parents[2] / "config.yaml",  # <repo>/config.yaml from backend/app/config.py
            Path.cwd() / "config.yaml",
            Path.cwd().parent / "config.yaml",
        ]
        path = next((p for p in candidates if p.exists()), path)
    with path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    _apply_env_overrides(raw)
    return AppConfig.model_validate(raw)
