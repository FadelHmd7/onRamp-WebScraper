"""Link-table edges (G9, bonus): Phase 1's links between stored pages.

A page about one work (an ANN or aniSearch show page) has one subject: the
node its ``title`` evidence points at. A link from the current version of
one such page to another active one becomes a ``LINKS_TO`` edge between the
two subjects, with the link (its text, or the target URL) as evidence on the
linking page's version. The edge says only "this page links to that one";
the traversal uses it when asked to (``links=True``), never by default.

Running it again adds nothing. A new version of a page deletes the page's
older evidence (graph/store.py), so its old links' edges go with it; the
next run adds the new version's.
"""

from dataclasses import dataclass
from typing import Any, cast

from sqlalchemy import CursorResult, TextClause, text
from sqlalchemy.orm import Session

from onramp_scraper.graph.store import lock_graph

_SUBJECTS = """
subjects AS MATERIALIZED (
    SELECT v.page_id, min(v.node_id) AS node_id, min(v.version_id) AS version_id
    FROM kg_evidence v
    JOIN pages p ON p.id = v.page_id AND p.status = 'active'
    JOIN document_versions d ON d.id = v.version_id AND d.version = p.current_version
    WHERE v.field = 'title' AND v.node_id IS NOT NULL
    GROUP BY v.page_id
    HAVING count(DISTINCT v.node_id) = 1
),
pairs AS MATERIALIZED (
    SELECT DISTINCT ON (a.node_id, b.node_id, a.page_id)
           a.node_id AS source_id, b.node_id AS target_id, a.page_id, a.version_id,
           src.url, coalesce(nullif(l.text, ''), l.target_url) AS span
    FROM subjects a
    JOIN links l ON l.version_id = a.version_id
    JOIN pages t ON t.url = l.target_url
    JOIN subjects b ON b.page_id = t.id
    JOIN pages src ON src.id = a.page_id
    WHERE a.node_id <> b.node_id
    ORDER BY a.node_id, b.node_id, a.page_id, l.position
)
"""

_INSERT_EDGES = """
INSERT INTO kg_edge (type, source_id, target_id, qualifier)
SELECT DISTINCT 'LINKS_TO', source_id, target_id, '' FROM pairs
ON CONFLICT (type, source_id, target_id, qualifier) DO NOTHING
"""

_EDGES = text("WITH " + _SUBJECTS + _INSERT_EDGES)

_EVIDENCE = text(
    "WITH "
    + _SUBJECTS
    + """
INSERT INTO kg_evidence (edge_id, version_id, page_id, url, field, span, source, extractor,
                         fingerprint)
SELECT e.id, pairs.version_id, pairs.page_id, pairs.url, 'links', pairs.span, 'selector', 'links',
       encode(sha256(convert_to(concat_ws('|', 'links', e.id, pairs.version_id, pairs.span),
                                'UTF8')), 'hex')
FROM pairs JOIN kg_edge e ON e.type = 'LINKS_TO' AND e.source_id = pairs.source_id
                         AND e.target_id = pairs.target_id AND e.qualifier = ''
ON CONFLICT (fingerprint) DO NOTHING
"""
)


@dataclass(frozen=True)
class LinkResult:
    edges: int
    evidence: int
    pruned: int


def _count(session: Session, statement: TextClause) -> int:
    """Run a write and return how many rows it touched."""
    result = cast("CursorResult[Any]", session.execute(statement))
    return result.rowcount or 0


_PRUNE = text(
    "DELETE FROM kg_edge e WHERE e.type = 'LINKS_TO' AND NOT EXISTS "
    "(SELECT 1 FROM kg_evidence v WHERE v.edge_id = e.id)"
)


def build_link_edges(session: Session) -> LinkResult:
    """Add the link edges of every current version, in the caller's transaction."""
    lock_graph(session)
    edges = _count(session, _EDGES)
    evidence = _count(session, _EVIDENCE)
    pruned = _count(session, _PRUNE)  # link edges whose evidence went with an older version
    return LinkResult(edges, evidence, pruned)


def drop_link_edges(session: Session) -> int:
    """Remove every link edge (its evidence goes with it), to compare without them."""
    lock_graph(session)
    return _count(session, text("DELETE FROM kg_edge WHERE type = 'LINKS_TO'"))
