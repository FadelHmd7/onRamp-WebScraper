"""``ModelClient``: the one interface for every model call in the project.

Callers name a *role*, not a model: ``answer`` (cited answers), ``extract``
(graph extraction), ``judge`` (grading the evaluation) or ``route`` (choosing
RAG or GraphRAG for a question). Which provider and
model plays each role is configuration. Every call:

1. waits for a slot from the shared rate limiter, so N workers together stay
   under a free tier's requests-per-minute (the Phase 1 limiter, keyed per
   provider instead of per website);
2. on a 429, pauses that provider for every worker for ``retry_after``;
3. is recorded in the ledger with its tokens and cost, failed or not.
"""

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ValidationError

from onramp_scraper.ai.chat import ChatModel, ChatResult, Message
from onramp_scraper.ai.embed import QUERY_INSTRUCTIONS, Embedder
from onramp_scraper.ai.errors import (
    InvalidModelOutput,
    ModelError,
    ModelRateLimited,
    ModelRequestError,
)
from onramp_scraper.ai.ledger import CallRecord, Ledger
from onramp_scraper.ai.rerank import Reranker

Role = Literal["answer", "extract", "judge", "route", "summarize"]
ROLES: tuple[Role, ...] = ("answer", "extract", "judge", "route", "summarize")


class Limiter(Protocol):
    """The part of crawler.ratelimit.RateLimiter we use."""

    def wait(self, host: str, requests_per_second: float, burst: int = 1) -> float: ...

    def pause(self, host: str, seconds: float) -> None: ...


class ModelClient:
    def __init__(
        self,
        chats: Mapping[Role, ChatModel],
        embedder: Embedder,
        ledger: Ledger,
        *,
        limiter: Limiter | None = None,
        rpm: Mapping[str, float] | None = None,
        prices: Mapping[str, tuple[float, float]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        reranker: Reranker | None = None,
    ) -> None:
        self._chats = dict(chats)
        self._embedder = embedder
        self._ledger = ledger
        self._limiter = limiter
        self._rpm = dict(rpm or {})
        self._prices = dict(prices or {})
        self._clock = clock
        self._reranker = reranker

    # ------------------------------------------------------------ chat

    def has_role(self, role: Role) -> bool:
        return role in self._chats

    def model_for(self, role: Role) -> str:
        chat = self._chats[role]
        return f"{chat.provider}:{chat.model}"

    def complete(
        self,
        role: Role,
        messages: Sequence[Message],
        *,
        purpose: str,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> ChatResult:
        chat = self._chats[role]
        self._wait_for_slot(chat.provider)
        started = self._clock()
        try:
            result = chat.chat(messages, json_mode=json_mode, max_tokens=max_tokens)
        except ModelError as exc:
            self._record_chat(chat, purpose, started, None, error=exc)
            if isinstance(exc, ModelRateLimited) and exc.retry_after and self._limiter:
                self._limiter.pause(f"model:{chat.provider}", exc.retry_after)
            raise
        self._record_chat(chat, purpose, started, result, error=None)
        return result

    def complete_json[T: BaseModel](
        self,
        role: Role,
        messages: Sequence[Message],
        schema: type[T],
        *,
        purpose: str,
        max_tokens: int | None = None,
    ) -> T:
        """Ask for JSON and validate it against ``schema``.

        The schema itself is sent along, as a last system message: JSON mode
        alone only promises *some* JSON (a small model wrapped our object in a
        list). Plain text works with every provider, unlike each one's own
        structured-output option.

        Raises ``InvalidModelOutput`` (with the raw text) when the answer is
        not JSON or does not match: the caller rejects and logs it.
        """
        result = self.complete(
            role,
            [*messages, schema_instruction(schema)],
            purpose=purpose,
            json_mode=True,
            max_tokens=max_tokens,
        )
        return parse_json(result.text, schema)

    # ------------------------------------------------------------ embeddings

    @property
    def embedding_model(self) -> str:
        return self._embedder.model

    @property
    def embedding_dim(self) -> int:
        return self._embedder.dim

    def embed_query(self, query: str, *, purpose: str = "embed:query") -> list[float]:
        """A search query's vector, with the model's query instruction in front."""
        prefix = QUERY_INSTRUCTIONS.get(self._embedder.model, "")
        return self.embed([prefix + query], purpose=purpose)[0]

    def embed(self, texts: Sequence[str], *, purpose: str) -> list[list[float]]:
        if not texts:
            return []
        embedder = self._embedder
        return self._local(embedder.model, purpose, texts, lambda: embedder.embed(texts))

    # ------------------------------------------------------------ re-ranking

    @property
    def can_rerank(self) -> bool:
        return self._reranker is not None

    def rerank(self, query: str, texts: Sequence[str], *, purpose: str = "rerank") -> list[float]:
        """A relevance score per text (higher is better), from the cross-encoder."""
        reranker = self._reranker
        if reranker is None:
            raise ModelRequestError("no re-ranking model is configured")
        if not texts:
            return []
        return self._local(reranker.model, purpose, texts, lambda: reranker.score(query, texts))

    def _local[T](self, model: str, purpose: str, texts: Sequence[str], call: Callable[[], T]) -> T:
        """Run a local model call and record it (no tokens are reported, nothing is paid)."""
        started = self._clock()
        error: str | None = None
        try:
            return call()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._ledger.record(
                CallRecord(
                    provider="local",
                    model=model,
                    purpose=purpose,
                    items=len(texts),
                    # Local models report no usage; ~4 characters per token is
                    # the usual estimate for English text.
                    tokens_in=sum(len(t) for t in texts) // 4,
                    tokens_out=0,
                    cost_usd=0.0,
                    elapsed_ms=self._elapsed_ms(started),
                    ok=error is None,
                    error=error,
                )
            )

    # ------------------------------------------------------------ helpers

    def _wait_for_slot(self, provider: str) -> None:
        rpm = self._rpm.get(provider)
        if self._limiter is not None and rpm:
            self._limiter.wait(f"model:{provider}", rpm / 60.0)

    def _record_chat(
        self,
        chat: ChatModel,
        purpose: str,
        started: float,
        result: ChatResult | None,
        *,
        error: ModelError | None,
    ) -> None:
        tokens_in = result.tokens_in if result else 0
        tokens_out = result.tokens_out if result else 0
        self._ledger.record(
            CallRecord(
                provider=chat.provider,
                model=chat.model,
                purpose=purpose,
                items=1,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=self._cost(chat, tokens_in, tokens_out),
                elapsed_ms=self._elapsed_ms(started),
                ok=error is None,
                error=f"{type(error).__name__}: {error}" if error else None,
            )
        )

    def _cost(self, chat: ChatModel, tokens_in: int, tokens_out: int) -> float:
        price_in, price_out = self._prices.get(f"{chat.provider}:{chat.model}", (0.0, 0.0))
        return (tokens_in * price_in + tokens_out * price_out) / 1_000_000

    def _elapsed_ms(self, started: float) -> int:
        return round((self._clock() - started) * 1000)


def schema_instruction(schema: type[BaseModel]) -> Message:
    return {
        "role": "system",
        "content": "Answer with exactly one JSON object (not a list) that matches this "
        "JSON Schema, and nothing else:\n"
        + json.dumps(schema.model_json_schema(), separators=(",", ":")),
    }


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_json[T: BaseModel](text: str, schema: type[T]) -> T:
    """Validate a model's JSON answer; tolerate a Markdown code fence around it."""
    stripped = text.strip()
    if match := _FENCE.match(stripped):
        stripped = match.group(1)
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise InvalidModelOutput(f"not JSON: {exc}", raw=text) from exc
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        reasons = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()
        )
        raise InvalidModelOutput(f"does not match {schema.__name__}: {reasons}", raw=text) from exc
