"""Writing graph facts with their evidence, and removing unsupported ones (G3, G6).

``write_facts`` stores what one extractor (``selector`` or ``llm``) read from
one document version, in the caller's transaction:

1. evidence of the page's *other* versions is deleted (a new version
   replaces the old one's facts), and so is this version's evidence from the
   same extractor that the new facts no longer contain;
2. each mention becomes a node by its identity key (graph/identity.py); an
   Anime named without a year joins the one node of that title with a year;
3. edges and evidence rows are inserted, ignoring ones already there;
4. edges, then nodes, left without any evidence are deleted.

Graph writes take one advisory lock, so two workers never resolve the same
new name into two nodes. They are short; the slow part (the LLM) runs before.
"""

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from onramp_scraper.graph.identity import (
    display_name,
    formats_compatible,
    key_parts,
    node_key,
    normalize,
    split_title,
)
from onramp_scraper.graph.ontology import Extraction, Mention, Origin

Source = Literal["selector", "llm"]
GRAPH_LOCK = 7_310_431  # pg_advisory_xact_lock key for graph writes


@dataclass(frozen=True)
class Page:
    version_id: int
    page_id: int
    url: str
    site_key: str


@dataclass(frozen=True)
class WriteResult:
    nodes: int  # distinct nodes the facts touched
    edges: int
    evidence: int  # evidence rows inserted (0 when nothing changed)
    removed_edges: int
    removed_nodes: int


def lock_graph(session: Session) -> None:
    session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": GRAPH_LOCK})


def write_facts(
    session: Session, page: Page, facts: Extraction, *, source: Source, extractor: str
) -> WriteResult:
    lock_graph(session)
    resolver = Resolver(session, page.site_key)
    resolver.prefetch([n.mention for n in facts.nodes])
    evidence: list[dict[str, Any]] = []
    node_ids: set[int] = set()
    for node_fact in facts.nodes:
        node = resolver.node(node_fact.mention)
        if node is not None:
            node_ids.add(node)
            evidence.append(_evidence(page, node_fact.origin, source, extractor, node=node))
    wanted: dict[tuple[str, int, int, str], list[Origin]] = {}
    for fact in facts.edges:
        src, dst = resolver.node(fact.source), resolver.node(fact.target)
        if src is not None and dst is not None:
            src, dst = resolver.current(src), resolver.current(dst)
            if src != dst:
                wanted.setdefault((fact.type, src, dst, fact.qualifier), []).append(fact.origin)
    resolver.flush()
    edge_ids = _upsert_edges(session, list(wanted))
    for edge_key, origins in wanted.items():
        for origin in origins:
            evidence.append(_evidence(page, origin, source, extractor, edge=edge_ids[edge_key]))
    # A merge while resolving may have moved a node: point its evidence at the winner.
    for row in evidence:
        if row["node_id"] is not None and row["node_id"] != resolver.current(row["node_id"]):
            row["node_id"] = resolver.current(row["node_id"])
            row["fingerprint"] = _fingerprint(row)

    keep = sorted({e["fingerprint"] for e in evidence})
    stale = session.execute(
        text(
            "DELETE FROM kg_evidence WHERE page_id = :page AND (version_id <> :version "
            "OR (source = :source AND NOT fingerprint = ANY(:keep))) RETURNING node_id, edge_id"
        ),
        {"page": page.page_id, "version": page.version_id, "source": source, "keep": keep},
    ).all()
    inserted = _insert_evidence(session, _unique(evidence))
    removed_edges, removed_nodes = prune(session, stale)
    return WriteResult(
        len({resolver.current(n) for n in node_ids}),
        len(set(edge_ids.values())),
        inserted,
        removed_edges,
        removed_nodes,
    )


def _upsert_edges(
    session: Session, keys: list[tuple[str, int, int, str]]
) -> dict[tuple[str, int, int, str], int]:
    if not keys:
        return {}
    rows = session.execute(
        text(
            "INSERT INTO kg_edge (type, source_id, target_id, qualifier) "
            "SELECT * FROM unnest(CAST(:t AS text[]), CAST(:s AS bigint[]), "
            "CAST(:d AS bigint[]), CAST(:q AS text[])) "
            "ON CONFLICT (type, source_id, target_id, qualifier) "
            "DO UPDATE SET qualifier = EXCLUDED.qualifier "
            "RETURNING id, type, source_id, target_id, qualifier"
        ),
        {
            "t": [k[0] for k in keys],
            "s": [k[1] for k in keys],
            "d": [k[2] for k in keys],
            "q": [k[3] for k in keys],
        },
    ).all()
    return {(t, s, d, q): edge_id for edge_id, t, s, d, q in rows}


_EVIDENCE_COLUMNS = (
    ("node_id", "bigint"),
    ("edge_id", "bigint"),
    ("version_id", "bigint"),
    ("page_id", "bigint"),
    ("url", "text"),
    ("chunk_id", "bigint"),
    ("field", "text"),
    ("span", "text"),
    ("source", "text"),
    ("extractor", "text"),
    ("fingerprint", "text"),
)
_INSERT_EVIDENCE = text(
    "INSERT INTO kg_evidence ("  # noqa: S608 (column names from the constant above)
    + ", ".join(c for c, _ in _EVIDENCE_COLUMNS)
    + ") SELECT * FROM unnest("
    + ", ".join(f"CAST(:{c} AS {t}[])" for c, t in _EVIDENCE_COLUMNS)
    + ") ON CONFLICT (fingerprint) DO NOTHING RETURNING id"
)


def _insert_evidence(session: Session, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    params = {c: [r[c] for r in rows] for c, _ in _EVIDENCE_COLUMNS}
    return len(session.execute(_INSERT_EVIDENCE, params).all())


def _unique(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for row in rows:
        seen.setdefault(row["fingerprint"], row)
    return list(seen.values())


def _evidence(
    page: Page,
    origin: Origin,
    source: Source,
    extractor: str,
    *,
    node: int | None = None,
    edge: int | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "node_id": node,
        "edge_id": edge,
        "version_id": page.version_id,
        "page_id": page.page_id,
        "url": page.url,
        "chunk_id": origin.chunk_id,
        "field": origin.field,
        "span": origin.span,
        "source": source,
        "extractor": extractor,
    }
    row["fingerprint"] = _fingerprint(row)
    return row


def _fingerprint(row: dict[str, Any]) -> str:
    """What an evidence row says, hashed: the same evidence twice is one row."""
    what = [
        "node" if row["node_id"] is not None else "edge",
        row["node_id"] if row["node_id"] is not None else row["edge_id"],
        row["version_id"],
        row["chunk_id"],
        row["field"],
        row["span"],
        row["source"],
    ]
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()


def prune(session: Session, candidates: Iterable[Sequence[Any]] | None = None) -> tuple[int, int]:
    """Delete edges, then nodes, that no evidence supports.

    With ``candidates`` (the ``(node_id, edge_id)`` of deleted evidence), only
    those are checked; without, the whole graph is.
    """
    if candidates is None:
        edge_filter, node_filter, params = "", "", {}
    else:
        rows = list(candidates)
        edges = sorted({r[1] for r in rows if r[1] is not None})
        nodes = sorted({r[0] for r in rows if r[0] is not None})
        if not edges and not nodes:
            return 0, 0
        edge_filter, node_filter = "e.id = ANY(:edges) AND ", "n.id = ANY(:nodes) AND "
        params = {"edges": edges, "nodes": nodes}
    removed_edges = session.execute(
        text(
            f"DELETE FROM kg_edge e WHERE {edge_filter}NOT EXISTS "  # noqa: S608 (fixed text)
            "(SELECT 1 FROM kg_evidence v WHERE v.edge_id = e.id) RETURNING id"
        ),
        params,
    ).all()
    removed_nodes = session.execute(
        text(
            f"DELETE FROM kg_node n WHERE {node_filter}NOT EXISTS "  # noqa: S608 (fixed text)
            "(SELECT 1 FROM kg_evidence v WHERE v.node_id = n.id) RETURNING id"
        ),
        params,
    ).all()
    return len(removed_edges), len(removed_nodes)


class Resolver:
    """Mentions to node ids, by the identity rules of graph/ontology.md.

    ``prefetch`` looks up every known key in one query; names are written
    as aliases in one statement by ``flush``.
    """

    def __init__(self, session: Session, site_key: str | None) -> None:
        self._session = session
        self._site = site_key
        self._known: dict[tuple[str, str], int] = {}
        self._aliases: dict[tuple[int, str], str] = {}  # (node, alias) -> rule
        self._merged: dict[int, int] = {}  # loser -> winner, for merges made here

    def prefetch(self, mentions: Iterable[Mention]) -> None:
        keys = {(m.type, k) for m in mentions if (k := node_key(m)) is not None}
        if not keys:
            return
        rows = self._session.execute(
            text(
                "SELECT n.id, n.type, n.key FROM kg_node n JOIN unnest(CAST(:t AS text[]), "
                "CAST(:k AS text[])) AS q(type, key) ON n.type = q.type AND n.key = q.key"
            ),
            {"t": [t for t, _ in keys], "k": [k for _, k in keys]},
        ).all()
        self._known.update({(t, k): node_id for node_id, t, k in rows})

    def current(self, node_id: int) -> int:
        while node_id in self._merged:
            node_id = self._merged[node_id]
        return node_id

    def node(self, mention: Mention) -> int | None:
        key = node_key(mention)
        if key is None:
            return None
        node_id = self._known.get((mention.type, key))
        rule = "key"
        if node_id is None:
            node_id = self._existing(mention.type, key)
        if node_id is None and mention.type == "Anime":
            node_id, rule = self._anime_by_rule(key, mention)
        if node_id is None:
            node_id = self._create(mention, key)
            if mention.type == "Anime":
                self._absorb(node_id, key, mention)
        node_id = self.current(node_id)
        self._known[(mention.type, key)] = node_id
        self._alias(node_id, mention.name, rule)
        for alias in mention.aliases:
            self._alias(node_id, alias, "source")
        return node_id

    def flush(self) -> None:
        """Write the collected names as aliases."""
        rows = {(self.current(n), a): r for (n, a), r in self._aliases.items()}
        self._aliases.clear()
        if not rows:
            return
        self._session.execute(
            text(
                "INSERT INTO kg_alias (node_id, alias, normalized, site_key, rule) "
                "SELECT n, a, norm, :s, r FROM unnest(CAST(:n AS bigint[]), CAST(:a AS text[]), "
                "CAST(:norm AS text[]), CAST(:r AS text[])) AS q(n, a, norm, r) "
                "ON CONFLICT (node_id, alias) DO NOTHING"
            ),
            {
                "n": [n for n, _ in rows],
                "a": [a for _, a in rows],
                "norm": [normalize(split_title(a)[0]) for _, a in rows],
                "r": list(rows.values()),
                "s": self._site,
            },
        )

    def _existing(self, type_: str, key: str) -> int | None:
        return self._session.execute(
            text("SELECT id FROM kg_node WHERE type = :t AND key = :k"), {"t": type_, "k": key}
        ).scalar_one_or_none()

    def _dated(self, title: str) -> list[tuple[int, str | None]]:
        """Anime nodes of this normalized title that have a year, with their format."""
        rows = self._session.execute(
            text(
                "SELECT id, properties->>'format' FROM kg_node WHERE type = 'Anime' "
                "AND key LIKE :prefix AND key NOT LIKE :yearless"
            ),
            {"prefix": _like_prefix(title) + "|%", "yearless": _like_prefix(title) + "|?%"},
        ).all()
        return [(node_id, fmt) for node_id, fmt in rows]

    def _anime_by_rule(self, key: str, mention: Mention) -> tuple[int | None, str]:
        """An Anime not found by key: by its title without a year, or by another name."""
        title, year, fmt = key_parts(key)
        fmt = fmt or _format_of(mention)
        if year is None:
            # "Sequel to Dragon Ball": the one Dragon Ball with a year, if only one.
            dated = [i for i, f in self._dated(title) if formats_compatible(fmt, f)]
            if len(dated) == 1:
                return dated[0], "yearless"
            found = self._by_alias(title, None, fmt)
            return (found, "alias") if found is not None else (None, "key")
        # Another name the same year: an ANN alternative title, for example. The
        # format must agree: ANN gives the film "Dragon Ball Z: Dead Zone" the
        # other title "Dragon Ball Z", the name of the TV series of the same year.
        found = self._by_alias(title, year, fmt)
        return (found, "alias") if found is not None else (None, "key")

    def _by_alias(self, title: str, year: int | None, fmt: str | None) -> int | None:
        """The one dated Anime with this name among its aliases (and this year), if one."""
        rows = self._session.execute(
            text(
                "SELECT DISTINCT n.id, n.key, n.properties->>'format' FROM kg_alias a "
                "JOIN kg_node n ON n.id = a.node_id WHERE n.type = 'Anime' "
                "AND a.normalized = :title AND n.key NOT LIKE '%|?%'"
            ),
            {"title": title},
        ).all()
        found = {
            node_id
            for node_id, key, node_format in rows
            if (year is None or key_parts(key)[1] == year) and formats_compatible(fmt, node_format)
        }
        return found.pop() if len(found) == 1 else None

    def _absorb(self, node_id: int, key: str, mention: Mention) -> None:
        """Nodes made earlier that the identity rules now say are this new one."""
        title, year, fmt = key_parts(key)
        if year is None:
            return
        fmt = fmt or _format_of(mention)
        # Year-less mentions of this title made before any dated node existed.
        losers = self._session.execute(
            text("SELECT id, key FROM kg_node WHERE type = 'Anime' AND key LIKE :yearless"),
            {"yearless": _like_prefix(title) + "|?%"},
        ).all()
        for loser, loser_key in losers:
            loser_format = key_parts(loser_key)[2]
            dated = [i for i, f in self._dated(title) if formats_compatible(loser_format, f)]
            if dated == [node_id]:  # the year-less name cannot mean another work
                self._merge(loser, node_id, "yearless")
        # The same work, made earlier under a title this one gives as another name.
        for alias in mention.aliases:
            other_title = normalize(split_title(alias)[0])
            if not other_title or other_title == title:
                continue
            other = self._existing("Anime", f"{other_title}|{year}")
            if other is not None and other != node_id:
                other_format = self._session.execute(
                    text("SELECT properties->>'format' FROM kg_node WHERE id = :i"), {"i": other}
                ).scalar_one()
                if formats_compatible(fmt, other_format):
                    self._merge(other, node_id, "alias")

    def _merge(self, loser: int, winner: int, rule: str) -> None:
        self.flush()  # the loser's names from this write move with it
        merge_nodes(self._session, loser, winner, rule)
        self._merged[loser] = winner
        for known, node_id in list(self._known.items()):
            if node_id == loser:
                self._known[known] = winner

    def _create(self, mention: Mention, key: str) -> int:
        properties: dict[str, Any] = {}
        if mention.year:
            properties["year"] = mention.year
        if mention.format:
            properties["format"] = mention.format
        name = display_name(mention)
        if mention.type == "Anime":
            name = split_title(name)[0] or name
        node_id: int = self._session.execute(
            text(
                "INSERT INTO kg_node (type, key, name, properties) VALUES (:t, :k, :n, "
                "CAST(:p AS jsonb)) ON CONFLICT (type, key) DO UPDATE SET properties = "
                "EXCLUDED.properties || kg_node.properties RETURNING id"
            ),
            {"t": mention.type, "k": key, "n": name, "p": json.dumps(properties)},
        ).scalar_one()
        return node_id

    def _alias(self, node_id: int, alias: str, rule: str) -> None:
        alias = " ".join(alias.split())
        if alias:
            self._aliases.setdefault((node_id, alias), rule)


def _format_of(mention: Mention) -> str | None:
    return mention.format or split_title(mention.name)[1]


def _like_prefix(title: str) -> str:
    return title.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def merge_nodes(session: Session, loser: int, winner: int, rule: str) -> None:
    """Move everything of ``loser`` to ``winner`` and delete ``loser``.

    Its names stay as aliases of the winner, marked with the rule that merged them.
    """
    if loser == winner:
        return
    session.execute(
        text(
            "INSERT INTO kg_alias (node_id, alias, normalized, site_key, rule) "
            "SELECT :w, alias, normalized, site_key, :r FROM kg_alias WHERE node_id = :l "
            "ON CONFLICT (node_id, alias) DO NOTHING"
        ),
        {"w": winner, "l": loser, "r": rule},
    )
    session.execute(
        text("UPDATE kg_evidence SET node_id = :w WHERE node_id = :l"), {"w": winner, "l": loser}
    )
    for end, other in (("source_id", "target_id"), ("target_id", "source_id")):
        moved = session.execute(
            text(
                f"SELECT id, type, {other}, qualifier FROM kg_edge WHERE {end} = :l "  # noqa: S608
                f"AND {other} <> :w"
            ),
            {"l": loser, "w": winner},
        ).all()
        for edge_id, type_, other_id, qualifier in moved:
            new_id = session.execute(
                text(
                    f"INSERT INTO kg_edge (type, {end}, {other}, qualifier) VALUES "  # noqa: S608
                    "(:t, :w, :o, :q) ON CONFLICT (type, source_id, target_id, qualifier) "
                    "DO UPDATE SET qualifier = EXCLUDED.qualifier RETURNING id"
                ),
                {"t": type_, "w": winner, "o": other_id, "q": qualifier},
            ).scalar_one()
            session.execute(
                text("UPDATE kg_evidence SET edge_id = :n WHERE edge_id = :e"),
                {"n": new_id, "e": edge_id},
            )
    session.execute(text("DELETE FROM kg_node WHERE id = :l"), {"l": loser})
