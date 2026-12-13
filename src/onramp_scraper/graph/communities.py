"""Graph communities and global search (C4): answers about a whole franchise
or the whole collection, which no single page holds.

1. ``detect``: Louvain (networkx) over the work and people edges, weighted by
   how much each says two nodes belong together (a sequel or a franchise more
   than one staff credit). Resolution 2 keeps the four franchises apart: at 1,
   One Piece and Dragon Ball share Toei's staff and fall into one community.
   Genre, season and link edges are left out: they join everything to everything.
2. ``community_facts``: what SQL can say about a community, without a model:
   its size by type, its franchises, its most connected works, studios,
   creators, staff and their roles, and the sequels inside it.
3. ``write_report``: the ``summarize`` model turns those facts into a title, a
   summary and findings (``prompts/summarize_community.md``), and the report
   is embedded. A rebuild keeps every report whose facts did not change.
4. ``ask_global``: the reports closest to the question become the sources of
   the usual cited answer (``answer_from_sources``), each cited as the page of
   its community's central work. Below the distance threshold it refuses.
"""

import hashlib
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import networkx as nx
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.prompts import load
from onramp_scraper.rag.answer import Answer, answer_from_sources, refuse_too_far, too_far
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import Retrieved, vector_literal
from onramp_scraper.rag.trace import Trace
from onramp_scraper.storage.models import KgCommunity, KgCommunityMember

EDGE_WEIGHTS = {"RELATED_TO": 3.0, "PART_OF": 3.0, "CREATED": 2.0, "WORKED_ON": 1.0,
                "PRODUCED_BY": 1.0}  # fmt: skip
RESOLUTION = 2.0
SEED = 7  # Louvain is randomised: a fixed seed gives the same communities every run
MIN_MEMBERS = 8  # smaller groups are kept out: a film and its three staff say little
REPORT_MIN_SIZE = 20  # communities worth a report
FACTS_TOKENS = 1500  # the facts given to the summarize model, at most
CONTEXT_TOKENS = 4500  # reports given to the answer model (Groq's 8,000-token requests)
WORKS, STAFF, LINKS = 15, 12, 15  # lines of each kind in the facts


@dataclass(frozen=True)
class Rebuilt:
    communities: int
    members: int
    reused: int  # reports kept because the facts did not change


class CommunityReport(BaseModel):
    """What the summarize model must return."""

    title: str = Field(description="A short name for the group, at most 10 words")
    summary: str = Field(description="3 to 5 sentences: what the group is, from the facts only")
    findings: list[str] = Field(description="3 to 6 short, specific statements from the facts")


# ------------------------------------------------------------------ detection


def detect(edges: Iterable[tuple[int, int, str]], resolution: float = RESOLUTION) -> list[set[int]]:
    """Communities of the weighted graph, largest first (ties: smallest node id)."""
    graph: nx.Graph[int] = nx.Graph()
    for source, target, type_ in edges:
        weight = EDGE_WEIGHTS.get(type_)
        if weight is None or source == target:
            continue
        if graph.has_edge(source, target):
            graph[source][target]["weight"] += weight
        else:
            graph.add_edge(source, target, weight=weight)
    if graph.number_of_edges() == 0:
        return []
    found = nx.community.louvain_communities(
        graph, weight="weight", resolution=resolution, seed=SEED
    )
    return sorted((set(c) for c in found), key=lambda c: (-len(c), min(c)))


def load_edges(session: Session) -> list[tuple[int, int, str]]:
    rows = session.execute(
        text("SELECT source_id, target_id, type FROM kg_edge WHERE type = ANY(:types) ORDER BY id"),
        {"types": list(EDGE_WEIGHTS)},
    )
    return [(int(s), int(t), str(ty)) for s, t, ty in rows]


# ------------------------------------------------------------------ facts


def _year(node: dict[str, Any]) -> int | None:
    rest = str(node["key"]).rsplit("|", 1)[-1] if node["type"] == "Anime" else ""
    return int(rest) if rest.isdigit() else None


def _named(node: dict[str, Any]) -> str:
    year = _year(node)
    return f"{node['name']} ({year})" if year else str(node["name"])


def community_facts(session: Session, members: set[int]) -> tuple[str, int | None, int | None]:
    """The community's facts as text, its central node and that node's page."""
    ids = sorted(members)
    nodes = {
        row.id: {"type": row.type, "key": row.key, "name": row.name}
        for row in session.execute(
            text("SELECT id, type, key, name FROM kg_node WHERE id = ANY(:ids)"), {"ids": ids}
        )
    }
    edges = session.execute(
        text(
            "SELECT type, source_id, target_id, qualifier FROM kg_edge "
            "WHERE source_id = ANY(:ids) AND target_id = ANY(:ids) AND type = ANY(:types) "
            "ORDER BY id"
        ),
        {"ids": ids, "types": list(EDGE_WEIGHTS)},
    ).all()
    degree: defaultdict[int, float] = defaultdict(float)
    for type_, source, target, _ in edges:
        degree[source] += EDGE_WEIGHTS[type_]
        degree[target] += EDGE_WEIGHTS[type_]

    def ranked(type_: str) -> list[int]:
        return sorted(
            (n for n in nodes if nodes[n]["type"] == type_), key=lambda n: (-degree[n], n)
        )

    works, franchises = ranked("Anime"), ranked("Franchise")
    anyone = sorted(nodes, key=lambda n: (-degree[n], n))
    central: int | None = (franchises or works or anyone or [None])[0]
    by_type = Counter(node["type"] for node in nodes.values())
    lines = [
        f"Size: {len(nodes)} nodes ("
        + ", ".join(f"{n} {t}" for t, n in by_type.most_common())
        + f"), {len(edges)} edges inside the group."
    ]
    years = sorted(y for n in works if (y := _year(nodes[n])) is not None)
    if years:
        lines.append(f"Years of the works: {years[0]} to {years[-1]}.")
    if franchises:
        lines.append("Franchises: " + "; ".join(nodes[n]["name"] for n in franchises) + ".")
    if works:
        lines.append(f"Most connected works ({len(works)} in all): "
                     + "; ".join(_named(nodes[n]) for n in works[:WORKS]) + ".")  # fmt: skip
    studios: Counter[int] = Counter()
    created: list[str] = []
    roles: dict[int, Counter[str]] = defaultdict(Counter)
    credits: Counter[int] = Counter()
    related: list[str] = []
    for type_, source, target, qualifier in edges:
        if type_ == "PRODUCED_BY":
            studios[target] += 1
        elif type_ == "CREATED":
            created.append(f"{nodes[source]['name']} created {_named(nodes[target])}")
        elif type_ == "WORKED_ON":
            credits[source] += 1
            roles[source][qualifier or "staff"] += 1
        elif type_ == "RELATED_TO" and len(related) < LINKS:
            kind = (qualifier or "other").replace("_", "-")
            link = "is related to" if kind == "other" else f"is a {kind} of"
            related.append(f"{_named(nodes[target])} {link} {_named(nodes[source])}")
    if studios:
        lines.append("Studios (works produced in the group): " + "; ".join(
            f"{nodes[s]['name']} ({n})" for s, n in studios.most_common(8)) + ".")  # fmt: skip
    if created:
        lines.append("Creators: " + "; ".join(created[:10]) + ".")
    if credits:
        staff = []
        for person, n in credits.most_common(STAFF):
            top_roles = ", ".join(r for r, _ in roles[person].most_common(3))
            staff.append(f"{nodes[person]['name']} ({n} credits: {top_roles})")
        lines.append(f"Staff with the most credits ({len(credits)} people in all): "
                     + "; ".join(staff) + ".")  # fmt: skip
    if related:
        lines.append("Related works: " + "; ".join(related) + ".")
    facts = _fit("\n".join(lines), FACTS_TOKENS)
    page_id = _page_of(session, central) if central is not None else None
    return facts, central, page_id


def _fit(facts: str, budget: int) -> str:
    """Cut the facts to ``budget`` tokens, at a "; " so no name is cut in half."""
    while count_tokens(facts) > budget and "; " in facts:
        facts = facts.rsplit("; ", 1)[0] + "."
    return facts


def _page_of(session: Session, node_id: int) -> int | None:
    """The page that gives the node's facts: its own evidence first, then an edge's."""
    page = session.scalar(
        text("SELECT page_id FROM kg_evidence WHERE node_id = :n ORDER BY id LIMIT 1"),
        {"n": node_id},
    )
    if page is None:
        page = session.scalar(
            text(
                "SELECT ev.page_id FROM kg_edge e JOIN kg_evidence ev ON ev.edge_id = e.id "
                "WHERE e.source_id = :n OR e.target_id = :n ORDER BY ev.id LIMIT 1"
            ),
            {"n": node_id},
        )
    return int(page) if page is not None else None


def facts_hash(facts: str) -> str:
    return hashlib.sha256(facts.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ rebuild


def rebuild(
    session: Session, *, resolution: float = RESOLUTION, min_members: int = MIN_MEMBERS
) -> Rebuilt:
    """Detect the communities again and replace the table, keeping unchanged reports."""
    found = [c for c in detect(load_edges(session), resolution) if len(c) >= min_members]
    kept_reports = {
        row.facts_hash: row
        for row in session.scalars(select(KgCommunity).where(KgCommunity.summary.is_not(None)))
    }
    reports = {
        h: (r.title, r.summary, list(r.findings), r.model, r.embedding)
        for h, r in kept_reports.items()
    }
    session.execute(delete(KgCommunity))
    reused = members = 0
    for rank, nodes in enumerate(found, start=1):
        facts, central, page_id = community_facts(session, nodes)
        digest = facts_hash(facts)
        row = KgCommunity(rank=rank, size=len(nodes), central_node_id=central, page_id=page_id,
                          facts=facts, facts_hash=digest)  # fmt: skip
        if digest in reports:
            row.title, row.summary, row.findings, row.model, row.embedding = reports[digest]
            reused += 1
        session.add(row)
        session.flush()
        session.execute(
            insert(KgCommunityMember), [{"community_id": row.id, "node_id": n} for n in nodes]
        )
        members += len(nodes)
    return Rebuilt(communities=len(found), members=members, reused=reused)


def missing_reports(session: Session, limit: int, min_size: int = REPORT_MIN_SIZE) -> list[int]:
    """Communities big enough for a report that have none, largest first."""
    return list(
        session.scalars(
            select(KgCommunity.id)
            .where(KgCommunity.summary.is_(None), KgCommunity.size >= min_size)
            .order_by(KgCommunity.rank)
            .limit(limit)
        )
    )


def report_text(title: str, summary: str, findings: list[str]) -> str:
    return "\n".join([title, summary, *(f"- {f}" for f in findings)])


def write_report(session: Session, models: ModelClient, community_id: int) -> KgCommunity:
    """Ask the summarize model for the community's report, embed it and store it."""
    row = session.get_one(KgCommunity, community_id)
    prompt = load("summarize_community").format(facts=row.facts)
    report = models.complete_json(
        "summarize", [{"role": "user", "content": prompt}], CommunityReport,
        purpose="summarize:community", max_tokens=2000,
    )  # fmt: skip
    findings = [f.strip() for f in report.findings if f.strip()][:6]
    row.title, row.summary, row.findings = report.title.strip(), report.summary.strip(), findings
    row.model = models.model_for("summarize")
    row.embedding = models.embed(
        [report_text(row.title, row.summary, findings)], purpose="embed:community"
    )[0]
    session.flush()
    return row


# ------------------------------------------------------------------ global search

_REPORTS = text(
    "SELECT c.id, c.rank, c.size, c.title, c.summary, c.findings, c.page_id, "
    "p.url, p.site_key, p.current_version, "
    "1 - (c.embedding <=> CAST(:vector AS vector)) AS similarity "
    "FROM kg_community c LEFT JOIN pages p ON p.id = c.page_id "
    "WHERE c.embedding IS NOT NULL "
    "ORDER BY c.embedding <=> CAST(:vector AS vector), c.id LIMIT :limit"
)


def report_source(row: Any) -> Retrieved:
    heading = (str(row.title), "Community report")
    findings = "\n".join(f"- {f}" for f in row.findings)
    body = f"{row.summary}\nFindings:\n{findings}\n(A community of {row.size} nodes in the graph.)"
    return Retrieved(
        chunk_id=0, page_id=row.page_id or 0, version=row.current_version or 0,
        url=row.url or "", site_key=row.site_key or "graph", title=str(row.title),
        heading_path=heading, text=" > ".join(heading) + "\n" + body,
        fused_score=float(row.similarity), vector_score=float(row.similarity),
    )  # fmt: skip


def ask_global(
    session: Session,
    models: ModelClient,
    question: str,
    *,
    top_k: int = 8,
    min_similarity: float | None = None,
    trace: Trace | None = None,
) -> Answer:
    """Answer from the community reports closest to the question."""
    started = time.monotonic()
    trace = trace or Trace()
    vector = models.embed_query(question)
    trace.step("embed", "Turned the question into a vector",
               dimensions=len(vector), model=models.embedding_model)  # fmt: skip
    rows = session.execute(_REPORTS, {"vector": vector_literal(vector), "limit": top_k}).all()
    total = session.scalar(text("SELECT count(*) FROM kg_community WHERE embedding IS NOT NULL"))
    best = round(float(rows[0].similarity), 4) if rows else None
    close = [r for r in rows if min_similarity is None or r.similarity >= min_similarity]
    stats = {"best_similarity": best, "threshold": min_similarity,
             "below_threshold": len(rows) - len(close)}  # fmt: skip
    sources: list[Retrieved] = []
    used = 0
    for row in close:
        source = report_source(row)
        cost = count_tokens(source.text)
        if used + cost > CONTEXT_TOKENS:
            break
        sources.append(source)
        used += cost
    trace.step(
        "communities", f"Ranked {total} community reports and kept {len(sources)}",
        reports=total, kept=len(sources), tokens=used,
        top=[{"title": s.title, "similarity": round(s.fused_score, 4)} for s in sources],
        **stats,
    )  # fmt: skip
    if too_far(stats):
        return refuse_too_far(models, question, sources, stats, started=started, trace=trace)
    return answer_from_sources(models, question, sources, started=started, trace=trace)
