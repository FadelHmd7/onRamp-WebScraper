"""Build the ``ModelClient`` from settings: the only place that knows providers."""

from collections.abc import Mapping, Sequence
from typing import Any

from redis import Redis
from sqlalchemy import Engine

from onramp_scraper.ai.chat import ChatModel, ChatResult, Message, OpenAICompatChat
from onramp_scraper.ai.client import ROLES, ModelClient, Role
from onramp_scraper.ai.embed import FastEmbedEmbedder
from onramp_scraper.ai.errors import ModelRequestError
from onramp_scraper.ai.ledger import DbLedger, Ledger, MemoryLedger
from onramp_scraper.ai.providers import BASE_URLS, KEYLESS, ModelSpec, parse_model_spec
from onramp_scraper.ai.rerank import FastEmbedReranker
from onramp_scraper.config import Settings
from onramp_scraper.crawler.ratelimit import RateLimiter


class MissingKeyChat:
    """Stands in for a provider whose API key is not set.

    The stack still starts (a missing judge key must not stop crawling); the
    first call fails with a clear, non-retryable error instead.
    """

    def __init__(self, spec: ModelSpec, variable: str) -> None:
        self.provider = spec.provider
        self.model = spec.model
        self._variable = variable

    def chat(
        self, messages: Sequence[Message], *, json_mode: bool, max_tokens: int | None
    ) -> ChatResult:
        raise ModelRequestError(f"{self._variable} is not set, so {self.provider} cannot be used")


def api_key(settings: Settings, provider: str) -> str | None:
    secret = getattr(settings, f"{provider}_api_key", None)
    return secret.get_secret_value() if secret is not None else None


def build_chat(
    settings: Settings, value: str, options: Mapping[str, Any] | None = None
) -> ChatModel:
    spec = parse_model_spec(value)
    key = api_key(settings, spec.provider)
    if spec.provider not in KEYLESS and not key:
        return MissingKeyChat(spec, f"{spec.provider.upper()}_API_KEY")
    base_url = BASE_URLS[spec.provider]
    if spec.provider == "ollama":
        base_url = settings.ollama_base_url.rstrip("/") + "/v1"
    return OpenAICompatChat(
        spec.provider,
        spec.model,
        base_url,
        key,
        timeout=settings.model_timeout,
        user_agent=settings.user_agent,
        options=options,
    )


def role_models(settings: Settings) -> dict[Role, str]:
    return {
        "answer": settings.answer_model,
        "extract": settings.extract_model,
        "judge": settings.judge_model,
        "route": settings.route_model,
        "summarize": settings.summarize_model,
    }


def role_options(settings: Settings) -> dict[Role, dict[str, Any]]:
    """Extra request fields per role: the role's temperature, then its *_OPTIONS."""
    extra: dict[Role, dict[str, Any]] = {
        "extract": settings.extract_options, "route": settings.route_options,
        "summarize": settings.summarize_options,
    }  # fmt: skip
    options: dict[Role, dict[str, Any]] = {}
    for role in ROLES:
        fields: dict[str, Any] = {}
        if role in settings.model_temperature:
            fields["temperature"] = settings.model_temperature[role]
        options[role] = {**fields, **extra.get(role, {})}
    return options


def build_client(
    settings: Settings, *, engine: Engine | None = None, redis: Redis | None = None
) -> ModelClient:
    """With ``engine``, calls are recorded in ``model_calls``; with ``redis``,
    every worker shares the providers' rate limits."""
    models = role_models(settings)
    options = role_options(settings)
    chats = {role: build_chat(settings, models[role], options[role]) for role in ROLES}
    ledger: Ledger = DbLedger(engine) if engine is not None else MemoryLedger()
    return ModelClient(
        chats,
        FastEmbedEmbedder(
            settings.embedding_model,
            settings.embedding_cache_dir,
            threads=settings.embedding_threads,
        ),
        ledger,
        limiter=RateLimiter(redis) if redis is not None else None,
        rpm=settings.model_rpm,
        prices=settings.model_prices,
        reranker=FastEmbedReranker(
            settings.reranker_model,
            settings.embedding_cache_dir,
            threads=settings.embedding_threads,
        ),
    )
