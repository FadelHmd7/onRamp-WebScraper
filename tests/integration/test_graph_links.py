"""G9: link-table edges between the subjects of two show pages."""

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.graph.links import build_link_edges, drop_link_edges
from onramp_scraper.graph.ontology import Extraction, Mention, NodeFact, Origin
from onramp_scraper.graph.retrieval import traverse
from onramp_scraper.graph.store import Page, write_facts

pytestmark = pytest.mark.integration

ALPHA = Mention("Anime", "Alpha", year=2000, format="tv")
BETA = Mention("Anime", "Beta", year=2001, format="tv")


def _show_page(session: Session, url: str, work: Mention, links: list[str]) -> int:
    """A stored page whose title evidence names one work, with links on its version."""
    page_id = session.execute(
        text(
            "INSERT INTO pages (site_key, url, current_version) VALUES ('ann', :u, 1) RETURNING id"
        ),
        {"u": url},
    ).scalar_one()
    version_id = session.execute(
        text(
            "INSERT INTO document_versions (page_id, version, content_hash, title, blocks, "
            "fields, crawled_at) VALUES (:p, 1, :h, :t, '[]', '{}', now()) RETURNING id"
        ),
        {"p": page_id, "h": url[-1] * 64, "t": work.name},
    ).scalar_one()
    for position, target in enumerate(links):
        session.execute(
            text(
                "INSERT INTO links (version_id, position, target_url, text) VALUES (:v, :n, :t, :x)"
            ),
            {"v": version_id, "n": position, "t": target, "x": f"link {position}"},
        )
    facts = Extraction(nodes=[NodeFact(work, Origin(work.name, field="title"))])
    write_facts(session, Page(version_id, page_id, url, "ann"), facts, source="selector",
                extractor="selector")  # fmt: skip
    return int(version_id)


def _link_edges(session: Session) -> list[tuple[str, str, int]]:
    return [
        (a, b, n)
        for a, b, n in session.execute(
            text(
                "SELECT s.name, t.name, "
                "(SELECT count(*) FROM kg_evidence v WHERE v.edge_id = e.id) "
                "FROM kg_edge e JOIN kg_node s ON s.id = e.source_id "
                "JOIN kg_node t ON t.id = e.target_id WHERE e.type = 'LINKS_TO' ORDER BY 1"
            )
        ).all()
    ]


def test_links_between_show_pages_become_edges_once(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        _show_page(
            session,
            "https://example.test/a",
            ALPHA,
            ["https://example.test/b", "https://example.test/b", "https://elsewhere.test/"],
        )
        _show_page(session, "https://example.test/b", BETA, ["https://example.test/a"])  # fmt: skip
        first = build_link_edges(session)
    assert (first.edges, first.evidence, first.pruned) == (2, 2, 0)
    with sessions.begin() as session:
        again = build_link_edges(session)
        assert (again.edges, again.evidence) == (0, 0)  # nothing new
        assert _link_edges(session) == [("Alpha", "Beta", 1), ("Beta", "Alpha", 1)]


def test_the_walk_takes_link_edges_only_when_asked(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        _show_page(session, "https://example.test/a", ALPHA, ["https://example.test/b"])
        _show_page(session, "https://example.test/b", BETA, [])
        build_link_edges(session)
    with sessions() as session:
        alpha = session.execute(text("SELECT id FROM kg_node WHERE name = 'Alpha'")).scalar_one()
        assert traverse(session, [alpha], depth=1) == []
        edges = traverse(session, [alpha], depth=1, types=["LINKS_TO"])
    assert [e.type for e in edges] == ["LINKS_TO"]


def test_edges_without_evidence_are_pruned_and_drop_removes_all(
    sessions: sessionmaker[Session],
) -> None:
    with sessions.begin() as session:
        _show_page(session, "https://example.test/a", ALPHA, ["https://example.test/b"])
        _show_page(session, "https://example.test/b", BETA, ["https://example.test/a"])
        build_link_edges(session)
        assert drop_link_edges(session) == 2
        assert _link_edges(session) == []
        build_link_edges(session)
        # b is gone and a new version of each page took its link evidence (store.py).
        session.execute(text("UPDATE pages SET status = 'removed' WHERE url LIKE '%/b'"))
        session.execute(text("DELETE FROM kg_evidence WHERE field = 'links'"))
        result = build_link_edges(session)
        assert (result.edges, result.evidence, result.pruned) == (0, 0, 2)
        assert _link_edges(session) == []
