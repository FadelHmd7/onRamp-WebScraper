"""A record of every model call: the source of the "total cost" in the report.

One row per call in ``model_calls``, failed calls included (a failed request
still uses free-tier quota). The total cost of indexing is then a query:
``SELECT sum(cost_usd), sum(tokens_in), sum(tokens_out) FROM model_calls``.
"""

from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import Engine, insert

from onramp_scraper.storage.models import ModelCall


@dataclass(frozen=True)
class CallRecord:
    provider: str
    model: str
    purpose: str  # what the call was for: "embed:chunks", "extract", "answer", ...
    items: int  # texts embedded, or 1 for a chat call
    tokens_in: int
    tokens_out: int
    cost_usd: float
    elapsed_ms: int
    ok: bool
    error: str | None = None


class Ledger(Protocol):
    def record(self, call: CallRecord) -> None: ...


class MemoryLedger:
    """For tests and for scripts run without a database."""

    def __init__(self) -> None:
        self.calls: list[CallRecord] = []

    def record(self, call: CallRecord) -> None:
        self.calls.append(call)


class DbLedger:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def record(self, call: CallRecord) -> None:
        # Its own short transaction: the call happened even if the caller's
        # transaction later rolls back, and its quota is spent either way.
        with self._engine.begin() as connection:
            connection.execute(
                insert(ModelCall).values(
                    provider=call.provider,
                    model=call.model,
                    purpose=call.purpose,
                    items=call.items,
                    tokens_in=call.tokens_in,
                    tokens_out=call.tokens_out,
                    cost_usd=call.cost_usd,
                    elapsed_ms=call.elapsed_ms,
                    ok=call.ok,
                    error=call.error[:1000] if call.error else None,
                )
            )
