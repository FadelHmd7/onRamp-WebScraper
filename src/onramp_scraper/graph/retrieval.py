"""Graph retrieval (G7): the question's entities, a walk from them, cited facts.

1. ``find_entities``: the question's word n-grams matched against
   ``kg_alias.normalized`` (longest first; a shorter n-gram inside a matched
   one is skipped), plus the nodes whose name embedding is closest to the
   question's when that similarity is high.
2. ``traverse``: one ``WITH RECURSIVE`` query walks up to ``depth`` hops from
   those nodes, in both directions, along the edge types the question's words
   point at (all types when none do). A node is never visited twice on one
   path, hubs (Studio, Genre, Season, Franchise) are not walked through, and
   each node expands at most ``FANOUT`` edges: those to the question's other
   entities first, then works (sequels, franchise, studio, season) before
   staff and genres, which a long-running series has by the hundred.
3. ``graph_sources``: every edge found becomes a line of "graph facts" for
   the page its evidence came from, and the chunks the LLM extracted it from
   are added as sources; hybrid search fills the rest. The answer step is
   the RAG one (``answer_from_sources``), so citations are checked the same way.
"""

import re
import time
from collections import defaultdict
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.graph.identity import key_parts, normalize
from onramp_scraper.rag import toon
from onramp_scraper.rag.answer import (
    Answer,
    answer_from_sources,
    refuse_too_far,
    search_detail,
    too_far,
)
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import Retrieved, hybrid_search, vector_literal
from onramp_scraper.rag.toon import FACT_FIELDS
from onramp_scraper.rag.trace import Trace
from onramp_scraper.storage.models import KG_EDGE_TYPES

MAX_DEPTH = 3
FANOUT = 40  # edges a node expands, at most
MAX_EDGES = 400  # edges a walk returns, nearest first
MAX_NGRAM = 8
NAME_SIMILARITY = 0.85  # name embedding vs question, to count as found
HUBS = ("Studio", "Genre", "Season", "Franchise")
# Estimated tokens of source text: Groq's free tier takes at most 8,000 tokens a
# request, prompt and answer included (G8: three questions over it were refused).
GRAPH_TOKENS = 3000  # the graph facts and their chunks
CONTEXT_TOKENS = 4500  # all sources, hybrid results included
# Link edges (G9) say only that one page links to another: walked when asked.
WALKED_TYPES = [t for t in KG_EDGE_TYPES if t != "LINKS_TO"]

# Question words that point at an edge type (prefixes of normalized words).
EDGE_WORDS: dict[str, tuple[str, ...]] = {
    "RELATED_TO": ("sequel", "prequel", "side", "spin", "follow", "related", "remake",
                   "summary", "continu", "precede", "before", "after", "movie", "film"),
    "WORKED_ON": ("direct", "staff", "music", "compos", "writ", "script", "screenplay",
                  "design", "produc", "who", "storyboard", "voice"),
    "CREATED": ("creat", "author", "manga", "original", "wrote", "written", "mangaka", "who"),
    "PRODUCED_BY": ("studio", "produc", "animat", "made", "make"),
    "AIRED_IN": ("season", "air", "when", "year", "premier", "broadcast", "spring",
                 "summer", "fall", "winter", "first"),
    "HAS_GENRE": ("genre", "theme", "kind", "type"),
    "PART_OF": ("franchise", "adapt", "based", "manga", "series"),
}  # fmt: skip
# Question words that narrow WORKED_ON to roles (substrings of the role).
ROLE_WORDS: dict[str, tuple[str, ...]] = {
    "direct": ("director",),
    "music": ("music",),
    "compos": ("music", "composition"),
    "script": ("script", "screenplay"),
    "screenplay": ("screenplay", "script"),
    "writ": ("script", "screenplay", "composition", "original"),
    "design": ("design",),
    "storyboard": ("storyboard",),
    "produc": ("producer",),
}
# Words that are never an entity name on their own.
_COMMON_WORDS = """a an and are as at be by did do does for from had has have he her his how in
    is it
    its many much of on one or our same she so that the their them then these this those to
    two was were what when where which who whom whose why with according data series anime
    show movie film season studio director other also first both sequel prequel"""
_COMMON = frozenset(_COMMON_WORDS.split())


@dataclass(frozen=True)
class Entity:
    id: int
    type: str
    name: str
    matched: str  # the question's words, or "embedding"


@dataclass(frozen=True)
class GraphEdge:
    id: int
    type: str
    source: int
    target: int
    qualifier: str
    depth: int  # hops from the nearest entity, 1 = touches one


@dataclass
class Subgraph:
    entities: list[Entity]
    nodes: dict[int, dict[str, Any]] = field(default_factory=dict)  # id -> {type, name}
    edges: list[GraphEdge] = field(default_factory=list)
    edge_types: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "entities": [e.__dict__ for e in self.entities],
            "edge_types": self.edge_types,
            "roles": self.roles,
            "nodes": [{"id": i, **n} for i, n in sorted(self.nodes.items())],
            "edges": [e.__dict__ for e in self.edges],
        }


# ------------------------------------------------------------------ entities


def ngrams(words: list[str], longest: int = MAX_NGRAM) -> list[tuple[int, int, str]]:
    """Every (start, end, phrase) of up to ``longest`` words, longest first."""
    out = []
    for size in range(min(longest, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            out.append((start, start + size, " ".join(words[start : start + size])))
    return out


def find_entities(
    session: Session, question: str, vector: list[float] | None = None, *, per_name: int = 3
) -> list[Entity]:
    words = normalize(question).split()
    grams = [g for g in ngrams(words) if not (g[1] - g[0] == 1 and _too_common(g[2]))]
    rows = session.execute(
        text(
            "SELECT a.normalized, n.id, n.type, n.name, "
            "(SELECT count(*) FROM kg_edge e WHERE e.source_id = n.id OR e.target_id = n.id) "
            "AS degree FROM kg_alias a JOIN kg_node n ON n.id = a.node_id "
            "WHERE a.normalized = ANY(:grams)"
        ),
        {"grams": sorted({g[2] for g in grams})},
    ).all()
    by_name: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
    for name, node_id, type_, display, degree in rows:
        by_name[name].append((-degree, node_id, type_, display))
    taken = [False] * len(words)
    found: dict[int, Entity] = {}
    for start, end, phrase in grams:  # longest first
        if phrase not in by_name or any(taken[start:end]):
            continue
        taken[start:end] = [True] * (end - start)
        for _, node_id, type_, display in sorted(set(by_name[phrase]))[:per_name]:
            found.setdefault(node_id, Entity(node_id, type_, display, phrase))
    if vector is not None:
        for entity in _by_embedding(session, vector):
            found.setdefault(entity.id, entity)
    return list(found.values())


def _too_common(word: str) -> bool:
    return word in _COMMON or len(word) < 3 or word.isdigit()


def _by_embedding(session: Session, vector: list[float], limit: int = 3) -> list[Entity]:
    rows = session.execute(
        text(
            "WITH near AS MATERIALIZED (SELECT id, type, name, embedding <=> CAST(:v AS vector) "
            "AS distance FROM kg_node WHERE embedding IS NOT NULL "
            "ORDER BY embedding <=> CAST(:v AS vector) LIMIT :limit) "
            "SELECT id, type, name FROM near WHERE 1 - distance >= :similarity"
        ),
        {"v": vector_literal(vector), "limit": limit, "similarity": NAME_SIMILARITY},
    ).all()
    return [Entity(i, t, n, "embedding") for i, t, n in rows]


# ------------------------------------------------------------------ the walk


def edge_types_for(question: str) -> list[str]:
    words = normalize(question).split()
    chosen = [
        t
        for t, prefixes in EDGE_WORDS.items()
        if any(w.startswith(p) for w in words for p in prefixes)
    ]
    return chosen or list(WALKED_TYPES)


def roles_for(question: str) -> list[str]:
    words = normalize(question).split()
    roles = {
        role
        for prefix, found in ROLE_WORDS.items()
        if any(w.startswith(prefix) for w in words)
        for role in found
    }
    return sorted(roles)


_WALK = text(
    """
WITH RECURSIVE walk(node_id, depth, path, edge_id) AS (
    SELECT id, 0, ARRAY[id], NULL::bigint FROM kg_node WHERE id = ANY(:seeds)
  UNION ALL
    SELECT step.other, w.depth + 1, w.path || step.other, step.id
    FROM walk w
    JOIN kg_node here ON here.id = w.node_id
    CROSS JOIN LATERAL (
        SELECT e.id, CASE WHEN e.source_id = w.node_id THEN e.target_id
                          ELSE e.source_id END AS other
        FROM kg_edge e
        WHERE (e.source_id = w.node_id OR e.target_id = w.node_id)
          AND e.type = ANY(:types)
          AND (e.type <> 'WORKED_ON' OR cardinality(CAST(:roles AS text[])) = 0
               OR lower(e.qualifier) LIKE ANY(:roles))
        ORDER BY (CASE WHEN e.source_id = w.node_id THEN e.target_id ELSE e.source_id END)
                 = ANY(:seeds) DESC,
                 CASE e.type WHEN 'RELATED_TO' THEN 0 WHEN 'PART_OF' THEN 1
                     WHEN 'CREATED' THEN 2 WHEN 'PRODUCED_BY' THEN 3 WHEN 'AIRED_IN' THEN 4
                     WHEN 'WORKED_ON' THEN 5 ELSE 6 END,
                 e.id
        LIMIT :fanout
    ) step
    WHERE w.depth < :depth
      AND NOT step.other = ANY(w.path)
      AND (w.depth = 0 OR here.type <> ALL(:hubs))
)
SELECT e.id, e.type, e.source_id, e.target_id, e.qualifier, min(w.depth) AS depth
FROM walk w JOIN kg_edge e ON e.id = w.edge_id
GROUP BY e.id ORDER BY depth, e.id LIMIT :max_edges
"""
)


def traverse(
    session: Session,
    seeds: list[int],
    *,
    depth: int = 2,
    types: list[str] | None = None,
    roles: list[str] | None = None,
    fanout: int = FANOUT,
    max_edges: int = MAX_EDGES,
) -> list[GraphEdge]:
    """The edges within ``depth`` hops of ``seeds`` (``WITH RECURSIVE``), nearest first."""
    if not seeds:
        return []
    rows = session.execute(
        _WALK,
        {
            "seeds": seeds,
            "depth": max(1, min(depth, MAX_DEPTH)),
            "types": types or WALKED_TYPES,
            "roles": [f"%{r}%" for r in roles or []],
            "hubs": list(HUBS),
            "fanout": fanout,
            "max_edges": max_edges,
        },
    ).all()
    return [GraphEdge(*row) for row in rows]


def load_nodes(session: Session, ids: set[int]) -> dict[int, dict[str, Any]]:
    rows = session.execute(
        text("SELECT id, type, name, key FROM kg_node WHERE id = ANY(:ids)"),
        {"ids": sorted(ids)},
    ).all()
    return {i: {"type": t, "name": n, "key": k} for i, t, n, k in rows}


def subgraph(
    session: Session,
    question: str,
    vector: list[float] | None,
    *,
    depth: int = 2,
    links: bool = False,
) -> Subgraph:
    entities = find_entities(session, question, vector)
    types = edge_types_for(question) + (["LINKS_TO"] if links else [])
    graph = Subgraph(entities, edge_types=types, roles=roles_for(question))
    graph.edges = traverse(
        session, [e.id for e in entities], depth=depth, types=graph.edge_types, roles=graph.roles
    )
    ids = {e.id for e in entities} | {n for e in graph.edges for n in (e.source, e.target)}
    graph.nodes = load_nodes(session, ids)
    return graph


# ------------------------------------------------------------------ sources


def _dated_name(node: dict[str, Any]) -> str:
    """An Anime's name with its year, to tell apart two works of one name."""
    if node["type"] != "Anime":
        return str(node["name"])
    year = key_parts(node["key"])[1]
    return f"{node['name']} ({year})" if year else str(node["name"])


def fact_triple(edge: GraphEdge, nodes: dict[int, dict[str, Any]]) -> tuple[str, str, str]:
    """The edge as (subject, relation, object), read left to right."""
    source, target = nodes[edge.source]["name"], nodes[edge.target]["name"]
    if source == target:  # Naruto (2002) and its OAV Naruto (2005)
        source, target = _dated_name(nodes[edge.source]), _dated_name(nodes[edge.target])
    if edge.type == "RELATED_TO":
        kind = (edge.qualifier or "other").replace("_", "-")
        if kind == "other":
            return target, "is related to", source
        return target, f"{kind} of", source
    if edge.type == "WORKED_ON":
        return source, f"{edge.qualifier or 'staff'} of", target
    if edge.type == "LINKS_TO":
        return f"the page about {source}", "links to", f"the page about {target}"
    verbs = {
        "CREATED": "created",
        "PRODUCED_BY": "produced by",
        "AIRED_IN": "aired in",
        "HAS_GENRE": "has the genre",
        "PART_OF": "is part of",
    }
    return source, verbs.get(edge.type, edge.type), target


def fact_line(edge: GraphEdge, nodes: dict[int, dict[str, Any]]) -> str:
    source, target = nodes[edge.source]["name"], nodes[edge.target]["name"]
    if source == target:  # Naruto (2002) and its OAV Naruto (2005)
        source, target = _dated_name(nodes[edge.source]), _dated_name(nodes[edge.target])
    if edge.type == "RELATED_TO":
        kind = (edge.qualifier or "other").replace("_", "-")
        if kind == "other":
            return f"{target} is related to {source}"
        return f"{target} is a {kind} of {source}"
    if edge.type == "WORKED_ON":
        return f"{source} worked on {target} as {edge.qualifier or 'staff'}"
    if edge.type == "LINKS_TO":
        return f"the page about {source} links to the page about {target}"
    verbs = {
        "CREATED": "created",
        "PRODUCED_BY": "was produced by",
        "AIRED_IN": "aired in",
        "HAS_GENRE": "has the genre",
        "PART_OF": "is part of",
    }
    return f"{source} {verbs.get(edge.type, edge.type)} {target}"


_EVIDENCE = text(
    """
SELECT DISTINCT ON (v.edge_id, v.page_id) v.edge_id, v.page_id, v.url, v.chunk_id, v.span,
       p.site_key, coalesce(d.title, v.url) AS title, d.version
FROM kg_evidence v
JOIN pages p ON p.id = v.page_id
JOIN document_versions d ON d.id = v.version_id
WHERE v.edge_id = ANY(:edges)
ORDER BY v.edge_id, v.page_id, v.chunk_id NULLS LAST
"""
)

_CHUNKS = text(
    """
SELECT id, page_id, version, url, site_key, heading_path, text FROM chunks
WHERE id = ANY(:ids) AND setting = :setting
"""
)


def graph_sources(
    session: Session,
    graph: Subgraph,
    *,
    setting: str,
    max_pages: int,
    facts: str = "toon",
    stats: dict[str, int] | None = None,
) -> list[Retrieved]:
    """Per evidence page, nearest first: its facts as one source, then its chunks.

    ``facts`` is how the facts are written: ``toon``, one TOON table (``rag/toon.py``),
    or ``lines``, one sentence per fact (before TOON; kept to measure the difference).
    ``stats``, when given, gets the pages and facts used and the estimated tokens of
    the facts both ways (for the trace: what TOON saved on this question).
    """
    if not graph.edges:
        return []
    depth = {e.id: e.depth for e in graph.edges}
    by_id = {e.id: e for e in graph.edges}
    pages: dict[int, dict[str, Any]] = {}
    for edge_id, page_id, url, chunk_id, span, site, title, version in session.execute(
        _EVIDENCE, {"edges": list(by_id)}
    ):
        page = pages.setdefault(
            page_id,
            {"url": url, "site": site, "title": title, "version": version, "depth": 9,
             "facts": {}, "chunks": []},
        )  # fmt: skip
        page["depth"] = min(page["depth"], depth[edge_id])
        page["facts"].setdefault(edge_id, span)
        if chunk_id is not None and chunk_id not in page["chunks"]:
            page["chunks"].append(chunk_id)
    chosen = sorted(pages.items(), key=lambda p: (p[1]["depth"], -len(p[1]["facts"]), p[0]))
    chosen = chosen[:max_pages]
    chunk_ids = [c for _, page in chosen for c in page["chunks"]]
    found = session.execute(_CHUNKS, {"ids": chunk_ids, "setting": setting})
    chunks = {row.id: row for row in found}
    out: list[Retrieved] = []
    for page_id, page in chosen:
        ordered = sorted(page["facts"].items(), key=lambda f: (depth[f[0]], f[0]))
        sentences = "\n".join(
            f'- {fact_line(by_id[e], graph.nodes)} (evidence: "{_short(span)}")'
            for e, span in ordered
        )
        if facts == "toon":
            rows = []
            for e, span in ordered:
                triple = fact_triple(by_id[e], graph.nodes)
                values = (*triple, toon.rest_of(_short(span), triple))
                rows.append(dict(zip(FACT_FIELDS, values, strict=True)))
            body = toon.table("facts", rows)
        else:
            body = sentences
        if stats is not None:
            stats["pages"] = stats.get("pages", 0) + 1
            stats["facts"] = stats.get("facts", 0) + len(ordered)
            stats["sentence_tokens"] = stats.get("sentence_tokens", 0) + count_tokens(sentences)
            stats["toon_tokens"] = stats.get("toon_tokens", 0) + count_tokens(body)
        heading = (page["title"], "Graph facts")
        out.append(
            Retrieved(
                chunk_id=0, page_id=page_id, version=page["version"], url=page["url"],
                site_key=page["site"], title=page["title"], heading_path=heading,
                text=" > ".join(heading) + "\n" + body,
                fused_score=1.0 / (1 + page["depth"]),
            )
        )  # fmt: skip
        for chunk_id in page["chunks"]:
            row = chunks.get(chunk_id)
            if row is not None:
                out.append(
                    Retrieved(
                        chunk_id=row.id, page_id=row.page_id, version=row.version, url=row.url,
                        site_key=row.site_key, title=page["title"],
                        heading_path=tuple(row.heading_path), text=row.text,
                        fused_score=1.0 / (1 + page["depth"]),
                    )
                )  # fmt: skip
    return out


def _short(span: str, limit: int = 160) -> str:
    span = re.sub(r"\s+", " ", span).strip().replace('"', "'")
    return span if len(span) <= limit else span[:limit].rsplit(" ", 1)[0] + " …"


@dataclass(frozen=True)
class GraphAnswer:
    answer: Answer
    subgraph: Subgraph


def _cut_facts(source: Retrieved, budget: int) -> Retrieved:
    """A facts source cut to its first (nearest) facts that fit ``budget``."""
    heading, body = source.text.split("\n", 1)
    if body.startswith("facts["):  # a TOON table: keep whole rows, then re-count them
        rows = toon.rows_of(body, "facts")
        header, *lines = body.split("\n")  # the header names the count: it is rebuilt
        used = count_tokens(heading) + count_tokens(header)
        kept_rows = []
        for row, line in zip(rows, lines, strict=False):
            used += count_tokens(line)
            if used > budget:
                break
            kept_rows.append(row)
        return replace(source, text=heading + "\n" + toon.table("facts", kept_rows))
    lines = body.split("\n")
    kept, used = [heading], count_tokens(heading)
    for line in lines:
        used += count_tokens(line)
        if used > budget:
            break
        kept.append(line)
    return replace(source, text="\n".join(kept))


def fit_budget(sources: list[Retrieved], budget: int) -> list[Retrieved]:
    """Sources in order while they fit; a facts source that does not is cut to fit."""
    out: list[Retrieved] = []
    left = budget
    for source in sources:
        cost = count_tokens(source.text)
        if cost > left:
            if source.chunk_id != 0 or left < 100:
                continue  # a later, shorter chunk may still fit
            source = _cut_facts(source, left)
            cost = count_tokens(source.text)
        out.append(source)
        left -= cost
    return out


def ask_graph(
    session: Session,
    models: ModelClient,
    question: str,
    *,
    setting: str,
    top_k: int = 8,
    depth: int = 2,
    fill: bool = True,
    links: bool = False,
    min_similarity: float | None = None,
    trace: Trace | None = None,
) -> GraphAnswer:
    """Graph facts and their chunks first (up to ``top_k`` pages), then hybrid search.

    The model sees at most ``2 * top_k`` sources: the facts of ``top_k`` pages
    with their evidence chunks, and with ``fill`` the hybrid top ``top_k``,
    within ``GRAPH_TOKENS`` and ``CONTEXT_TOKENS``.
    """
    started = time.monotonic()
    trace = trace or Trace()
    vector = models.embed_query(question)
    trace.step("embed", "Turned the question into a vector",
               dimensions=len(vector), model=models.embedding_model)  # fmt: skip
    graph = subgraph(session, question, vector, depth=depth, links=links)
    names = ", ".join(e.name for e in graph.entities[:3]) or "none"
    trace.step(
        "entities", f"Found the question's entities: {names}",
        entities=[{"id": e.id, "name": e.name, "type": e.type, "matched": e.matched}
                  for e in graph.entities],
    )  # fmt: skip
    trace.step("walk", walk_label(graph, depth), **walk_detail(graph, depth))
    stats: dict[str, int] = {}
    found = graph_sources(session, graph, setting=setting, max_pages=top_k, stats=stats)
    sources = fit_budget(found[: 2 * top_k], GRAPH_TOKENS)
    saved = stats.get("sentence_tokens", 0) - stats.get("toon_tokens", 0)
    trace.step(
        "facts", f"Wrote {stats.get('facts', 0)} facts from {stats.get('pages', 0)} pages as TOON",
        pages=stats.get("pages", 0), facts=stats.get("facts", 0),
        sentence_tokens=stats.get("sentence_tokens", 0), toon_tokens=stats.get("toon_tokens", 0),
        saved_tokens=saved, kept_sources=len(sources),
    )  # fmt: skip
    if fill:
        seen = {s.chunk_id for s in sources}
        search: dict[str, Any] = {}
        extra = hybrid_search(session, question, vector, setting=setting, limit=top_k,
                              min_similarity=min_similarity, stats=search)  # fmt: skip
        room = 2 * top_k - len(sources)
        extra = [s for s in extra if s.chunk_id not in seen][: max(room, top_k // 2)]
        used = sum(count_tokens(s.text) for s in sources)
        extra = fit_budget(extra, CONTEXT_TOKENS - used)
        trace.step("search", f"Added {len(extra)} passages from hybrid search",
                   **search_detail(extra), **search)  # fmt: skip
        if not sources and too_far(search):  # no fact and no close passage
            answer = refuse_too_far(models, question, [], search, started=started, trace=trace)
            return GraphAnswer(answer, graph)
        sources += extra
    answer = answer_from_sources(models, question, sources, started=started, trace=trace)
    return GraphAnswer(answer, graph)


WALK_SAMPLE = 8  # edges per hop shown in the trace


def walk_label(graph: Subgraph, depth: int) -> str:
    if not graph.edges:
        return "Walked the graph: no facts around these entities"
    hops = max(e.depth for e in graph.edges)
    return f"Walked {hops} hop{'s' if hops > 1 else ''} and found {len(graph.edges)} facts"


def walk_detail(graph: Subgraph, depth: int) -> dict[str, Any]:
    """Per hop, how many edges were found and the first few, as the page draws them."""
    by_depth: dict[int, list[GraphEdge]] = defaultdict(list)
    for edge in graph.edges:
        by_depth[edge.depth].append(edge)
    hops = []
    for d in sorted(by_depth):
        # First the edges that lead on to the next hop (the paths the walk took),
        # relations between works before staff, so the drawing shows the chain.
        onward = {n for e in by_depth.get(d + 1, []) for n in (e.source, e.target)}
        ranked = sorted(
            by_depth[d],
            key=lambda e: (
                not ({e.source, e.target} & onward),
                e.type != "RELATED_TO",
            ),
        )
        sample = []
        for edge in ranked[:WALK_SAMPLE]:
            subject, relation, obj = fact_triple(edge, graph.nodes)
            sample.append({
                "id": edge.id, "type": edge.type, "source": edge.source, "target": edge.target,
                "source_name": graph.nodes[edge.source]["name"],
                "target_name": graph.nodes[edge.target]["name"],
                "fact": f"{subject} — {relation} — {obj}",
            })  # fmt: skip
        hops.append({"depth": d, "edges": len(by_depth[d]), "sample": sample})
    return {
        "max_depth": depth,
        "edge_types": graph.edge_types,
        "roles": graph.roles,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "hops": hops,
    }
