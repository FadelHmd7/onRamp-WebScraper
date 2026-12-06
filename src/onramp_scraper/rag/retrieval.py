"""Hybrid retrieval: keyword search and vector search over chunks, fused by rank.

Two queries on the ``chunks`` table, each taking the best ``candidates``:

- **keyword**: the chunk's generated ``tsvector`` (GIN index) against the
  question. The question's words are joined with OR, not AND: a natural
  question ("who directed One Piece?") rarely has all its words in one chunk.
  Chunks are ranked by how many *different* words of the question they
  contain, then by ``ts_rank_cd`` (cover density); ``ts_rank_cd`` alone put
  lists repeating "One Piece" forty times above the chunk that also had
  "studio" and "TV series". The score is ``words + density``, density being
  ``rank / (rank + 1)`` in [0, 1): 5.3 means five words matched. Quoted
  phrases stay phrases.
- **vector**: cosine distance between the question's embedding and the
  chunk's (HNSW index). With a site filter, pgvector's iterative scan keeps
  reading the index until enough chunks of that site are found.

Reciprocal rank fusion combines them: a chunk scores ``1 / (k + rank)`` in
each list it appears in (``k = 60``, the usual constant), so a chunk near
the top of both lists beats one at the top of only one, and the two scales
(``ts_rank_cd`` and cosine) never need to be compared.

Only the current version of active pages is searched: older versions' chunks
are deleted when a new one is indexed, and removed pages are filtered out.
"""

from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

RRF_K = 60
CANDIDATES = 50

# Current versions of active pages, one chunking setting, optionally one site.
_FILTER = """
    JOIN pages p ON p.id = c.page_id AND p.status = 'active' AND p.current_version = c.version
    WHERE c.setting = :setting
      AND (CAST(:site AS text) IS NULL OR c.site_key = :site)
"""

# The f-strings join constant fragments only; every user value is a bound parameter.
# websearch_to_tsquery parses the question (phrases, -exclusions); its ANDs are
# turned into ORs (see the module docstring).
_KEYWORD = f"""
    WITH q AS (
        SELECT to_tsquery('english', replace(
                   CAST(websearch_to_tsquery('english', :q) AS text), ' & ', ' | ')) AS query,
               tsvector_to_array(to_tsvector('english', :q)) AS words
    ),
    hits AS (
        SELECT c.id,
               cardinality(ARRAY(SELECT unnest(tsvector_to_array(c.search))
                                 INTERSECT SELECT unnest(q.words))) AS matched,
               ts_rank_cd(c.search, q.query, 32) AS density
        FROM chunks c
        CROSS JOIN q
        {_FILTER}
          AND c.search @@ q.query
    )
    SELECT id, matched + density AS score
    FROM hits
    ORDER BY score DESC, id
    LIMIT :n
"""  # noqa: S608

# The nearest chunks first, on the chunks table alone: joined to pages, the
# planner sorts every row instead of walking the HNSW index. Twice the
# candidates are taken so that chunks of removed pages, dropped after, still
# leave n. ORDER BY must be the distance alone for the index to serve it.
_VECTOR = """
    WITH nearest AS MATERIALIZED (
        SELECT c.id, c.page_id, c.version, c.embedding <=> CAST(:v AS vector) AS distance
        FROM chunks c
        WHERE c.setting = :setting
          AND (CAST(:site AS text) IS NULL OR c.site_key = :site)
        ORDER BY distance
        LIMIT 2 * :n
    )
    SELECT nearest.id, nearest.distance
    FROM nearest
    JOIN pages p ON p.id = nearest.page_id AND p.status = 'active'
                AND p.current_version = nearest.version
    ORDER BY nearest.distance, nearest.id
    LIMIT :n
"""

_DETAILS = """
    SELECT c.id, c.page_id, c.version, c.url, c.site_key, v.title, c.heading_path, c.text
    FROM chunks c JOIN document_versions v ON v.id = c.version_id
    WHERE c.id = ANY(:ids)
"""


@dataclass(frozen=True)
class Retrieved:
    """One chunk in the fused list, with how each side ranked it."""

    chunk_id: int
    page_id: int
    version: int
    url: str
    site_key: str
    title: str
    heading_path: tuple[str, ...]
    text: str
    fused_score: float
    keyword_rank: int | None = None  # 1 = best; None: not in that list
    keyword_score: float | None = None  # ts_rank_cd
    vector_rank: int | None = None
    vector_score: float | None = None  # cosine similarity, 1 - distance


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def keyword_hits(
    session: Session, query: str, *, setting: str, site: str | None, n: int = CANDIDATES
) -> list[tuple[int, float]]:
    params = {"q": query, "setting": setting, "site": site, "n": n}
    return [(row.id, float(row.score)) for row in session.execute(text(_KEYWORD), params)]


def vector_hits(
    session: Session, vector: list[float], *, setting: str, site: str | None, n: int = CANDIDATES
) -> list[tuple[int, float]]:
    # Read more of the HNSW graph than the default 40, and with a site filter
    # keep scanning until n chunks pass it (pgvector 0.8 iterative scans).
    session.execute(text("SET LOCAL hnsw.ef_search = 100"))
    session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    params = {"v": vector_literal(vector), "setting": setting, "site": site, "n": n}
    return [(row.id, 1.0 - float(row.distance)) for row in session.execute(text(_VECTOR), params)]


def fuse(
    keyword: list[tuple[int, float]], vector: list[tuple[int, float]], k: int = RRF_K
) -> list[tuple[int, float]]:
    """Reciprocal rank fusion: (chunk id, fused score), best first; ties by id."""
    scores: dict[int, float] = {}
    for hits in (keyword, vector):
        for rank, (chunk_id, _) in enumerate(hits, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def hybrid_search(
    session: Session,
    query: str,
    vector: list[float],
    *,
    setting: str,
    site: str | None = None,
    limit: int = 10,
    candidates: int = CANDIDATES,
) -> list[Retrieved]:
    keyword = keyword_hits(session, query, setting=setting, site=site, n=candidates)
    semantic = vector_hits(session, vector, setting=setting, site=site, n=candidates)
    fused = fuse(keyword, semantic)[:limit]
    if not fused:
        return []
    k_rank = {cid: (rank, score) for rank, (cid, score) in enumerate(keyword, start=1)}
    v_rank = {cid: (rank, score) for rank, (cid, score) in enumerate(semantic, start=1)}
    details = {
        row.id: row for row in session.execute(text(_DETAILS), {"ids": [cid for cid, _ in fused]})
    }
    results: list[Retrieved] = []
    for chunk_id, score in fused:
        row: Any = details[chunk_id]
        item = Retrieved(
            chunk_id=chunk_id,
            page_id=row.page_id,
            version=row.version,
            url=row.url,
            site_key=row.site_key,
            title=row.title,
            heading_path=tuple(row.heading_path),
            text=row.text,
            fused_score=score,
        )
        if chunk_id in k_rank:
            item = replace(
                item, keyword_rank=k_rank[chunk_id][0], keyword_score=k_rank[chunk_id][1]
            )
        if chunk_id in v_rank:
            item = replace(item, vector_rank=v_rank[chunk_id][0], vector_score=v_rank[chunk_id][1])
        results.append(item)
    return results
