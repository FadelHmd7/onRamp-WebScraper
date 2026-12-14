"""Settings for every component, read from environment variables.

Each container reads the same variables. Defaults suit `docker compose up`
from a clean checkout; `.env.example` lists every variable.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Local-development defaults, so `docker compose up` works from a clean clone.
# Settings refuses all three unless APP_ENV is "development" (see below).
DEV_JWT_SECRET = "dev-only-jwt-secret-not-for-production-use"  # noqa: S105
DEV_ADMIN_PASSWORD = "admin-dev-password"  # noqa: S105
DEV_VIEWER_PASSWORD = "viewer-dev-password"  # noqa: S105


class Settings(BaseSettings):
    # env_ignore_empty: compose passes unset variables as "", which means "use the default".
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    app_env: str = "development"  # anything else refuses the default secrets below
    log_level: str = "info"

    # Sent with every request. Must name a real contact before crawling real sites.
    user_agent: str = "onRamp-WebScraper/0.1 (+https://github.com/FadelHmd7/onRamp-WebScraper)"

    database_url: str = "postgresql://scraper:scraper@postgres:5432/scraper"
    redis_url: str = "redis://redis:6379/0"
    broker_url: str = "amqp://scraper:scraper@rabbitmq:5672//"
    # RabbitMQ's management API, for queue depth (same credentials as BROKER_URL).
    rabbitmq_api_url: str = "http://rabbitmq:15672"

    # Per-site crawl rules (seeds, limits, fetch mode, selectors).
    sites_file: Path = Path("config/sites.yaml")

    # Crawl limits. The per-domain rate is shared by every worker.
    default_max_depth: int = Field(default=2, ge=0)
    default_max_pages: int = Field(default=50, ge=1)
    requests_per_second: float = Field(default=1.0, gt=0)
    max_fetch_attempts: int = Field(default=5, ge=1)
    # Retry backoff: attempt n waits up to base * 2**(n-1) seconds, at most max.
    retry_base_delay: float = Field(default=2.0, ge=0)
    retry_max_delay: float = Field(default=300.0, gt=0)
    # A job running longer than this is stopped and counts as a failed attempt.
    task_soft_time_limit: int = Field(default=120, ge=10)
    # A worker refreshes its heartbeat key every interval; a dead one's key
    # expires after the TTL, so "active workers" drops within the TTL.
    heartbeat_ttl: float = Field(default=15.0, gt=0)
    heartbeat_interval: float = Field(default=5.0, gt=0)
    # Lost jobs (worker/reconcile.py): every interval, one worker resends the
    # jobs of URLs queued for longer than STALLED_JOB_AFTER while the crawl
    # queue is empty. Longer than a job can run, so a running job is never resent.
    stalled_job_after: float = Field(default=300.0, gt=0)
    reconcile_interval: float = Field(default=60.0, ge=5)

    # API authentication. The defaults work for local development only: with any
    # APP_ENV other than "development", the API refuses to start on them.
    jwt_secret: SecretStr = SecretStr(DEV_JWT_SECRET)
    jwt_ttl_minutes: int = Field(default=60, ge=1, le=24 * 60)
    # Seeded by the migrate service on every start (storage/users.py).
    admin_username: str = "admin"
    admin_password: SecretStr = SecretStr(DEV_ADMIN_PASSWORD)
    viewer_username: str = "viewer"
    viewer_password: SecretStr = SecretStr(DEV_VIEWER_PASSWORD)

    # Autoscaler (bonus, `docker compose --profile autoscale up`): see autoscaler/policy.py.
    compose_project: str = "onramp-scraper"  # used only if it cannot read its own labels
    autoscale_min: int = Field(default=1, ge=1)
    autoscale_max: int = Field(default=8, ge=1)
    autoscale_jobs_per_worker: int = Field(default=25, ge=1)
    autoscale_cooldown: float = Field(default=30.0, ge=0)
    autoscale_interval: float = Field(default=5.0, gt=0)

    # Phase 2 models (ai/). Each role is "provider:model"; the providers are in
    # ai/providers.py. Every provider is free to use: see docs/DECISIONS.md.
    answer_model: str = "groq:openai/gpt-oss-120b"
    extract_model: str = "groq:openai/gpt-oss-120b"
    # Extra request fields for extraction: gpt-oss reasons before answering, and
    # at the default effort it skims long lists; "low" keeps whole lists (G4).
    extract_options: dict[str, Any] = Field(default_factory=lambda: {"reasoning_effort": "low"})
    judge_model: str = "groq:qwen/qwen3.8-27b"
    # Chooses RAG or GraphRAG per question (A2): a small, fast model, not the
    # answer model, so routing does not spend the answer model's tokens a minute.
    route_model: str = "groq:openai/gpt-oss-20b"
    route_options: dict[str, Any] = Field(default_factory=lambda: {"reasoning_effort": "low"})
    # Writes one report per graph community when they are rebuilt (C4): small
    # and fast, so a rebuild does not use the answer model's daily tokens. Low
    # reasoning effort: its reasoning counts against the reply's max_tokens, and
    # a long one cut the JSON short (Groq answered 400 for a quarter of them).
    summarize_model: str = "groq:openai/gpt-oss-20b"
    summarize_options: dict[str, Any] = Field(default_factory=lambda: {"reasoning_effort": "low"})
    # Sampling temperature per role (C1). Low everywhere: extraction, routing,
    # judging and answers from sources all want the most likely reading, the
    # same each time; reports get a little room to word their summaries. A role
    # missing here keeps the provider's default; a role's *_OPTIONS can override.
    model_temperature: dict[str, float] = Field(
        default_factory=lambda: {
            "answer": 0.0, "extract": 0.0, "judge": 0.0, "route": 0.0, "summarize": 0.2,
        }
    )  # fmt: skip
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    ollama_base_url: str = "http://host.docker.internal:11434"
    model_timeout: float = Field(default=90.0, gt=0)
    # Requests per minute per provider, shared by every worker (free-tier quotas).
    model_rpm: dict[str, float] = Field(
        default_factory=lambda: {"gemini": 10.0, "groq": 25.0, "openrouter": 15.0, "ollama": 600.0}
    )
    # Optional list prices in USD per million tokens, "provider:model" -> [in, out].
    # Empty: the free tiers cost nothing. Used to report what a paid model would cost.
    model_prices: dict[str, tuple[float, float]] = Field(default_factory=dict)
    # Local embeddings (fastembed, ONNX on CPU). The worker image has the model built in.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    # Cosine similarity below which a chunk does not count as close to a question
    # (C3), and a question with nothing this close is refused before the answer
    # model is called. Tuned for bge-small on the evaluation questions: every
    # anime question's best chunk scored 0.61 or more, every off-topic question's
    # 0.60 or less (report section 6). Set it again if the embedding model changes.
    min_similarity: float | None = Field(default=0.60, ge=0.0, le=1.0)
    embedding_cache_dir: Path | None = None
    # CPU threads per worker for the embedding model. One: four workers on four
    # cores each use one, instead of each starting a thread per core and the
    # ONNX threads spinning against each other (measured: about 4x slower).
    embedding_threads: int = Field(default=1, ge=1)
    # Cross-encoder for the optional re-ranking step of /ask (R8), local and free;
    # built into the worker image like the embedding model.
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-12-v2"
    # Time limit for one indexing job, longer than a crawl job's: a large
    # AniChart season page is ~100 chunks at about one per second on this CPU.
    index_time_limit: int = Field(default=900, ge=60)
    # Retrieval (rag/). Every new version is chunked with each setting in
    # CHUNK_SETTINGS (rag/chunker.py: small, large); searches and answers use
    # RETRIEVAL_SETTING unless a request names another.
    chunk_settings: list[str] = Field(default_factory=lambda: ["small", "large"])
    retrieval_setting: str = "small"
    # Knowledge graph (graph/): the chunking setting LLM extraction reads, and
    # the sites whose pages it reads (selector facts are built for every site).
    graph_enabled: bool = True
    graph_chunk_setting: str = "large"
    graph_llm_sites: list[str] = Field(default_factory=lambda: ["ann", "anisearch"])
    # How long the API waits for a worker to embed a query or write an answer.
    query_timeout: float = Field(default=180.0, gt=0)

    @model_validator(mode="after")
    def stalled_after_outlasts_a_job(self) -> "Settings":
        hard_limit = self.task_soft_time_limit + 30  # worker/app.py: task_time_limit
        if self.stalled_job_after <= hard_limit:
            raise ValueError(
                f"STALLED_JOB_AFTER must be longer than a job can run ({hard_limit} s)"
            )
        return self

    @model_validator(mode="after")
    def chunk_settings_exist(self) -> "Settings":
        from onramp_scraper.rag.chunker import SETTINGS

        unknown = set(self.chunk_settings) - set(SETTINGS)
        if unknown or not self.chunk_settings:
            raise ValueError(f"CHUNK_SETTINGS must name settings from {sorted(SETTINGS)}")
        if self.retrieval_setting not in self.chunk_settings:
            raise ValueError("RETRIEVAL_SETTING must be one of CHUNK_SETTINGS")
        return self

    @field_validator(
        "answer_model", "extract_model", "judge_model", "route_model", "summarize_model"
    )
    @classmethod
    def model_spec_names_a_provider(cls, value: str) -> str:
        from onramp_scraper.ai.providers import parse_model_spec

        parse_model_spec(value)  # raises ValueError with the reason
        return value

    @field_validator("model_temperature")
    @classmethod
    def temperatures_name_roles(cls, value: dict[str, float]) -> dict[str, float]:
        from onramp_scraper.ai.client import ROLES

        unknown = set(value) - set(ROLES)
        if unknown:
            raise ValueError(f"MODEL_TEMPERATURE names unknown roles: {sorted(unknown)}")
        if any(not 0.0 <= t <= 2.0 for t in value.values()):
            raise ValueError("MODEL_TEMPERATURE values must be between 0 and 2")
        return value

    @model_validator(mode="after")
    def no_dev_secrets_outside_development(self) -> "Settings":
        if self.app_env == "development":
            return self
        defaults = {
            "JWT_SECRET": self.jwt_secret.get_secret_value() == DEV_JWT_SECRET,
            "ADMIN_PASSWORD": self.admin_password.get_secret_value() == DEV_ADMIN_PASSWORD,
            "VIEWER_PASSWORD": self.viewer_password.get_secret_value() == DEV_VIEWER_PASSWORD,
        }
        if unsafe := [name for name, is_default in defaults.items() if is_default]:
            raise ValueError(f"APP_ENV={self.app_env!r} needs real values for {unsafe}")
        if len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
