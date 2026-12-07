"""How graph facts read in the model's prompt (graph/retrieval.py: fact_line)."""

from onramp_scraper.graph.retrieval import GraphEdge, fact_line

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
