"""The model-call ledger on a real PostgreSQL: the total cost is one query."""

from decimal import Decimal

import pytest
from sqlalchemy import Engine, func, select, text

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelRateLimited
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import DbLedger
from onramp_scraper.storage.models import ModelCall

pytestmark = pytest.mark.integration


def test_calls_land_in_model_calls_and_add_up(pg_engine: Engine) -> None:
    with pg_engine.begin() as connection:
        connection.execute(text("TRUNCATE model_calls RESTART IDENTITY"))
    chat = FakeChat(
        ['{"ok": true}', ModelRateLimited("quota spent", retry_after=60.0)],
        provider="gemini",
        model="flash",
    )
    client = ModelClient(
        {"answer": chat, "extract": chat, "judge": chat},
        FakeEmbedder(),
        DbLedger(pg_engine),
        prices={"gemini:flash": (1.0, 4.0)},
    )

    client.embed(["one piece", "naruto"], purpose="embed:chunks")
    result = client.complete("answer", [{"role": "user", "content": "x" * 400}], purpose="answer")
    with pytest.raises(ModelRateLimited):
        client.complete("answer", [{"role": "user", "content": "again"}], purpose="answer")

    with pg_engine.connect() as connection:
        rows = connection.execute(
            select(ModelCall.provider, ModelCall.purpose, ModelCall.items, ModelCall.ok).order_by(
                ModelCall.id
            )
        ).all()
        total = connection.execute(select(func.sum(ModelCall.cost_usd))).scalar_one()
        error = connection.execute(
            select(ModelCall.error).where(ModelCall.ok.is_(False))
        ).scalar_one()

    assert [tuple(r) for r in rows] == [
        ("local", "embed:chunks", 2, True),
        ("gemini", "answer", 1, True),
        ("gemini", "answer", 1, False),
    ]
    expected = (result.tokens_in * 1.0 + result.tokens_out * 4.0) / 1_000_000
    assert total == Decimal(str(round(expected, 6)))
    assert error is not None and "quota spent" in error
