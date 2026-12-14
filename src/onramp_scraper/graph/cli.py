"""Build and inspect the knowledge graph.

    docker compose exec worker python -m onramp_scraper.graph.cli build [--site ann]
    docker compose exec worker python -m onramp_scraper.graph.cli resolve
    docker compose exec worker python -m onramp_scraper.graph.cli merges [--rule looser-title]
    docker compose exec worker python -m onramp_scraper.graph.cli status
    docker compose exec worker python -m onramp_scraper.graph.cli extract --url URL [--url ...]
    docker compose exec worker python -m onramp_scraper.graph.cli embed
    docker compose exec worker python -m onramp_scraper.graph.cli walk "question" [--depth 2]
    docker compose exec worker python -m onramp_scraper.graph.cli links [--drop]
    docker compose exec worker python -m onramp_scraper.graph.cli communities [--reports 40]

``build`` writes the selector facts (no LLM) of every current version, in
this process; running it again changes nothing. ``resolve`` applies the
looser identity rules (graph/resolve.py); ``merges`` lists the names that
were merged into another node, with the rule, for checking by hand.
``extract`` runs the whole graph step of an indexing job (selector facts,
then the LLM on the chunks that carry relations) for the current version of
the given pages, here and now; a second run makes no model call (the cache).
``embed`` gives every node without one an embedding of its name (for
finding a question's entities); ``walk`` prints the subgraph a question gets.
``links`` adds the link-table edges (G9, graph/links.py); ``--drop`` removes them.
``communities`` finds the graph's communities again and writes the reports of
the largest ones that have none (C4, graph/communities.py); a report whose
facts did not change is kept, so a second run makes no model call.
"""

import argparse
import sys
import time

from sqlalchemy import select, text
from sqlalchemy.orm import (
    Session,
    sessionmaker,
)

from onramp_scraper.graph.build import build_selector_facts
from onramp_scraper.storage.db import get_engine
from onramp_scraper.storage.models import DocumentVersion, Page


def current_versions(session: Session, sites: list[str] | None) -> list[int]:
    query = (
        select(DocumentVersion.id)
        .join(
            Page,
            (Page.id == DocumentVersion.page_id)
            & (Page.current_version == DocumentVersion.version),
        )
        .where(Page.status == "active")
        .order_by(DocumentVersion.id)
    )
    if sites:
        query = query.where(Page.site_key.in_(sites))
    return list(session.scalars(query))


def build(sites: list[str] | None) -> int:
    sessions = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with sessions() as session:
        todo = current_versions(session, sites)
    started = time.monotonic()
    added = 0
    for i, version_id in enumerate(todo, 1):
        result = build_selector_facts(sessions, version_id)
        added += result.evidence if result else 0
        if i % 100 == 0:
            print(f"{i}/{len(todo)} versions, {added} new evidence rows", flush=True)
    print(f"{len(todo)} versions in {time.monotonic() - started:.0f}s, {added} new evidence rows")
    print_status()
    return 0


def resolve_all() -> int:
    from collections import Counter

    from onramp_scraper.graph.resolve import resolve

    with sessionmaker(bind=get_engine()).begin() as session:
        merges = resolve(session)
    counts = Counter(m.rule for m in merges)
    print(f"{len(merges)} merges: " + ", ".join(f"{r} {n}" for r, n in sorted(counts.items())))
    return 0


def print_merges(rule: str | None, limit: int) -> int:
    with sessionmaker(bind=get_engine())() as session:
        rows = session.execute(
            text(
                "SELECT a.rule, n.type, n.name, n.key, a.alias, a.site_key FROM kg_alias a "
                "JOIN kg_node n ON n.id = a.node_id WHERE a.rule NOT IN ('key', 'source') "
                "AND (CAST(:rule AS text) IS NULL OR a.rule = :rule) ORDER BY a.rule, n.name "
                "LIMIT :limit"
            ),
            {"rule": rule, "limit": limit},
        ).all()
    for rule_, type_, name, key, alias, site in rows:
        print(f"{rule_:15} {type_:8} {name!r} ({key}) <- {alias!r} [{site}]")
    return 0


def extract(urls: list[str]) -> int:
    from onramp_scraper.ai.errors import ModelError
    from onramp_scraper.ai.factory import build_client
    from onramp_scraper.config import Settings
    from onramp_scraper.graph.jobs import GraphSettings, graph_version

    settings = Settings()
    engine = get_engine()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    models = build_client(settings, engine=engine)
    graph = GraphSettings(settings.graph_chunk_setting, tuple(settings.graph_llm_sites))
    for url in urls:
        with sessions() as session:
            version_id = session.scalar(
                select(DocumentVersion.id)
                .join(Page, (Page.id == DocumentVersion.page_id)
                      & (Page.current_version == DocumentVersion.version))
                .where(Page.url == url)
            )  # fmt: skip
        if version_id is None:
            print(f"{url}: no current version")
            continue
        try:
            r = graph_version(sessions, models, graph, version_id)
        except ModelError as exc:  # a daily quota, for example: what was done is kept
            print(f"{url}: stopped, the model failed: {str(exc)[:300]}")
            return 1
        print(
            f"{url}: {r.selector_evidence} selector evidence, {r.llm_chunks} chunks for the "
            f"LLM, {r.llm_calls} calls, {r.llm_evidence} LLM evidence, {r.rejected} rejected",
            flush=True,
        )
    return 0


def embed(batch: int = 256) -> int:
    from onramp_scraper.ai.factory import build_client
    from onramp_scraper.config import Settings
    from onramp_scraper.rag.retrieval import vector_literal

    models = build_client(Settings())
    sessions = sessionmaker(bind=get_engine())
    done = 0
    while True:
        with sessions.begin() as session:
            rows = session.execute(
                text("SELECT id, name FROM kg_node WHERE embedding IS NULL ORDER BY id LIMIT :n"),
                {"n": batch},
            ).all()
            if not rows:
                break
            vectors = models.embed([name for _, name in rows], purpose="embed:graph-node")
            session.execute(
                text("UPDATE kg_node SET embedding = CAST(:v AS vector) WHERE id = :i"),
                [{"i": i, "v": vector_literal(v)} for (i, _), v in zip(rows, vectors, strict=True)],
            )
        done += len(rows)
        print(f"{done} node names embedded", flush=True)
    return 0


def walk(question: str, depth: int, with_links: bool = False) -> int:
    from onramp_scraper.ai.factory import build_client
    from onramp_scraper.config import Settings
    from onramp_scraper.graph.retrieval import fact_line, subgraph

    models = build_client(Settings())
    with sessionmaker(bind=get_engine())() as session:
        vector = models.embed_query(question)
        graph = subgraph(session, question, vector, depth=depth, links=with_links)
    print("entities: " + ", ".join(f"{e.name} [{e.type} {e.id}] <- {e.matched!r}"
                                   for e in graph.entities))  # fmt: skip
    print(f"edge types: {', '.join(graph.edge_types)}; roles: {', '.join(graph.roles) or '-'}")
    for edge in graph.edges:
        print(f"  {edge.depth} {fact_line(edge, graph.nodes)}")
    print(f"{len(graph.edges)} edges, {len(graph.nodes)} nodes")
    return 0


def links(drop: bool) -> int:
    from onramp_scraper.graph.links import build_link_edges, drop_link_edges

    with sessionmaker(bind=get_engine()).begin() as session:
        if drop:
            print(f"{drop_link_edges(session)} link edges removed")
        else:
            r = build_link_edges(session)
            print(f"{r.edges} link edges added, {r.evidence} evidence rows, {r.pruned} pruned")
    return 0


def communities(reports: int, detect: bool) -> int:
    from onramp_scraper.ai.errors import ModelError, ModelRateLimited
    from onramp_scraper.ai.factory import build_client
    from onramp_scraper.config import Settings
    from onramp_scraper.graph.communities import missing_reports, rebuild, write_report

    engine = get_engine()
    sessions = sessionmaker(bind=engine)
    if detect:
        started = time.monotonic()
        with sessions.begin() as session:
            r = rebuild(session)
        print(f"{r.communities} communities, {r.members} nodes in them, {r.reused} reports kept "
              f"({time.monotonic() - started:.0f}s)", flush=True)  # fmt: skip
    with sessions() as session:
        todo = missing_reports(session, reports)
    models = build_client(Settings(), engine=engine)
    for i, community_id in enumerate(todo, 1):
        for attempt in range(6):
            try:
                with sessions.begin() as session:
                    row = write_report(session, models, community_id)
                    print(f"{i}/{len(todo)} [{row.size}] {row.title}", flush=True)
                break
            except ModelRateLimited as exc:  # a minute's tokens: wait; the day's: stop
                wait = exc.retry_after or 20.0
                if wait > 300 or attempt == 5:
                    print(f"stopped, the model's quota is spent: {str(exc)[:200]}")
                    return 1
                time.sleep(wait + 1)
            except ModelError as exc:
                print(f"community {community_id}: no report, {str(exc)[:200]}", flush=True)
                break
    return 0


def community_counts() -> tuple[int, int]:
    with sessionmaker(bind=get_engine())() as session:
        row = session.execute(text("SELECT count(*), count(summary) FROM kg_community")).one()
    return int(row[0]), int(row[1])


def print_status() -> None:
    with sessionmaker(bind=get_engine())() as session:
        nodes = session.execute(
            text("SELECT type, count(*) FROM kg_node GROUP BY 1 ORDER BY 1")
        ).all()
        edges = session.execute(
            text("SELECT type, count(*) FROM kg_edge GROUP BY 1 ORDER BY 1")
        ).all()
        evidence = session.execute(
            text("SELECT source, count(*) FROM kg_evidence GROUP BY 1 ORDER BY 1")
        ).all()
        rejected = session.scalar(text("SELECT count(*) FROM kg_rejections"))
    print("nodes:    " + ", ".join(f"{t} {n}" for t, n in nodes))
    print("edges:    " + ", ".join(f"{t} {n}" for t, n in edges))
    print("evidence: " + ", ".join(f"{s} {n}" for s, n in evidence))
    print(f"rejected LLM output: {rejected}")
    groups, reported = community_counts()
    print(f"communities: {groups}, {reported} with a report")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("build", help="write the selector facts of every current version")
    run.add_argument("--site", action="append", help="only this site (repeatable)")
    commands.add_parser("resolve", help="apply the looser identity rules")
    merges = commands.add_parser("merges", help="list merged names, for checking by hand")
    merges.add_argument("--rule", default=None)
    merges.add_argument("--limit", type=int, default=200)
    commands.add_parser("status", help="nodes, edges and evidence by type")
    run_llm = commands.add_parser("extract", help="the graph step (LLM included) for some pages")
    run_llm.add_argument("--url", action="append", required=True, help="a page URL (repeatable)")
    commands.add_parser("embed", help="embed the names of nodes that have no embedding")
    walk_ = commands.add_parser("walk", help="print the subgraph a question gets")
    walk_.add_argument("question")
    walk_.add_argument("--depth", type=int, default=2)
    walk_.add_argument("--links", action="store_true", help="also walk link edges")
    links_ = commands.add_parser("links", help="add the link-table edges (G9)")
    links_.add_argument("--drop", action="store_true", help="remove them instead")
    groups = commands.add_parser("communities", help="find communities, write their reports")
    groups.add_argument("--reports", type=int, default=40, help="reports to write, at most")
    groups.add_argument("--reports-only", action="store_true", help="do not detect again")
    args = parser.parse_args(argv)
    if args.command == "communities":
        return communities(args.reports, not args.reports_only)
    if args.command == "links":
        return links(args.drop)
    if args.command == "extract":
        return extract(args.url)
    if args.command == "embed":
        return embed()
    if args.command == "walk":
        return walk(args.question, args.depth, args.links)
    if args.command == "build":
        return build(args.site)
    if args.command == "resolve":
        return resolve_all()
    if args.command == "merges":
        return print_merges(args.rule, args.limit)
    print_status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
