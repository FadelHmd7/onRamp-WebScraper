"""G3/G5/G6: graph writes on a real PostgreSQL.

Facts are written straight from hand-made versions, so no crawl or model is
needed: building twice, the identity rules across sites, and a new version
that drops a relation.
"""

import json
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.graph.build import build_selector_facts
from onramp_scraper.graph.ontology import Extraction, Fact, Mention, Origin
from onramp_scraper.graph.store import Page, write_facts

pytestmark = pytest.mark.integration


def _version(
    sessions: sessionmaker[Session],
    site: str,
    url: str,
    title: str,
    *,
    fields: dict[str, Any] | None = None,
    blocks: list[dict[str, Any]] | None = None,
    version: int = 1,
) -> Page:
    """A page (created on first use) with a new current version."""
    with sessions.begin() as session:
        page_id = session.execute(
            text(
                "INSERT INTO pages (site_key, url) VALUES (:s, :u) ON CONFLICT (url) "
                "DO UPDATE SET url = EXCLUDED.url RETURNING id"
            ),
            {"s": site, "u": url},
        ).scalar_one()
        version_id = session.execute(
            text(
                "INSERT INTO document_versions (page_id, version, content_hash, title, blocks, "
                "fields, crawled_at) VALUES (:p, :v, :h, :t, CAST(:b AS jsonb), "
                "CAST(:f AS jsonb), now()) RETURNING id"
            ),
            {
                "p": page_id,
                "v": version,
                "h": f"{version_id_seed(url, version):064x}",
                "t": title,
                "b": json.dumps(blocks or []),
                "f": json.dumps(fields or {}),
            },
        ).scalar_one()
        session.execute(
            text("UPDATE pages SET current_version = :v WHERE id = :p"),
            {"v": version, "p": page_id},
        )
    return Page(version_id, page_id, url, site)


def version_id_seed(url: str, version: int) -> int:
    return abs(hash((url, version))) % (16**60)


def _count(sessions: sessionmaker[Session], table: str) -> int:
    with sessions() as session:
        return int(session.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


def _edges(sessions: sessionmaker[Session]) -> set[tuple[str, str, str, str]]:
    with sessions() as session:
        rows = session.execute(
            text(
                "SELECT e.type, s.name, d.name, e.qualifier FROM kg_edge e "
                "JOIN kg_node s ON s.id = e.source_id JOIN kg_node d ON d.id = e.target_id"
            )
        ).all()
    return {(t, s, d, q) for t, s, d, q in rows}


ANN_FIELDS = {
    "first_aired": "1999-10-20",
    "alternative_titles": ["Wan Pisu (Japanese)"],
    "staff": {"Director": "Aya Komaki", "Original Manga": "Eiichirō Oda"},
    "genres": ["adventure"],
}
ANN_BLOCKS = [{"type": "paragraph", "text": "[adapted from One Piece (manga)]Related anime:"}]


def test_building_twice_gives_the_same_rows(sessions: sessionmaker[Session]) -> None:
    page = _version(
        sessions, "ann", "https://ann.test/op", "One Piece (TV 1999)",
        fields=ANN_FIELDS, blocks=ANN_BLOCKS,
    )  # fmt: skip
    first = build_selector_facts(sessions, page.version_id)
    assert first is not None and first.evidence > 0
    counts = {t: _count(sessions, t) for t in ("kg_node", "kg_edge", "kg_evidence", "kg_alias")}
    again = build_selector_facts(sessions, page.version_id)
    assert again is not None and again.evidence == 0
    assert {t: _count(sessions, t) for t in counts} == counts
    assert _edges(sessions) == {
        ("WORKED_ON", "Aya Komaki", "One Piece", "Director"),
        ("WORKED_ON", "Eiichirō Oda", "One Piece", "Original Manga"),
        ("HAS_GENRE", "One Piece", "adventure", ""),
        ("PART_OF", "One Piece", "One Piece", ""),
        ("CREATED", "Eiichirō Oda", "One Piece", ""),
    }
    with sessions() as session:
        evidence = session.execute(
            text(
                "SELECT v.field, v.span, v.url, v.version_id FROM kg_evidence v "
                "JOIN kg_edge e ON e.id = v.edge_id WHERE e.qualifier = 'Director'"
            )
        ).one()
    assert tuple(evidence) == ("staff", "Director: Aya Komaki", page.url, page.version_id)


def test_the_same_work_on_three_sites_is_one_node(sessions: sessionmaker[Session]) -> None:
    build = [
        _version(sessions, "ann", "https://ann.test/op", "One Piece (TV 1999)",
                 fields=ANN_FIELDS, blocks=ANN_BLOCKS),
        _version(sessions, "anisearch", "https://as.test/op", "One Piece (1999)",
                 fields={"type": "TV-Series", "published": "20.10.1999", "season": "Fall 1999",
                         "studio": "Toei Animation Co., Ltd."}),
        _version(sessions, "anichart", "https://ac.test/Fall-1999", "Fall 1999",
                 fields={"season": "Fall 1999"},
                 blocks=[{"type": "heading", "level": 2, "text": "TV"},
                         {"type": "heading", "level": 3, "text": "ONE PIECE"},
                         {"type": "paragraph", "text": "Toei Animation"},
                         {"type": "paragraph", "text": "October 20, 1999"}]),
    ]  # fmt: skip
    for page in build:
        build_selector_facts(sessions, page.version_id)
    with sessions() as session:
        anime = (
            session.execute(text("SELECT key FROM kg_node WHERE type = 'Anime' ORDER BY key"))
            .scalars()
            .all()
        )
        studios = session.execute(text("SELECT key FROM kg_node WHERE type = 'Studio'")).all()
        aliases = set(
            session.execute(
                text(
                    "SELECT a.alias FROM kg_alias a JOIN kg_node n ON n.id = a.node_id "
                    "WHERE n.key = 'one piece|1999'"
                )
            ).scalars()
        )
        produced = session.execute(
            text("SELECT count(*) FROM kg_evidence v JOIN kg_edge e ON e.id = v.edge_id "
                 "WHERE e.type = 'PRODUCED_BY'")
        ).scalar_one()  # fmt: skip
    assert anime == ["one piece|1999"]
    assert len(studios) == 1  # "Toei Animation Co., Ltd." and "Toei Animation"
    assert {"One Piece (TV 1999)", "One Piece (1999)", "ONE PIECE", "Wan Pisu"} <= aliases
    assert produced == 2  # one edge, supported by aniSearch and AniChart


def _relation(source: Mention, target: Mention, span: str) -> Fact:
    return Fact("RELATED_TO", source, target, Origin(span, field="card"), qualifier="sequel")


def test_a_year_less_mention_joins_the_dated_node(sessions: sessionmaker[Session]) -> None:
    dbz = Mention("Anime", "Dragon Ball Z", year=1989)
    gt_page = _version(sessions, "anichart", "https://ac.test/Winter-1996", "Winter 1996")
    facts = Extraction()
    gt = Mention("Anime", "Dragon Ball GT", year=1996)
    facts.add(_relation(Mention("Anime", "Dragon Ball Z"), gt, "Sequel to DBZ"))
    write_page(sessions, gt_page, facts)  # no dated Dragon Ball Z yet: a "?" node
    with sessions() as session:
        assert session.scalar(text("SELECT count(*) FROM kg_node WHERE key = 'dragon ball z|?'"))
    dbz_page = _version(sessions, "ann", "https://ann.test/dbz", "Dragon Ball Z (TV)")
    later = Extraction()
    credit = Origin("Series Director: Daisuke Nishio", field="staff")
    nishio = Mention("Person", "Daisuke Nishio")
    later.add(Fact("WORKED_ON", nishio, dbz, credit, "Series Director"))
    write_page(sessions, dbz_page, later)
    with sessions() as session:
        keys = set(session.execute(text("SELECT key FROM kg_node WHERE type = 'Anime'")).scalars())
        rule = session.scalar(
            text("SELECT rule FROM kg_alias WHERE alias = 'Dragon Ball Z' AND rule = 'yearless'")
        )
    assert keys == {"dragon ball z|1989", "dragon ball gt|1996"}  # the "?" node was merged
    assert rule == "yearless"
    assert ("RELATED_TO", "Dragon Ball Z", "Dragon Ball GT", "sequel") in _edges(sessions)
    # and a later year-less mention goes straight to the dated node
    write_page(sessions, gt_page, facts)
    with sessions() as session:
        assert session.scalar(text("SELECT count(*) FROM kg_node WHERE key LIKE '%|?'")) == 0


def test_another_name_of_another_format_is_not_the_same_work(
    sessions: sessionmaker[Session],
) -> None:
    """ANN gives the 1989 film "Dead Zone" the other title "Dragon Ball Z": the TV
    series of that year, found later under that name, stays its own node."""
    film = Mention("Anime", "Dragon Ball Z: Dead Zone", year=1989, format="movie",
                   aliases=("Dragon Ball Z",))  # fmt: skip
    series = Mention("Anime", "Dragon Ball Z (TV)", year=1989)
    nishio = Mention("Person", "Daisuke Nishio")
    page = _version(sessions, "ann", "https://ann.test/dbz", "Dragon Ball Z (TV)")
    facts = Extraction()
    facts.add(Fact("WORKED_ON", nishio, film, Origin("Director: Daisuke Nishio", field="staff"),
                   "Director"))  # fmt: skip
    facts.add(Fact("WORKED_ON", nishio, series, Origin("Series Director: Daisuke Nishio",
                   field="staff"), "Series Director"))  # fmt: skip
    write_page(sessions, page, facts)
    with sessions() as session:
        keys = set(session.execute(text("SELECT key FROM kg_node WHERE type = 'Anime'")).scalars())
    assert keys == {"dragon ball z dead zone|1989", "dragon ball z|1989"}


def write_page(sessions: sessionmaker[Session], page: Page, facts: Extraction) -> None:
    with sessions.begin() as session:
        write_facts(session, page, facts, source="selector", extractor="selector")


def test_a_new_version_drops_a_relation_but_keeps_one_another_page_supports(
    sessions: sessionmaker[Session],
) -> None:
    x = Mention("Anime", "Show X", year=2000)
    y = Mention("Anime", "Show Y", year=2001)
    z = Mention("Anime", "Show Z", year=2002)
    a1 = _version(sessions, "anichart", "https://ac.test/a", "A")
    both = Extraction()
    both.add(_relation(x, y, "Sequel to Show X (Y)"))
    both.add(_relation(x, z, "Sequel to Show X (Z)"))
    write_page(sessions, a1, both)
    b = _version(sessions, "anichart", "https://ac.test/b", "B")
    only_z = Extraction()
    only_z.add(_relation(x, z, "Sequel to Show X (Z, on B)"))
    write_page(sessions, b, only_z)
    assert len(_edges(sessions)) == 2

    a2 = _version(sessions, "anichart", "https://ac.test/a", "A", version=2)
    nothing = Extraction()  # the new version of page A states neither relation
    nothing.nodes.append(both.nodes[0])
    result = write_facts_result(sessions, a2, nothing)
    assert _edges(sessions) == {("RELATED_TO", "Show X", "Show Z", "sequel")}  # B still says so
    assert result.removed_edges == 1
    with sessions() as session:
        names = set(session.execute(text("SELECT name FROM kg_node")).scalars())
        old = session.scalar(
            text("SELECT count(*) FROM kg_evidence WHERE version_id = :v"), {"v": a1.version_id}
        )
    assert names == {"Show X", "Show Z"}  # Show Y lost its only evidence
    assert old == 0


def write_facts_result(sessions: sessionmaker[Session], page: Page, facts: Extraction) -> Any:
    with sessions.begin() as session:
        return write_facts(session, page, facts, source="selector", extractor="selector")
