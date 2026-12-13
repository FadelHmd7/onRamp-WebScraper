"""Graph communities, their reports and global search (graph/communities.py, C4)."""

import itertools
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
from onramp_scraper.graph.communities import ask_global, missing_reports, rebuild, write_report
from onramp_scraper.graph.ontology import Extraction, Fact, Mention, Origin
from onramp_scraper.graph.store import Page, write_facts
from onramp_scraper.rag.service import LocalQueryRunner
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from tests.integration.conftest import VIEWER, login

pytestmark = pytest.mark.integration


def anime(name: str, year: int) -> Mention:
    return Mention("Anime", name, year=year, format="tv")


# Two franchises with their own staff, and one person who worked on both.
SAGA = [anime("Saga", 1990), anime("Saga Next", 1993), anime("Saga Final", 1996)]
QUEST = [anime("Quest", 2001), anime("Quest Two", 2004), anime("Quest Three", 2008)]
SAGA_STAFF = [Mention("Person", n) for n in ("Ann Sato", "Ben Ito", "Cy Mori")]
QUEST_STAFF = [Mention("Person", n) for n in ("Dee Kato", "Eli Ono", "Fay Abe")]
STUDIOS = [Mention("Studio", "Saga Works"), Mention("Studio", "Quest Lab")]


def _fact(type_: str, source: Mention, target: Mention, qualifier: str = "") -> Fact:
    span = f"{source.name} {type_} {target.name} {qualifier}".strip()
    return Fact(type_, source, target, Origin(span, field="test"), qualifier)  # type: ignore[arg-type]


def _add_page(session: Session, suffix: str, facts: list[Fact]) -> None:
    url = f"https://example.test/{suffix}"
    page_id = session.execute(
        text("INSERT INTO pages (site_key, url, current_version) VALUES ('ann', :u, 1) "
             "RETURNING id"), {"u": url},
    ).scalar_one()  # fmt: skip
    version_id = session.execute(
        text(
            "INSERT INTO document_versions (page_id, version, content_hash, title, blocks, "
            "fields, crawled_at) VALUES (:p, 1, :h, :t, '[]', '{}', now()) RETURNING id"
        ),
        {"p": page_id, "h": suffix.ljust(64, "x")[:64], "t": suffix},
    ).scalar_one()
    extraction = Extraction()
    for fact in facts:
        extraction.add(fact)
    write_facts(session, Page(version_id, page_id, url, "ann"), extraction,
                source="selector", extractor="selector")  # fmt: skip


def _franchise(works: list[Mention], staff: list[Mention], studio: Mention) -> list[Fact]:
    facts = [_fact("RELATED_TO", a, b, "sequel") for a, b in itertools.pairwise(works)]
    facts += [_fact("WORKED_ON", p, w, "Director") for p in staff for w in works]
    facts += [_fact("PRODUCED_BY", w, studio) for w in works]
    return facts


@pytest.fixture
def two_franchises(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        _add_page(session, "saga", _franchise(SAGA, SAGA_STAFF, STUDIOS[0]))
        shared = _fact("WORKED_ON", SAGA_STAFF[0], QUEST[0], "Music")
        _add_page(session, "quest", [*_franchise(QUEST, QUEST_STAFF, STUDIOS[1]), shared])


def _report(messages: Sequence[Message], json_mode: bool) -> str:
    facts = messages[0]["content"]
    title = "Saga franchise" if "Saga Final" in facts else "Quest franchise"
    return json.dumps({"title": title, "summary": f"The {title} and its staff.",
                       "findings": [f"{title} has three works."]})  # fmt: skip


def _models(answer: FakeChat | None = None, summarize: FakeChat | None = None) -> ModelClient:
    chats = {"answer": answer or FakeChat(), "summarize": summarize or FakeChat(_report)}
    return ModelClient(chats, FakeEmbedder(dim=EMBEDDING_DIMENSIONS), MemoryLedger())  # type: ignore[arg-type]


def _build(sessions: sessionmaker[Session], models: ModelClient) -> int:
    with sessions.begin() as session:
        built = rebuild(session, resolution=1.0, min_members=3)
        todo = missing_reports(session, 10, min_size=3)
        for community_id in todo:
            write_report(session, models, community_id)
    return built.communities


def test_each_franchise_is_a_community_with_its_facts(
    sessions: sessionmaker[Session], two_franchises: None
) -> None:
    with sessions.begin() as session:
        built = rebuild(session, resolution=1.0, min_members=3)
        rows = session.execute(
            text("SELECT c.facts, c.size, n.name, p.url FROM kg_community c "
                 "JOIN kg_node n ON n.id = c.central_node_id "
                 "JOIN pages p ON p.id = c.page_id ORDER BY c.rank")
        ).all()  # fmt: skip
        members = session.scalar(text("SELECT count(*) FROM kg_community_member"))
    assert built.communities == 2 and members == built.members == 14
    by_url = {row.url.rsplit("/", 1)[-1]: row for row in rows}
    saga = by_url["saga"].facts
    assert "Saga Final (1996)" in saga and "Saga Works (3)" in saga
    assert "Saga Next (1993) is a sequel of Saga (1990)" in saga
    assert "Ann Sato (3 credits: Director)" in saga
    assert "Quest" not in saga.replace("Quest Lab", "")  # the shared person did not merge them
    assert by_url["quest"].name.startswith("Quest")


def test_reports_are_written_once_and_kept_by_a_rebuild(
    sessions: sessionmaker[Session], two_franchises: None
) -> None:
    summarize = FakeChat(_report)
    models = _models(summarize=summarize)
    assert _build(sessions, models) == 2
    assert len(summarize.calls) == 2
    with sessions.begin() as session:
        again = rebuild(session, resolution=1.0, min_members=3)
        titles = session.scalars(text("SELECT title FROM kg_community ORDER BY title")).all()
        assert missing_reports(session, 10, min_size=3) == []
    assert again.reused == 2 and len(summarize.calls) == 2  # no new model call
    assert titles == ["Quest franchise", "Saga franchise"]


def _answer(messages: Sequence[Message], json_mode: bool) -> str:
    prompt = messages[0]["content"]
    number = re.search(r"\[(\d+)\] site: ann \| url: https://example.test/saga", prompt)
    assert number, prompt
    return json.dumps({"answer": f"The Saga franchise has three works [{number.group(1)}].",
                       "refused": False})  # fmt: skip


def test_global_search_answers_from_the_closest_reports(
    sessions: sessionmaker[Session], two_franchises: None
) -> None:
    models = _models(answer=FakeChat(_answer))
    _build(sessions, models)
    with sessions() as session:
        answer = ask_global(session, models, "Summarize the Saga franchise", top_k=2)
    assert not answer.refused, answer.text
    [citation] = answer.citations
    assert citation.source.url == "https://example.test/saga"
    assert citation.source.title == "Saga franchise"
    assert answer.sources[0].title == "Saga franchise"  # the closest report first


def test_global_search_refuses_what_no_report_is_close_to(
    sessions: sessionmaker[Session], two_franchises: None
) -> None:
    chat = FakeChat([])  # any answer call would fail
    models = _models(answer=chat)
    _build(sessions, models)
    with sessions() as session:
        answer = ask_global(session, models, "boiling point of water", min_similarity=0.5)
    assert answer.refused and answer.refusal_reason == "too_far" and chat.calls == []


def test_ask_in_global_mode_streams_its_steps(
    api: TestClient, sessions: sessionmaker[Session], two_franchises: None
) -> None:
    models = _models(answer=FakeChat(_answer))
    _build(sessions, models)
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)  # type: ignore[attr-defined]
    body = api.post("/ask", json={"question": "Summarize the Saga franchise", "mode": "global"},
                    headers=login(api, VIEWER)).json()  # fmt: skip
    assert body["mode"] == "global" and body["route"]["by"] == "request"
    assert [s["step"] for s in body["trace"]] == ["route", "embed", "communities", "prompt",
                                                  "answer", "cite"]  # fmt: skip
    ranked = body["trace"][2]["detail"]
    assert ranked["reports"] == 2 and ranked["top"][0]["title"] == "Saga franchise"
    assert body["citations"][0]["url"] == "https://example.test/saga"


def test_a_follow_up_is_answered_as_rewritten(
    api: TestClient, sessions: sessionmaker[Session], two_franchises: None
) -> None:
    route = FakeChat([json.dumps({"mode": "global", "reason": "The whole franchise.",
                                  "question": "Summarize the Saga franchise"})])  # fmt: skip
    models = ModelClient(
        {"answer": FakeChat(_answer), "summarize": FakeChat(_report), "route": route},
        FakeEmbedder(dim=EMBEDDING_DIMENSIONS), MemoryLedger(),
    )  # fmt: skip
    _build(sessions, models)
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)  # type: ignore[attr-defined]
    history = [{"question": "What is Saga?", "answer": "Saga is a 1990 series [1]."}]
    body = api.post("/ask", json={"question": "Summarize it", "history": history},
                    headers=login(api, VIEWER)).json()  # fmt: skip
    assert body["route"]["question"] == "Summarize the Saga franchise"
    assert body["question"] == "Summarize the Saga franchise" and not body["refused"]
    assert "User: What is Saga?" in route.calls[0][0][0]["content"]
