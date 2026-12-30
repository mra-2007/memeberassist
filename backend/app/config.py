"""Application configuration.

Every setting comes from the repository-root ``.env`` file (git-ignored) or the
process environment. Nothing secret is ever hard-coded here, and model IDs are
configuration rather than constants so a retired provider model can be swapped
by re-running ``manage.py check-models``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> backend/app -> backend -> repository root
REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
EVAL_DIR = REPO_ROOT / "eval"
DOCS_DIR = REPO_ROOT / "docs"


class Settings(BaseSettings):
    """Typed view of the ``.env`` file."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- environment ------------------------------------------------------
    app_env: str = "development"
    log_level: str = "INFO"

    # ---- LLM providers ----------------------------------------------------
    gemini_api_key: str = ""
    gemini_main_model: str = ""
    gemini_lite_model: str = ""
    groq_api_key: str = ""
    groq_main_model: str = ""
    groq_fast_model: str = ""
    openrouter_api_key: str = ""
    openrouter_model: str = ""
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = ""
    privacy_mode: bool = False
    main_llm_order: str = "gemini,groq,openrouter"
    aux_llm_order: str = "groq_fast,gemini_lite"

    # ---- health data APIs -------------------------------------------------
    cms_marketplace_api_key: str = ""
    openfda_api_key: str = ""
    contact_email: str = ""
    plan_state: str = "TX"
    plan_county_fips: str = "48113"
    plan_year: int = 2026
    #: GitHub repository whose CI results the admin Trust Center shows
    #: (public REST API, no token). Blank turns the CI card off.
    trust_ci_repo: str = "mra-2007/memeberassist"

    # ---- app security -----------------------------------------------------
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60
    rate_limit_per_minute: int = 20
    allowed_origins: str = "http://localhost:5173"
    database_url: str = "sqlite+pysqlite:///./memberassist.sqlite3"
    postgres_password: str = ""
    demo_password: str = ""

    # ---- safety text ------------------------------------------------------
    emergency_text: str = (
        "If this is an emergency, call 911 (US) or 112 (India), "
        "or go to the nearest emergency department now."
    )
    crisis_text: str = (
        "You don't have to go through this alone. In the US call or text 988; "
        "in India call Tele-MANAS at 14416."
    )

    # ---- telemetry --------------------------------------------------------
    hf_hub_disable_telemetry: str = "1"
    anonymized_telemetry: str = "False"

    # ---- limits -----------------------------------------------------------
    max_message_chars: int = 1000
    max_upload_bytes: int = 5 * 1024 * 1024
    #: Voice recordings: size cap for the upload and length cap after decoding.
    voice_max_bytes: int = 2 * 1024 * 1024 - 64 * 1024
    voice_max_seconds: int = 60
    llm_timeout_seconds: float = 30.0
    #: When the first provider has not answered after this long, also ask the next one
    #: and use whichever replies first. 0 waits for the first provider to fail.
    llm_hedge_seconds: float = Field(default=3.0, ge=0)
    #: How long a provider that timed out or refused a call is tried last.
    llm_cooldown_seconds: float = Field(default=60.0, ge=0)
    #: Start the document search for a new conversation while the planner is thinking.
    search_prefetch: bool = True
    #: Optional wall-clock budget across all stages and provider attempts in a chat turn.
    chat_turn_timeout_seconds: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    llm_temperature: float = 0.2

    # ---- local guard models ----------------------------------------------
    #: Load the prompt-injection and emotion classifiers at start-up. Turn off
    #: on a machine short of memory; the status page then reports them as off.
    local_guard_models: bool = True
    #: Load the embedding and reranking models in the background at start-up,
    #: so the first question does not pay their ~20 s load time.
    warm_models: bool = True
    #: Engine that runs the reranker: "torch" (default), "onnx", "onnx-int8",
    #: "openvino-cpu" or "openvino-gpu" (Intel integrated graphics). Same model
    #: weights in every engine; `manage.py rerank-bench` picks the fastest one
    #: that keeps the hit rate. Exports are cached under data/cache/models/.
    reranker_backend: str = "torch"
    #: CPU threads for the reranker; 0 = library default. `manage.py rerank-bench`
    #: measures which count is fastest on this machine.
    reranker_threads: int = 0
    #: Put the masked retrieved passages into the pipeline trace. Off for
    #: ordinary chat, where the Security view shows the sources rather than
    #: their full text; on for ``manage.py eval``, whose RAGAS faithfulness
    #: judge needs the exact context the answering model saw.
    trace_passages: bool = False
    #: Injection-classifier score at or above which a message is blocked when
    #: the planning model also flags it. Not yet calibrated on this corpus.
    injection_block_threshold: float = 0.98

    # ---- voice input (Phase 14) -------------------------------------------
    #: faster-whisper model size; ``small.en`` is more accurate and ~3x slower.
    whisper_model: str = "base.en"
    whisper_compute_type: str = "int8"
    #: Mean anger+disgust probability over the last two member messages at
    #: which the conversation is handed to a person. Not yet calibrated.
    frustration_threshold: float = 0.6
    #: Rolling frustration score at which the conversation counts as tense:
    #: answers soften their tone, and the handoff bar drops (Phase 16).
    frustration_tense_threshold: float = 0.35
    #: How far the handoff bar drops once the conversation is already tense.
    frustration_early_margin: float = 0.15

    @field_validator("plan_year", mode="before")
    @classmethod
    def _blank_year_is_default(cls, value: object) -> object:
        """Treat an empty ``PLAN_YEAR=`` in .env as "use the default"."""
        if isinstance(value, str) and not value.strip():
            return 2026
        return value

    # ---- derived ----------------------------------------------------------
    @property
    def origins(self) -> list[str]:
        """CORS allowlist as a list."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def main_chain(self) -> list[str]:
        """Provider fallback order for main reasoning calls."""
        return [p.strip() for p in self.main_llm_order.split(",") if p.strip()]

    @property
    def aux_chain(self) -> list[str]:
        """Provider fallback order for auxiliary (cheap/fast) calls."""
        return [p.strip() for p in self.aux_llm_order.split(",") if p.strip()]

    @property
    def is_sqlite(self) -> bool:
        """True when running on the temporary SQLite fallback."""
        return self.database_url.startswith("sqlite")

    @property
    def resolved_database_url(self) -> str:
        """``DATABASE_URL`` with a relative SQLite path anchored to the repo root.

        Scripts run from the repository root and tests from ``backend/``; without
        this they would silently create two different database files.
        """
        prefix = "sqlite+pysqlite:///"
        if not self.database_url.startswith(prefix):
            return self.database_url
        path = self.database_url[len(prefix) :]
        if path.startswith((":memory:", "/")) or Path(path).is_absolute():
            return self.database_url
        absolute = (REPO_ROOT / path.lstrip("./")).resolve()
        absolute.parent.mkdir(parents=True, exist_ok=True)
        return f"{prefix}{absolute.as_posix()}"

    def configured_providers(self) -> dict[str, bool]:
        """Which LLM providers have a key present (not whether the key works)."""
        return {
            "gemini": bool(self.gemini_api_key),
            "groq": bool(self.groq_api_key),
            "openrouter": bool(self.openrouter_api_key),
            "ollama": bool(self.ollama_model),
        }

    def missing_required_keys(self) -> list[str]:
        """Secrets the app cannot run a full chat flow without."""
        missing: list[str] = []
        if not self.jwt_secret:
            missing.append("JWT_SECRET")
        if not (self.gemini_api_key or self.groq_api_key or self.ollama_model):
            missing.append("GEMINI_API_KEY or GROQ_API_KEY (at least one LLM provider)")
        return missing


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings object (parsed once)."""
    return Settings()
