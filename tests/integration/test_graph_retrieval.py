"""G7: the recursive walk, entity finding, graph-mode /ask and the graph routes.

The graph, written through ``write_facts`` from one hand-made page:

    Alpha -sequel-> Beta -sequel-> Gamma -sequel-> Delta -other-> Alpha  (a cycle)
    Alpha -PRODUCED_BY-> Studio Hub <-PRODUCED_BY- Outsider  (a hub: not walked through)
    Pat Lee -WORKED_ON(Director)-> Beta, Pat Lee -WORKED_ON(Director)-> Epsilon
    Sam Woo -WORKED_ON(Music)-> Beta
"""

import json
import re
from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.chat import Message
from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.api.deps import get_query_runner
from onramp_scraper.graph.ontology import Extraction, Fact, Mention, Origin
from onramp_scraper.graph.retrieval import ask_graph, find_entities, traverse
from onramp_scraper.graph.store import Page, write_facts
from onramp_scraper.rag.service import LocalQueryRunner
from onramp_scraper.rag.trace import MemoryList
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from tests.integration.conftest import VIEWER, login

pytestmark = pytest.mark.integration

URL = "https://example.test/graph"


def anime(name: str, year: int) -> Mention:
    return Mention("Anime", name, year=year, format="tv")


ALPHA, BETA, GAMMA = anime("Alpha", 2000), anime("Beta", 2001), anime("Gamma", 2002)
DELTA, EPSILON, OUTSIDER = anime("Delta", 2003), anime("Epsilon", 2005), anime("Outsider", 2004)
HUB = Mention("Studio", "Studio Hub")
PAT, SAM = Mention("Person", "Pat Lee"), Mention("Person", "Sam Woo")


def _fact(type_: str, source: Mention, target: Mention, qualifier: str = "") -> Fact:
    span = f"{source.name} {type_} {target.name} {qualifier}".strip()
    return Fact(type_, source, target, Origin(span, field="test"), qualifier)  # type: ignore[arg-type]


@pytest.fixture
def graph(sessions: sessionmaker[Session]) -> dict[str, int]:
    with sessions.begin() as session:
        page_id = session.execute(
            text("INSERT INTO pages (site_key, url) VALUES ('ann', :u) RETURNING id"), {"u": URL}
        ).scalar_one()
        version_id = session.execute(
            text(
                "INSERT INTO document_versions (page_id, version, content_hash, title, blocks, "
                "fields, crawled_at) VALUES (:p, 1, :h, 'Graph page', '[]', '{}', now()) "
                "RETURNING id"
            ),
            {"p": page_id, "h": "g" * 64},
        ).scalar_one()
        session.execute(text("UPDATE pages SET current_version = 1 WHERE id = :p"), {"p": page_id})
        facts = Extraction()
        for fact in [
            _fact("RELATED_TO", ALPHA, BETA, "sequel"),
            _fact("RELATED_TO", BETA, GAMMA, "sequel"),
            _fact("RELATED_TO", GAMMA, DELTA, "sequel"),
            _fact("RELATED_TO", DELTA, ALPHA, "other"),
            _fact("PRODUCED_BY", ALPHA, HUB),
            _fact("PRODUCED_BY", OUTSIDER, HUB),
            _fact("WORKED_ON", PAT, BETA, "Director"),
            _fact("WORKED_ON", PAT, EPSILON, "Director"),
            _fact("WORKED_ON", SAM, BETA, "Music"),
        ]:
            facts.add(fact)
        write_facts(
            session, Page(version_id, page_id, URL, "ann"), facts,
            source="selector", extractor="selector",
        )  # fmt: skip
    with sessions() as session:
        rows = session.execute(text("SELECT name, id FROM kg_node")).all()
    return {name: node_id for name, node_id in rows}


def _names(edges: Sequence[object], ids: dict[str, int]) -> set[tuple[str, str]]:
    by_id = {v: k for k, v in ids.items()}
    return {(by_id[e.source], by_id[e.target]) for e in edges}  # type: ignore[attr-defined]


def test_the_walk_stops_at_the_depth_limit(
    sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    with sessions() as session:
        one = traverse(session, [graph["Alpha"]], depth=1)
        two = traverse(session, [graph["Alpha"]], depth=2)
    assert _names(one, graph) == {
        ("Alpha", "Beta"), ("Delta", "Alpha"), ("Alpha", "Studio Hub")
    }  # fmt: skip
    assert {e.depth for e in one} == {1}
    assert ("Beta", "Gamma") in _names(two, graph) and ("Gamma", "Delta") in _names(two, graph)
    assert ("Pat Lee", "Epsilon") not in _names(two, graph)  # three hops away
    assert ("Outsider", "Studio Hub") not in _names(two, graph)  # not through a hub


def test_the_walk_never_loops_on_a_cycle(
    sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    with sessions() as session:
        edges = traverse(session, [graph["Alpha"]], depth=3, types=["RELATED_TO"])
    assert len(edges) == len({e.id for e in edges}) == 4  # each edge of the cycle once
    by_pair = {(e.source, e.target): e.depth for e in edges}
    assert by_pair[(graph["Gamma"], graph["Delta"])] == 2  # reached from Delta's side first


def test_roles_narrow_worked_on(sessions: sessionmaker[Session], graph: dict[str, int]) -> None:
    with sessions() as session:
        edges = traverse(session, [graph["Beta"]], depth=2, types=["WORKED_ON"], roles=["director"])
    assert _names(edges, graph) == {("Pat Lee", "Beta"), ("Pat Lee", "Epsilon")}


def test_entities_are_found_by_their_longest_name(
    sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    with sessions() as session:
        found = find_entities(session, "Who directed the sequel of Alpha, and Pat Lee's work?")
    assert {(e.name, e.matched) for e in found} == {("Alpha", "alpha"), ("Pat Lee", "pat lee")}


FACT = "Pat Lee,Director of,Beta"  # the fact's row in the TOON facts table


def _answer(messages: Sequence[Message], json_mode: bool) -> str:
    before = messages[0]["content"].split(FACT)[0]
    number = re.findall(r"\[(\d+)\] site:", before)[-1]  # the source holding that fact
    return json.dumps({"answer": f"Pat Lee directed Beta [{number}].", "refused": False})


def test_graph_mode_answers_from_the_facts_and_returns_the_subgraph(
    sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    models = ModelClient(
        {"answer": FakeChat(_answer)}, FakeEmbedder(dim=EMBEDDING_DIMENSIONS), MemoryLedger()
    )
    with sessions() as session:
        found = ask_graph(session, models, "Who directed the sequel of Alpha?", setting="small")
    assert not found.answer.refused, found.answer.text
    assert found.answer.citations[0].source.url == URL
    assert FACT in found.answer.citations[0].source.text
    assert "Music" not in found.answer.sources[0].text  # the role filter kept directors
    assert [e.name for e in found.subgraph.entities] == ["Alpha"]
    assert {"RELATED_TO", "WORKED_ON"} <= set(found.subgraph.edge_types)


def test_ask_chooses_the_graph_and_streams_its_steps(
    api: TestClient, sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    route = FakeChat(
        [json.dumps({"mode": "graph", "reason": "Two steps: the sequel, then its director."})]
    )
    models = ModelClient(
        {"answer": FakeChat(_answer), "route": route},
        FakeEmbedder(dim=EMBEDDING_DIMENSIONS),
        MemoryLedger(),
    )
    store = MemoryList()
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(  # type: ignore[attr-defined]
        sessions, models, progress_store=store
    )
    headers = login(api, VIEWER)
    progress_id = "5a3e1f2b-0c4d-4e5f-8a9b-0c1d2e3f4a5b"
    response = api.post(
        "/ask",
        json={"question": "Who directed the sequel of Alpha?", "progress_id": progress_id},
        headers=headers,
    )
    body = response.json()
    assert response.status_code == 200, body
    assert body["mode"] == "graph" and body["route"]["by"] == "model"
    assert body["route"]["reason"] == "Two steps: the sequel, then its director."
    steps = [s["step"] for s in body["trace"]]
    assert steps == ["route", "embed", "entities", "walk", "facts", "search", "prompt", "answer",
                     "cite"]  # fmt: skip
    walk = body["trace"][3]["detail"]
    assert walk["hops"][0]["depth"] == 1 and walk["hops"][0]["sample"]
    facts = body["trace"][4]["detail"]
    assert facts["toon_tokens"] < facts["sentence_tokens"]
    live = api.get(f"/ask/progress/{progress_id}", headers=headers).json()
    assert [s["step"] for s in live["steps"]] == steps
    assert api.get("/ask/progress/bad id", headers=headers).status_code == 422


def test_ask_with_a_site_filter_stays_rag_without_asking_the_route_model(
    api: TestClient, sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    route = FakeChat([])  # would fail if called
    models = ModelClient(
        {"answer": FakeChat(_answer), "route": route},
        FakeEmbedder(dim=EMBEDDING_DIMENSIONS),
        MemoryLedger(),
    )
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)  # type: ignore[attr-defined]
    response = api.post(
        "/ask",
        json={"question": "Who directed the sequel of Alpha?", "site": "ann"},
        headers=login(api, VIEWER),
    )
    body = response.json()
    assert response.status_code == 200, body
    assert (body["mode"], body["route"]["by"]) == ("rag", "rule")
    assert route.calls == []


def test_graph_routes(api: TestClient, graph: dict[str, int]) -> None:
    headers = login(api, VIEWER)
    hits = api.get("/graph/nodes", params={"q": "pat"}, headers=headers).json()["items"]
    assert [h["name"] for h in hits] == ["Pat Lee"]
    response = api.get(
        f"/graph/nodes/{graph['Beta']}/neighbors", params={"depth": 1}, headers=headers
    )
    body = response.json()
    assert response.status_code == 200, body
    assert body["node"]["name"] == "Beta" and body["truncated"] is False
    assert {n["name"] for n in body["nodes"]} == {"Alpha", "Gamma", "Pat Lee", "Sam Woo"}
    assert all(e["evidence"] == 1 and e["urls"] == [URL] for e in body["edges"])
    assert api.get("/graph/nodes/1/neighbors", params={"types": "LIKES"},
                   headers=headers).status_code == 422  # fmt: skip


def test_an_edge_comes_with_its_evidence(api: TestClient, graph: dict[str, int]) -> None:
    headers = login(api, VIEWER)
    edge = traverse_one(api, headers, graph["Pat Lee"], "Beta")
    body = api.get(f"/graph/edges/{edge}", headers=headers).json()
    assert (body["source"]["name"], body["target"]["name"]) == ("Pat Lee", "Beta")
    assert body["qualifier"] == "Director"
    [evidence] = body["evidence"]
    assert evidence["url"] == URL and evidence["span"] == "Pat Lee WORKED_ON Beta Director"
    assert evidence["source"] == "selector" and evidence["title"] == "Graph page"
    assert api.get("/graph/edges/999999", headers=headers).status_code == 404


def traverse_one(api: TestClient, headers: dict[str, str], node: int, other: str) -> int:
    body = api.get(f"/graph/nodes/{node}/neighbors", headers=headers).json()
    ids = {n["id"]: n["name"] for n in body["nodes"]}
    return next(
        e["id"] for e in body["edges"] if other in (ids.get(e["source"]), ids.get(e["target"]))
    )


def test_index_stats_count_chunks_graph_and_model_use(
    api: TestClient, sessions: sessionmaker[Session], graph: dict[str, int]
) -> None:
    with sessions.begin() as session:
        session.execute(
            text(
                "INSERT INTO model_calls (provider, model, purpose, tokens_in, tokens_out, "
                "cost_usd, elapsed_ms, ok) VALUES ('groq', 'm', 'extract:graph', 100, 20, 0, 5, "
                "true), ('groq', 'm', 'extract:graph', 0, 0, 0, 5, false)"
            )
        )
    body = api.get("/stats/index", headers=login(api, VIEWER)).json()
    assert body["queue"] == {"ready": 0, "unacked": 0, "backlog": 0, "consumers": 0}
    assert body["current_versions"] == 1
    assert body["graph"]["edges"] == 9 and body["graph"]["evidence"] >= 9
    assert body["models"] == [
        {"purpose": "extract:graph", "calls": 2, "failed": 1, "tokens_in": 100,
         "tokens_out": 20, "cost_usd": 0.0}
    ]  # fmt: skip
    assert body["calls_today"] == 2
