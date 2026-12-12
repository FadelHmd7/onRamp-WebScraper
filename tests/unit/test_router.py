"""Choosing RAG or GraphRAG for a question (rag/router.py)."""

import json

import pytest

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelRequestError
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.router import choose_route, route_by_rule


def _models(chat: FakeChat | None) -> ModelClient:
    chats = {"answer": FakeChat()}
    if chat is not None:
        chats["route"] = chat
    return ModelClient(chats, FakeEmbedder(), MemoryLedger())  # type: ignore[arg-type]


def test_the_route_model_chooses_and_gives_its_reason() -> None:
    reply = {"mode": "graph", "reason": "Two steps: the series GT continues, then its director."}
    chat = FakeChat([json.dumps(reply)], provider="groq", model="small")
    route = choose_route(_models(chat), "Who directed the series Dragon Ball GT is a sequel to?")
    assert (route.mode, route.by, route.model) == ("graph", "model", "groq:small")
    assert route.reason.startswith("Two steps")
    prompt = chat.calls[0][0][0]["content"]
    assert "Who directed the series Dragon Ball GT is a sequel to?" in prompt
    assert chat.calls[0][1] is True  # JSON mode


def test_a_failed_route_model_falls_back_to_the_rule() -> None:
    chat = FakeChat([ModelRequestError("down")])
    route = choose_route(_models(chat), "Who directed the prequel of Dragon Ball Z?")
    assert (route.mode, route.by) == ("graph", "rule")


def test_a_forced_mode_or_a_site_filter_skips_the_model() -> None:
    chat = FakeChat([])  # any call would fail: no reply left
    models = _models(chat)
    assert choose_route(models, "Who directed Naruto?", mode="graph").by == "request"
    site = choose_route(models, "Who directed the sequel of Naruto?", site="ann")
    assert (site.mode, site.by) == ("rag", "rule")
    assert chat.calls == []


def test_without_a_route_model_the_rule_decides() -> None:
    assert choose_route(_models(None), "Compare One Piece's rating on ANN and aniSearch.").by == (
        "rule"
    )


@pytest.mark.parametrize(
    ("question", "mode"),
    [
        ("Who was the series director of the series Dragon Ball GT is a sequel to?", "graph"),
        ("The director of Dragon Ball Super: Broly also directed which One Piece movie?", "graph"),
        ("List the Dragon Ball Z movies directed by Shigeyasu Yamauchi.", "graph"),
        ("Which studio made the anime that Boruto follows?", "graph"),
        ("Compare One Piece's rating on ANN and aniSearch.", "rag"),
        ("How many episodes does Naruto have on each site?", "rag"),
        ("Who directed Dragon Ball Super: Broly?", "rag"),
        ("When did the Naruto TV series first air?", "rag"),
    ],
)
def test_the_fallback_rule(question: str, mode: str) -> None:
    assert route_by_rule(question).mode == mode
