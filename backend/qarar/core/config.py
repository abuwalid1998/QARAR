"""Runtime configuration, read from environment variables prefixed ``QARAR_``."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(f"QARAR_{name}", default)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./var/qarar.db"))
    edition: str = field(default_factory=lambda: _env("EDITION", "regulator"))  # regulator | bank
    auth_mode: str = field(default_factory=lambda: _env("AUTH_MODE", "dev"))  # dev | oidc
    snapshot_dir: Path = field(default_factory=lambda: Path(_env("SNAPSHOT_DIR", "./var/snapshots")))
    pseudonym_key: str = field(default_factory=lambda: _env("PSEUDONYM_KEY", "dev-only-change-me"))
    interactive_time_limit_s: float = field(default_factory=lambda: float(_env("INTERACTIVE_TIME_LIMIT_S", "60")))
    batch_time_limit_s: float = field(default_factory=lambda: float(_env("BATCH_TIME_LIMIT_S", "900")))
    interactive_mip_gap: float = 0.01
    batch_mip_gap: float = 0.001
    max_parallel_runs: int = field(default_factory=lambda: int(_env("MAX_PARALLEL_RUNS", "4")))
    # Optional OpenAI-compatible endpoint of a *locally hosted* LLM (e.g. vLLM). Empty = deterministic
    # template engine, which never leaves the process (GOV-05).
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", "qwen2.5-72b-instruct"))
    # OIDC (Keycloak federated to the client IdP). Used when auth_mode = "oidc"; in "dev" mode JWTs are also
    # accepted when an issuer is configured, alongside the demo dev:<user> tokens.
    oidc_issuer: str = field(default_factory=lambda: _env("OIDC_ISSUER", ""))
    oidc_audience: str = field(default_factory=lambda: _env("OIDC_AUDIENCE", "qarar-api"))
    oidc_client_id: str = field(default_factory=lambda: _env("OIDC_CLIENT_ID", "qarar-web"))
    oidc_jwks_url: str = field(default_factory=lambda: _env("OIDC_JWKS_URL", ""))  # default: issuer + Keycloak certs path
    oidc_jwks_file: str = field(default_factory=lambda: _env("OIDC_JWKS_FILE", ""))  # air-gapped: static JWKS
    oidc_institutions_claim: str = field(default_factory=lambda: _env("OIDC_INSTITUTIONS_CLAIM", "qarar_institutions"))
    oidc_mfa_amr: tuple[str, ...] = field(default_factory=lambda: tuple(_env("OIDC_MFA_AMR", "mfa,otp,hwk,swk,totp,webauthn").split(",")))
    oidc_mfa_acr: tuple[str, ...] = field(default_factory=lambda: tuple(x for x in _env("OIDC_MFA_ACR", "2,3,aal2,aal3").split(",") if x))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(_env("CORS_ORIGINS", "http://localhost:5173,http://localhost:8080").split(","))
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
