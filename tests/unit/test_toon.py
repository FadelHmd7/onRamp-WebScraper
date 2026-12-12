"""TOON tables for GraphRAG's facts (rag/toon.py, graph/retrieval.py)."""

from onramp_scraper.graph.retrieval import GraphEdge, fact_triple, fit_budget
from onramp_scraper.rag import toon
from onramp_scraper.rag.answer import format_sources
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import Retrieved

NODES = {
    1: {"type": "Anime", "name": "Naruto", "key": "naruto|2002"},
    2: {"type": "Anime", "name": "Naruto", "key": "naruto|2005"},
    3: {"type": "Anime", "name": "Naruto Shippuden", "key": "naruto shippuden|2007"},
    4: {"type": "Person", "name": "Hayato Date", "key": "hayato date"},
}


def _triple(type_: str, source: int, target: int, qualifier: str = "") -> tuple[str, str, str]:
    return fact_triple(GraphEdge(0, type_, source, target, qualifier, 1), NODES)


def _source(chunk_id: int, text: str) -> Retrieved:
    return Retrieved(chunk_id, 1, 1, "https://example.test/", "ann", "T", ("T",), text, 1.0)


def test_facts_read_left_to_right() -> None:
    assert _triple("RELATED_TO", 1, 3, "sequel") == ("Naruto Shippuden", "sequel of", "Naruto")
    assert _triple("RELATED_TO", 1, 3, "other") == ("Naruto Shippuden", "is related to", "Naruto")
    assert _triple("WORKED_ON", 4, 1, "Director") == ("Hayato Date", "Director of", "Naruto")
    assert _triple("LINKS_TO", 1, 2) == (
        "the page about Naruto (2002)", "links to", "the page about Naruto (2005)"
    )  # fmt: skip


def test_a_table_names_its_fields_once_and_reads_back() -> None:
    rows = [
        {"subject": "Hayato Date", "relation": "Director of", "object": "Naruto", "evidence": ""},
        {"subject": "Naruto: Shippuden", "relation": "sequel of", "object": "Naruto",
         "evidence": "TV, 2007, sequel"},
    ]  # fmt: skip
    text = toon.table("facts", rows)
    assert text.splitlines()[0] == "facts[2]{subject,relation,object,evidence}:"
    assert text.count("subject") == 1  # the field names are not repeated per row
    assert toon.rows_of(text, "facts") == rows


def test_evidence_keeps_only_what_the_row_does_not_say() -> None:
    row = ("Osamu Kasai", "Series Director of", "Dragon Ball GT")
    assert toon.rest_of("Series Director: Osamu Kasai", row) == ""
    sequel = ("Dragon Ball GT", "sequel of", "Dragon Ball Z")
    assert toon.rest_of("Sequel to Dragon Ball Z", sequel) == ""
    assert toon.rest_of("Dragon Ball GT (TV) (1996-02-07 to 1997-11-19, sequel)", sequel) == (
        "(TV) (1996-02-07 to 1997-11-19, sequel)"
    )


def test_a_facts_table_over_the_budget_keeps_whole_nearest_rows_and_a_true_count() -> None:
    rows = [
        {"subject": f"Person {i}", "relation": "Director of", "object": "Naruto", "evidence": ""}
        for i in range(100)
    ]
    facts = _source(0, "T > Graph facts\n" + toon.table("facts", rows))
    kept = fit_budget([facts], 150)[0]
    heading, body = kept.text.split("\n", 1)
    assert heading == "T > Graph facts"
    left = toon.rows_of(body, "facts")
    assert 0 < len(left) < 100 and left == rows[: len(left)]
    assert body.startswith(f"facts[{len(left)}]")
    assert count_tokens(kept.text) <= 150


def test_the_answer_prompt_explains_the_table_only_when_there_is_one() -> None:
    chunk = _source(7, "T > Staff\nDirector: Hayato Date")
    facts = _source(0, "T > Graph facts\n" + toon.table("facts", [
        {"subject": "Hayato Date", "relation": "Director of", "object": "Naruto", "evidence": ""}
    ]))  # fmt: skip
    assert toon.FORMAT_NOTE not in format_sources([chunk])
    with_table = format_sources([facts, chunk])
    assert with_table.startswith(toon.FORMAT_NOTE)
    assert "[1] site: ann" in with_table and "[2] site: ann" in with_table


def test_a_facts_snippet_reads_as_facts_not_as_a_table() -> None:
    from onramp_scraper.rag.answer import snippet

    facts = _source(0, "T > Graph facts\n" + toon.table("facts", [
        {"subject": "Dragon Ball GT", "relation": "sequel of", "object": "Dragon Ball Z",
         "evidence": ""},
        {"subject": "Daisuke Nishio", "relation": "Series Director of",
         "object": "Dragon Ball Z", "evidence": ""},
    ]))  # fmt: skip
    assert snippet(facts) == (
        "Dragon Ball GT sequel of Dragon Ball Z; Daisuke Nishio Series Director of Dragon Ball Z"
    )
