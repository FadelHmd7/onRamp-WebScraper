"""Community detection and its helpers (graph/communities.py), without a database."""

from types import SimpleNamespace

from onramp_scraper.graph.communities import _fit, detect, report_source, report_text


def _clique(nodes: range, type_: str = "RELATED_TO") -> list[tuple[int, int, str]]:
    return [(a, b, type_) for a in nodes for b in nodes if a < b]


def _background() -> list[tuple[int, int, str]]:
    """Other groups, as in the real graph: at resolution 2 a group holding most
    of a graph's edges is split, so a lone clique would fall apart."""
    return [e for start in range(100, 400, 10) for e in _clique(range(start, start + 5))]


def test_two_groups_joined_by_one_credit_stay_two_communities() -> None:
    edges = [*_clique(range(1, 7)), *_clique(range(10, 15)), (6, 10, "WORKED_ON"), *_background()]
    found = detect(edges)
    assert found[0] == set(range(1, 7))  # largest first
    assert set(range(10, 15)) in found


def test_genre_and_link_edges_do_not_join_communities() -> None:
    edges = [*_clique(range(1, 7)), (1, 99, "HAS_GENRE"), (2, 98, "LINKS_TO"), *_background()]
    found = detect(edges)
    assert found[0] == set(range(1, 7))
    assert not any({98, 99} & c for c in found)
    assert detect([(1, 2, "AIRED_IN")]) == []


def test_detection_is_the_same_every_run() -> None:
    edges = [*_clique(range(1, 9), "WORKED_ON"), *_clique(range(5, 15), "PART_OF")]
    assert detect(edges) == detect(list(reversed(edges)))


def test_facts_are_cut_between_names() -> None:
    facts = "Staff: " + "; ".join(f"Person Number {i}" for i in range(400))
    cut = _fit(facts, 100)
    assert len(cut) < len(facts) and cut.endswith(".")
    assert cut[:-1].rsplit("; ", 1)[-1].startswith("Person Number")


def test_a_report_becomes_a_cited_source() -> None:
    row = SimpleNamespace(
        title="Dragon Ball franchise", summary="Toei's long-running series.",
        findings=["Dragon Ball Z is a sequel of Dragon Ball"], size=680, page_id=5,
        current_version=2, url="https://example/ann/db", site_key="ann", similarity=0.71,
    )  # fmt: skip
    source = report_source(row)
    assert source.text.startswith("Dragon Ball franchise > Community report\n")
    assert "- Dragon Ball Z is a sequel of Dragon Ball" in source.text
    assert (source.url, source.chunk_id, source.vector_score) == ("https://example/ann/db", 0, 0.71)
    assert report_text("T", "S", ["a", "b"]) == "T\nS\n- a\n- b"
