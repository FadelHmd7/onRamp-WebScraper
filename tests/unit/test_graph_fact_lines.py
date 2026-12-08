"""How graph facts read in the model's prompt, and how many fit (graph/retrieval.py)."""

from onramp_scraper.graph.retrieval import GraphEdge, fact_line, fit_budget
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import Retrieved

NODES = {
    1: {"type": "Anime", "name": "Naruto", "key": "naruto|2002"},
    2: {"type": "Anime", "name": "Naruto", "key": "naruto|2005"},
    3: {"type": "Anime", "name": "Naruto Shippuden", "key": "naruto shippuden|2007"},
    4: {"type": "Studio", "name": "Pierrot", "key": "pierrot"},
}


def _line(type_: str, source: int, target: int, qualifier: str = "") -> str:
    return fact_line(GraphEdge(0, type_, source, target, qualifier, 1), NODES)


def test_facts_read_as_sentences() -> None:
    assert _line("RELATED_TO", 1, 3, "sequel") == "Naruto Shippuden is a sequel of Naruto"
    assert _line("RELATED_TO", 1, 3, "other") == "Naruto Shippuden is related to Naruto"
    assert _line("PRODUCED_BY", 1, 4) == "Naruto was produced by Pierrot"
    assert _line("LINKS_TO", 1, 4) == "the page about Naruto links to the page about Pierrot"


def test_two_works_of_one_name_carry_their_years() -> None:
    assert _line("LINKS_TO", 1, 2) == (
        "the page about Naruto (2002) links to the page about Naruto (2005)"
    )


def _source(chunk_id: int, text: str) -> Retrieved:
    return Retrieved(chunk_id, 1, 1, "https://example.test/", "ann", "T", ("T",), text, 1.0)


def test_sources_fit_the_budget_and_long_facts_are_cut_nearest_first() -> None:
    facts = _source(0, "T > Graph facts\n" + "\n".join(f"- fact number {i}" for i in range(100)))
    long_chunk, short_chunk = _source(5, "word " * 300), _source(6, "a short chunk")
    kept = fit_budget([facts, long_chunk, short_chunk], 150)
    assert [s.chunk_id for s in kept] == [0, 6]  # the long chunk is skipped, the short one fits
    lines = kept[0].text.split("\n")
    assert lines[0] == "T > Graph facts" and lines[1] == "- fact number 0"
    assert 1 < len(lines) < 101
    assert sum(count_tokens(s.text) for s in kept) <= 150
