"""Hybrid retrieval: keyword search and vector search over chunks, fused by rank.

Two queries on the ``chunks`` table, each taking the best ``candidates``:

- **keyword**: the chunk's generated ``tsvector`` (GIN index) against the
  question. The question's words are joined with OR, not AND: a natural
  question ("who directed One Piece?") rarely has all its words in one chunk.
  Chunks are ranked by how many *different* words of the question they
  contain, then by ``ts_rank_cd`` (cover density); ``ts_rank_cd`` alone put
  lists repeating "One Piece" forty times above the chunk that also had
  "studio" and "TV series". Among chunks matching as many words, those whose
  page title is mostly question words come first: "One Piece (TV 1999)" is
  about One Piece more than "One Piece: Episode of Luffy - Hand Island no
  Bōken (special)" is. The score is ``words + (title share + density) / 2``,
  title share being the fraction of the title's words found in the question
  and density ``rank / (rank + 1)``, both in [0, 1): 5.3 means five words
  matched. Quoted phrases stay phrases. Words that frame the question rather
  than name its content are left out of this side only (``content_words``):
  task words ("compare", "explain") and our sites' names, which no page
  text needs to contain ("Compare the rating on ANN and aniSearch" matched
  ANN's "compare ratings" links before the rating itself).
- **vector**: cosine distance between the question's embedding and the
  chunk's (HNSW index). With a site filter, pgvector's iterative scan keeps
  reading the index until enough chunks of that site are found.

Reciprocal rank fusion combines them: a chunk scores ``1 / (k + rank)`` in
each list it appears in (``k = 60``, the usual constant), so a chunk near
the top of both lists beats one at the top of only one, and the two scales
(``ts_rank_cd`` and cosine) never need to be compared.

With ``max_per_site``, no site takes more than that many places while other
sites still have candidates, so an answer can compare what several sites say
(the fused list alone often fills every place from the one site whose pages
repeat the question's words). Places a single site cannot share are filled
from it anyway: a quota never shortens the list.

Only the current version of active pages is searched: older versions' chunks
are deleted when a new one is indexed, and removed pages are filtered out.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from onramp_scraper.ai.client import ModelClient

RRF_K = 60
CANDIDATES = 50
RERANK_POOL = 30  # fused candidates the cross-encoder re-orders

# Words that say what to do with the answer, not what it is about.
TASK_WORDS = frozenset({
    "compare", "comparison", "compared", "versus", "vs", "difference", "differences",
    "between", "tell", "explain", "describe", "list", "summarize", "summarise", "according",
})  # fmt: skip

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
               ts_rank_cd(c.search, q.query, 32) AS density,
               to_tsvector('english', coalesce(c.heading_path[1], '')) AS title
        FROM chunks c
        CROSS JOIN q
        {_FILTER}
          AND c.search @@ q.query
    )
    SELECT id,
           matched + (density + cardinality(ARRAY(SELECT unnest(tsvector_to_array(title))
                                                  INTERSECT SELECT unnest(q.words)))
                                / greatest(length(title), 1)::float) / 2 AS score
    FROM hits CROSS JOIN q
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
    keyword_score: float | None = None  # words matched + (title share + density) / 2
    vector_rank: int | None = None
    vector_score: float | None = None  # cosine similarity, 1 - distance
    rerank_score: float | None = None  # cross-encoder relevance, when re-ranked


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(f"{x:.7g}" for x in vector) + "]"


def content_words(query: str, site_names: Iterable[str]) -> str:
    """The query without task words and site names; the query itself if nothing is left."""
    kept = query
    for name in sorted(set(site_names), key=len, reverse=True):  # "Anime News Network" first
        kept = re.sub(rf"(?i)\b{re.escape(name)}\b", " ", kept)
    kept = re.sub(r"\w+", lambda m: " " if m.group(0).lower() in TASK_WORDS else m.group(0), kept)
    kept = re.sub(r"\s+", " ", kept).strip()
    return kept if re.search(r"\w", kept) else query


def keyword_hits(
    session: Session, query: str, *, setting: str, site: str | None, n: int = CANDIDATES
) -> list[tuple[int, float]]:
    names = [name for row in session.execute(text("SELECT key, name FROM sites")) for name in row]
    params = {"q": content_words(query, names), "setting": setting, "site": site, "n": n}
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


def cap_per_site(items: list[Retrieved], limit: int, max_per_site: int | None) -> list[Retrieved]:
    """The best ``limit`` items, at most ``max_per_site`` from each site while
    other sites have items left; then the skipped ones, best first. Fused order is kept."""
    if max_per_site is None:
        return items[:limit]
    taken: list[int] = []
    per_site: dict[str, int] = {}
    for i, item in enumerate(items):
        if len(taken) == limit:
            break
        if per_site.get(item.site_key, 0) < max_per_site:
            taken.append(i)
            per_site[item.site_key] = per_site.get(item.site_key, 0) + 1
    chosen = set(taken)
    taken += [i for i in range(len(items)) if i not in chosen][: limit - len(taken)]
    return [items[i] for i in sorted(taken)]


def hybrid_search(
    session: Session,
    query: str,
    vector: list[float],
    *,
    setting: str,
    site: str | None = None,
    limit: int = 10,
    candidates: int = CANDIDATES,
    max_per_site: int | None = None,
    min_similarity: float | None = None,
    stats: dict[str, Any] | None = None,
) -> list[Retrieved]:
    """With ``min_similarity``, vector hits less similar than that are dropped
    before fusion (the distance threshold); ``stats`` receives the best
    similarity and how many were dropped."""
    keyword = keyword_hits(session, query, setting=setting, site=site, n=candidates)
    semantic = vector_hits(session, vector, setting=setting, site=site, n=candidates)
    if stats is not None:
        stats["best_similarity"] = round(semantic[0][1], 4) if semantic else None
        stats["threshold"] = min_similarity
        stats["below_threshold"] = 0
    if min_similarity is not None:
        close = [hit for hit in semantic if hit[1] >= min_similarity]
        if stats is not None:
            stats["below_threshold"] = len(semantic) - len(close)
        semantic = close
    fused = fuse(keyword, semantic)
    if max_per_site is None:
        fused = fused[:limit]  # only these need their details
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
    return cap_per_site(results, limit, max_per_site)


def rerank(models: ModelClient, query: str, results: list[Retrieved]) -> list[Retrieved]:
    """Re-order by the cross-encoder's score of (query, chunk text); ties keep fused order."""
    scores = models.rerank(query, [r.text for r in results])
    scored = [replace(r, rerank_score=s) for r, s in zip(results, scores, strict=True)]
    return sorted(scored, key=lambda r: -(r.rerank_score or 0.0))
