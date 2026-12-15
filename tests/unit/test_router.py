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


def test_a_chain_of_relations_goes_to_the_graph_even_when_the_model_says_rag() -> None:
    chat = FakeChat([json.dumps({"mode": "rag", "reason": "single fact about director"})] * 4)
    models = _models(chat)
    chain = choose_route(
        models, "Who was the series director of the series Dragon Ball GT is a sequel to?"
    )
    assert (chain.mode, chain.by) == ("graph", "rule") and "route model said RAG" in chain.reason
    # A chain asked together with a rating still goes to the graph (H08), and so
    # does a person's list of works (L01).
    both = choose_route(
        models, "Dragon Ball Z is a sequel to which series, and what is its rating?"
    )
    assert both.mode == "graph"
    films = choose_route(models, "List the Detective Conan movies directed by Kenji Kodama.")
    assert films.mode == "graph"
    assert (plain := choose_route(models, "Who directed Dragon Ball Super: Broly?")).mode == "rag"
    assert plain.by == "model"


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


def test_a_follow_up_is_rewritten_from_the_conversation() -> None:
    reply = {"mode": "rag", "reason": "One fact.", "question": "Who directed Dragon Ball Z?"}
    chat = FakeChat([json.dumps(reply)])
    history = [{"question": "When did Dragon Ball Z first air?",
                "answer": "Dragon Ball Z first aired on April 26, 1989 [1]."}]  # fmt: skip
    route = choose_route(_models(chat), "Who directed it?", history=history)  # type: ignore[arg-type]
    assert (route.mode, route.question) == ("rag", "Who directed Dragon Ball Z?")
    prompt = chat.calls[0][0][0]["content"]
    assert "User: When did Dragon Ball Z first air?" in prompt
    assert "[1]" not in prompt  # citations mean nothing to the rewrite
    assert prompt.rstrip().endswith("Latest question: Who directed it?")


def test_the_first_question_is_kept_when_the_model_gives_no_rewrite() -> None:
    chat = FakeChat([json.dumps({"mode": "graph", "reason": "A chain."})])
    route = choose_route(_models(chat), "Who directed the sequel of Naruto?")
    assert route.question == "Who directed the sequel of Naruto?"
    assert "(none: this is the first question)" in chat.calls[0][0][0]["content"]


def test_a_forced_mode_is_kept_but_its_follow_up_is_still_rewritten() -> None:
    reply = {"mode": "rag", "reason": "x", "question": "Which studio made One Piece?"}
    chat = FakeChat([json.dumps(reply)])
    history = [{"question": "Tell me about One Piece.", "answer": "A long-running series."}]
    route = choose_route(_models(chat), "Which studio made it?", mode="graph", history=history)  # type: ignore[arg-type]
    assert (route.mode, route.by, route.question) == (
        "graph", "request", "Which studio made One Piece?"
    )  # fmt: skip


def test_a_question_that_stands_alone_is_never_rewritten_from_an_earlier_answer() -> None:
    question = "Who was the series director of the series Dragon Ball GT is a sequel to?"
    reply = {"mode": "rag", "reason": "One fact.",
             "question": "Who was the series director of Dragon Ball Z?"}  # fmt: skip
    history = [{"question": question, "answer": "Dragon Ball GT is a sequel to Dragon Ball Z."}]
    chat = FakeChat([json.dumps(reply)])
    route = choose_route(_models(chat), question, history=history)  # type: ignore[arg-type]
    assert route.question == question
    # ... and it is routed without the conversation, like a first question.
    assert "(none: this is the first question)" in chat.calls[0][0][0]["content"]


@pytest.mark.parametrize(
    ("question", "refers"),
    [
        ("Who directed it?", True),
        ("Which One Piece film did he also direct?", True),
        ("And on aniSearch?", True),
        ("Which studio animated the first one?", True),
        ("The studio?", True),
        ("Who was the series director of the series Dragon Ball GT is a sequel to?", False),
        ("Who composed the music for Dragon Ball Z: Lord Slug?", False),
        ("When did the Naruto TV series first air?", False),
    ],
)
def test_only_a_question_that_points_back_may_be_rewritten(question: str, refers: bool) -> None:
    from onramp_scraper.rag.router import refers_back

    assert refers_back(question) is refers


def test_without_the_model_a_follow_up_is_searched_as_asked() -> None:
    history = [{"question": "Tell me about Naruto.", "answer": "A ninja series."}]
    route = choose_route(_models(None), "Who directed it?", history=history)  # type: ignore[arg-type]
    assert (route.by, route.question) == ("rule", "Who directed it?")


def test_only_the_last_turns_are_sent_and_long_answers_are_cut() -> None:
    from onramp_scraper.rag.router import MAX_TURNS, conversation

    history = [{"question": f"q{i}", "answer": "word " * 400} for i in range(6)]
    text = conversation(history)  # type: ignore[arg-type]
    assert text.count("User:") == MAX_TURNS and "q0" not in text and "q5" in text
    assert all(len(line) < 520 for line in text.splitlines())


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
        ("What does the Naruto franchise consist of?", "global"),
        ("Summarize the Dragon Ball franchise.", "global"),
        ("Who are the key people behind Detective Conan overall?", "global"),
        (
            "Besides the four franchises, what other groups of anime does the collection cover?",
            "global",
        ),
    ],
)
def test_the_fallback_rule(question: str, mode: str) -> None:
    assert route_by_rule(question).mode == mode
