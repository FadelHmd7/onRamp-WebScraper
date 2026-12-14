"""ModelClient: roles, JSON validation, the ledger and the shared rate limit."""

import json

import fakeredis
import httpx
import pytest
from pydantic import BaseModel

from onramp_scraper.ai.chat import Message, OpenAICompatChat
from onramp_scraper.ai.client import ModelClient, parse_json
from onramp_scraper.ai.errors import InvalidModelOutput, ModelRateLimited, ModelRequestError
from onramp_scraper.ai.factory import MissingKeyChat, build_chat, build_client
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.ai.providers import parse_model_spec
from onramp_scraper.config import Settings
from onramp_scraper.crawler.ratelimit import RateLimiter

PROMPT: list[Message] = [{"role": "user", "content": "One Piece is made by Toei Animation."}]


class Fact(BaseModel):
    title: str
    studio: str


def make_client(
    chat: FakeChat, ledger: MemoryLedger | None = None, **kwargs: object
) -> ModelClient:
    return ModelClient(
        {"answer": chat, "extract": chat, "judge": chat},
        FakeEmbedder(),
        ledger if ledger is not None else MemoryLedger(),
        **kwargs,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------- JSON


def test_complete_json_validates_against_the_schema() -> None:
    chat = FakeChat(['{"title": "One Piece", "studio": "Toei Animation"}'])
    fact = make_client(chat).complete_json("extract", PROMPT, Fact, purpose="test")
    assert fact == Fact(title="One Piece", studio="Toei Animation")
    messages, json_mode = chat.calls[0]
    assert json_mode is True
    # The schema is sent along: JSON mode alone lets a model answer with a list.
    assert messages[-1]["role"] == "system"
    assert '"studio"' in messages[-1]["content"] and "not a list" in messages[-1]["content"]
    assert messages[:-1] == PROMPT


def test_a_list_instead_of_an_object_is_rejected() -> None:
    chat = FakeChat(['[{"title": "One Piece", "studio": "Toei Animation"}]'])
    with pytest.raises(InvalidModelOutput):
        make_client(chat).complete_json("extract", PROMPT, Fact, purpose="test")


def test_code_fences_around_json_are_accepted() -> None:
    text = '```json\n{"title": "One Piece", "studio": "Toei"}\n```'
    assert parse_json(text, Fact).studio == "Toei"


def test_text_that_is_not_json_is_rejected_with_the_raw_answer() -> None:
    with pytest.raises(InvalidModelOutput) as caught:
        parse_json("The studio is Toei.", Fact)
    assert "not JSON" in str(caught.value)
    assert caught.value.raw == "The studio is Toei."
    assert not caught.value.retryable


def test_json_of_the_wrong_shape_names_the_bad_field() -> None:
    with pytest.raises(InvalidModelOutput) as caught:
        parse_json('{"title": "One Piece"}', Fact)
    assert "studio" in str(caught.value)


# ---------------------------------------------------------------- ledger


def test_every_call_is_recorded_with_tokens_and_cost() -> None:
    ledger = MemoryLedger()
    chat = FakeChat(["x" * 400], provider="gemini", model="flash")
    client = make_client(chat, ledger, prices={"gemini:flash": (1.0, 2.0)})
    client.complete("answer", PROMPT, purpose="answer")
    [call] = ledger.calls
    assert (call.provider, call.model, call.purpose, call.ok) == ("gemini", "flash", "answer", True)
    assert call.tokens_out == 100
    assert call.cost_usd == pytest.approx((call.tokens_in * 1.0 + 100 * 2.0) / 1_000_000)


def test_free_models_cost_nothing() -> None:
    ledger = MemoryLedger()
    make_client(FakeChat(["ok"]), ledger).complete("answer", PROMPT, purpose="answer")
    assert ledger.calls[0].cost_usd == 0.0


def test_failed_calls_are_recorded_too() -> None:
    ledger = MemoryLedger()
    client = make_client(FakeChat([ModelRequestError("bad key")]), ledger)
    with pytest.raises(ModelRequestError):
        client.complete("answer", PROMPT, purpose="answer")
    assert ledger.calls[0].ok is False
    assert "bad key" in (ledger.calls[0].error or "")


def test_embeddings_are_local_free_and_recorded() -> None:
    ledger = MemoryLedger()
    vectors = make_client(FakeChat(), ledger).embed(["one", "two words"], purpose="embed:test")
    assert len(vectors) == 2 and len(vectors[0]) == 64
    [call] = ledger.calls
    assert (call.provider, call.items, call.cost_usd) == ("local", 2, 0.0)


def test_embedding_nothing_makes_no_call() -> None:
    ledger = MemoryLedger()
    assert make_client(FakeChat(), ledger).embed([], purpose="embed:test") == []
    assert ledger.calls == []


# ---------------------------------------------------------------- rate limit


def test_calls_take_a_slot_from_the_shared_limiter() -> None:
    redis = fakeredis.FakeRedis()
    waits: list[float] = []
    limiter = RateLimiter(redis, sleep=waits.append)
    client = make_client(
        FakeChat(["a", "b"], provider="gemini"), limiter=limiter, rpm={"gemini": 60.0}
    )
    client.complete("answer", PROMPT, purpose="t")
    client.complete("answer", PROMPT, purpose="t")
    # 60 per minute = one per second: the second call waits about a second.
    assert len(waits) == 1 and 0.9 < waits[0] <= 1.0


def test_a_429_pauses_the_provider_for_every_worker() -> None:
    redis = fakeredis.FakeRedis()
    waits: list[float] = []
    limiter = RateLimiter(redis, sleep=waits.append)
    chat = FakeChat([ModelRateLimited("quota", retry_after=30.0), "ok"], provider="groq")
    client = make_client(chat, limiter=limiter, rpm={"groq": 600.0})
    with pytest.raises(ModelRateLimited):
        client.complete("answer", PROMPT, purpose="t")
    client.complete("answer", PROMPT, purpose="t")
    assert waits and waits[-1] > 29.0


# ---------------------------------------------------------------- configuration


def test_model_specs_name_a_known_provider() -> None:
    spec = parse_model_spec("ollama:qwen3:8b")
    assert (spec.provider, spec.model) == ("ollama", "qwen3:8b")
    assert str(parse_model_spec("groq:openai/gpt-oss-120b")) == "groq:openai/gpt-oss-120b"
    for bad in ("gpt-4", "nope:model", "gemini:"):
        with pytest.raises(ValueError):
            parse_model_spec(bad)


def test_settings_refuse_an_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANSWER_MODEL", "acme:big-model")
    with pytest.raises(ValueError, match="unknown model provider"):
        Settings(_env_file=None)


def test_switching_provider_is_only_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    monkeypatch.setenv("GROQ_API_KEY", "q-key")
    monkeypatch.setenv("EXTRACT_MODEL", "groq:qwen/qwen3.8-27b")
    client = build_client(Settings(_env_file=None))
    assert client.model_for("extract") == "groq:qwen/qwen3.8-27b"
    assert client.model_for("answer") == "groq:openai/gpt-oss-120b"


def test_a_missing_key_fails_on_use_not_at_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    chat = build_chat(Settings(_env_file=None), "groq:openai/gpt-oss-120b")
    assert isinstance(chat, MissingKeyChat)
    with pytest.raises(ModelRequestError, match="GROQ_API_KEY"):
        chat.chat(PROMPT, json_mode=False, max_tokens=None)


def test_ollama_needs_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/")
    chat = build_chat(Settings(_env_file=None), "ollama:qwen3:8b")
    assert not isinstance(chat, MissingKeyChat)
    assert chat.model == "qwen3:8b"


def test_fake_embedder_puts_related_texts_closer() -> None:
    a, b, c = FakeEmbedder(dim=256).embed(
        ["one piece toei animation", "toei animation one piece anime", "detective conan"]
    )

    def dot(x: list[float], y: list[float]) -> float:
        return sum(p * q for p, q in zip(x, y, strict=True))

    assert dot(a, b) > dot(a, c)


def test_local_embedder_batches_by_length_and_keeps_the_input_order() -> None:
    from typing import ClassVar

    from onramp_scraper.ai.embed import FastEmbedEmbedder

    class Model:
        seen: ClassVar[list[str]] = []

        def embed(self, texts: list[str], batch_size: int) -> list[list[float]]:
            Model.seen = list(texts)
            return [[float(len(t))] for t in texts]

    embedder = FastEmbedEmbedder("BAAI/bge-small-en-v1.5", threads=1)
    embedder._model = Model()
    assert embedder.embed(["ccc", "a", "bb"]) == [[3.0], [1.0], [2.0]]
    assert Model.seen == ["a", "bb", "ccc"]  # shortest first, for less padding


def test_the_factory_gives_the_embedder_its_thread_count() -> None:
    client = build_client(Settings(_env_file=None, embedding_threads=2))
    assert client._embedder._threads == 2  # type: ignore[attr-defined]


def test_every_role_gets_its_temperature_and_its_options_win() -> None:
    from onramp_scraper.ai.factory import role_options

    options = role_options(Settings(_env_file=None))
    assert options["answer"] == {"temperature": 0.0}
    assert options["judge"] == {"temperature": 0.0}
    assert options["extract"] == {"temperature": 0.0, "reasoning_effort": "low"}
    assert options["route"] == {"temperature": 0.0, "reasoning_effort": "low"}
    assert options["summarize"] == {"temperature": 0.2, "reasoning_effort": "low"}
    custom = role_options(
        Settings(
            _env_file=None, model_temperature={"answer": 0.3}, route_options={"temperature": 1}
        )
    )
    assert custom["answer"] == {"temperature": 0.3}
    assert custom["judge"] == {}  # not listed: the provider's default
    assert custom["route"] == {"temperature": 1}  # ROUTE_OPTIONS overrides


def test_temperatures_must_name_roles_and_stay_in_range(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL_TEMPERATURE", '{"answr": 0}')
    with pytest.raises(ValueError, match="unknown roles"):
        Settings(_env_file=None)
    monkeypatch.setenv("MODEL_TEMPERATURE", '{"answer": 5}')
    with pytest.raises(ValueError, match="between 0 and 2"):
        Settings(_env_file=None)


def test_the_temperature_is_sent_with_each_request() -> None:
    sent: list[dict[str, object]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        body = {"choices": [{"message": {"content": "{}"}}], "usage": {}}
        return httpx.Response(200, json=body)

    chat = OpenAICompatChat(
        "groq", "m", "https://example.test/v1", "k",
        transport=httpx.MockTransport(reply), options={"temperature": 0.0},
    )  # fmt: skip
    chat.chat(PROMPT, json_mode=True, max_tokens=10)
    assert sent[0]["temperature"] == 0.0
