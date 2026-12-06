"""R6: cited answers with a fake model: citations checked, refusals kept as refusals."""

import json
from collections.abc import Sequence

import pytest

from onramp_scraper.ai.chat import Message
from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.answer import answer_from_sources, check_citations, snippet
from onramp_scraper.rag.retrieval import Retrieved


def source(n: int, site: str = "ann", text: str | None = None) -> Retrieved:
    return Retrieved(
        chunk_id=100 + n,
        page_id=n,
        version=1,
        url=f"https://example/{site}/{n}",
        site_key=site,
        title=f"Page {n}",
        heading_path=(f"Page {n}",),
        text=text or f"Page {n}\nFact number {n} about One Piece.",
        fused_score=1.0 / (60 + n),
    )


SOURCES = [source(1), source(2, "anisearch"), source(3, "anichart")]


def client(*replies: str) -> tuple[ModelClient, FakeChat]:
    chat = FakeChat(list(replies))
    return ModelClient({"answer": chat}, FakeEmbedder(), MemoryLedger()), chat


def reply(answer: str, refused: bool = False) -> str:
    return json.dumps({"answer": answer, "refused": refused})


def prompt_of(chat: FakeChat) -> str:
    messages: Sequence[Message] = chat.calls[0][0]
    return messages[0]["content"]


def test_citations_are_renumbered_by_first_use() -> None:
    text, citations, dropped = check_citations("A [3]. B [1][3]. C [3, 1].", SOURCES)
    assert text == "A [1]. B [2][1]. C [1][2]."
    assert [(c.number, c.source.chunk_id) for c in citations] == [(1, 103), (2, 101)]
    assert dropped == []


def test_invented_citation_numbers_are_dropped() -> None:
    text, citations, dropped = check_citations("A [2]. B [7]. C [0][2]. D [9, 2].", SOURCES)
    assert text == "A [1]. B. C [1]. D [1]."
    assert [c.source.chunk_id for c in citations] == [102]
    assert dropped == [7, 0, 9]


def test_every_citation_has_a_url_and_a_snippet() -> None:
    models, _ = client(reply("Luffy is the captain [1]. The show began in 1999 [2]."))
    answer = answer_from_sources(models, "Who is the captain?", SOURCES)
    assert not answer.refused
    for citation in answer.citations:
        assert citation.source.url.startswith("https://")
        assert citation.snippet and "\n" not in citation.snippet
    assert answer.text == "Luffy is the captain [1]. The show began in 1999 [2]."


def test_the_prompt_numbers_every_source_with_its_site_and_url() -> None:
    models, chat = client(reply("x [1]"))
    answer_from_sources(models, "Who?", SOURCES)
    prompt = prompt_of(chat)
    for n, s in enumerate(SOURCES, start=1):
        assert f"[{n}] site: {s.site_key} | url: {s.url}\n{s.text}" in prompt
    assert prompt.rstrip().endswith("Question: Who?")
    assert chat.calls[0][1] is True  # JSON mode


def test_a_refusal_is_returned_as_a_refusal() -> None:
    models, _ = client(reply("The sources do not say who composed the music.", refused=True))
    answer = answer_from_sources(models, "Who composed the music?", SOURCES)
    assert answer.refused and answer.refusal_reason == "not_in_sources"
    assert answer.text == "The sources do not say who composed the music."
    assert answer.citations == []


def test_an_answer_without_valid_citations_is_not_shown_as_an_answer() -> None:
    models, _ = client(reply("Oda wrote it [8]."))
    answer = answer_from_sources(models, "Who wrote it?", SOURCES)
    assert answer.refused and answer.refusal_reason == "uncited"
    assert "Oda" not in answer.text
    assert answer.dropped_citations == [8]


def test_no_sources_means_no_model_call() -> None:
    models, chat = client()
    answer = answer_from_sources(models, "Anything?", [])
    assert answer.refused and answer.refusal_reason == "no_sources"
    assert chat.calls == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Title\nshort body", "short body"),
        ("Title\n" + "word " * 100, ("word " * 60).strip() + " …"),
    ],
)
def test_snippets_leave_out_the_heading_line_and_cut_between_words(
    text: str, expected: str
) -> None:
    assert snippet(source(1, text=text)) == expected
