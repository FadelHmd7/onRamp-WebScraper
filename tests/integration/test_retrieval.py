"""R5/R6: hybrid retrieval over indexed chunks, GET /search/hybrid and POST /ask.

Documents are inserted directly, then indexed by the real indexing code with
a fake embedder that knows one synonym ("buccaneer" means "pirate"), so the
vector side can find what the keyword side cannot.
"""

import json
import re
from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelUnavailable
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder, FakeReranker
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.api.deps import get_query_runner
from onramp_scraper.rag.indexing import IndexContext, index_version
from onramp_scraper.rag.retrieval import _VECTOR, hybrid_search, vector_literal
from onramp_scraper.rag.service import LocalQueryRunner
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from tests.integration.conftest import VIEWER, login

pytestmark = pytest.mark.integration

SYNONYMS = {"buccaneer": "pirate", "buccaneers": "pirates"}


class SynonymEmbedder(FakeEmbedder):
    def __init__(self) -> None:
        super().__init__(dim=EMBEDDING_DIMENSIONS)

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        def plain(t: str) -> str:
            return re.sub(r"\w+", lambda m: SYNONYMS.get(m.group(0).lower(), m.group(0)), t)

        return super().embed([plain(t) for t in texts])


DOCS = {
    # url suffix: (site, title, paragraph)
    "luffy": ("ann", "Straw Hat Pirates", "Monkey D. Luffy captains a crew of pirates at sea."),
    "zoro": ("anisearch", "Roronoa Zoro", "Zoro fights with three swords beside his captain."),
    "conan": ("anichart", "Detective Conan", "A young detective solves a murder case every week."),
    "ship": ("ann", "Going Merry", "The Going Merry is the crew's first ship, a small caravel."),
}


@pytest.fixture
def models() -> ModelClient:
    return ModelClient({}, SynonymEmbedder(), MemoryLedger())


def add_docs(
    sessions: sessionmaker[Session],
    models: ModelClient,
    docs: dict[str, tuple[str, str, str]],
) -> dict[str, int]:
    """Insert one-paragraph pages and index them in the small setting; page ids by suffix."""
    ids: dict[str, int] = {}
    with sessions.begin() as session:
        for suffix, (site, title, paragraph) in docs.items():
            page_id = session.scalar(
                text(
                    "INSERT INTO pages (site_key, url, current_version) "
                    "VALUES (:site, :url, 1) RETURNING id"
                ),
                {"site": site, "url": f"https://example/{site}/{suffix}"},
            )
            blocks = [{"type": "heading", "level": 1, "text": title},
                      {"type": "paragraph", "text": paragraph}]  # fmt: skip
            version_id = session.scalar(
                text(
                    "INSERT INTO document_versions (page_id, version, content_hash, title, "
                    "blocks, text_content, crawled_at) VALUES (:page, 1, :hash, :title, "
                    "CAST(:blocks AS jsonb), :text, now()) RETURNING id"
                ),
                {
                    "page": page_id,
                    "hash": suffix.ljust(64, "x")[:64],
                    "title": title,
                    "blocks": json.dumps(blocks),
                    "text": paragraph,
                },
            )
            ids[suffix] = version_id
    ctx = IndexContext(sessions=sessions, models=models, sites={},
                       send=lambda job, delay: None, settings=("small",))  # fmt: skip
    for version_id in ids.values():
        assert index_version(ctx, version_id).status == "indexed"
    with sessions() as session:
        pages = dict(session.execute(text("SELECT id, page_id FROM document_versions")).all())
    return {suffix: pages[version_id] for suffix, version_id in ids.items()}


@pytest.fixture
def indexed(sessions: sessionmaker[Session], models: ModelClient) -> dict[str, int]:
    """The documents, indexed in the small setting. Returns page ids by suffix."""
    return add_docs(sessions, models, DOCS)


def search(
    sessions: sessionmaker[Session], models: ModelClient, query: str, site: str | None = None
) -> list[tuple[str, int | None, int | None]]:
    """(url suffix, keyword rank, vector rank) of each result, best first."""
    with sessions.begin() as session:
        results = hybrid_search(
            session, query, models.embed_query(query), setting="small", site=site, limit=10
        )
    return [(r.url.rsplit("/", 1)[-1], r.keyword_rank, r.vector_rank) for r in results]


def test_a_chunk_found_by_both_sides_ranks_first(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    results = search(sessions, models, "captain of the pirates")
    first = results[0]
    assert first[0] == "luffy" and first[1] == 1 and first[2] == 1
    assert {r[0] for r in results} == set(DOCS)  # the vector side ranks every chunk


def test_a_synonym_is_found_by_the_vector_side(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    results = search(sessions, models, "buccaneers")
    assert results[0] == ("luffy", None, 1)  # no chunk has the word; the meaning matches


def test_an_exact_name_is_found_by_the_keyword_side(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    results = search(sessions, models, "Roronoa")
    assert results[0][0] == "zoro" and results[0][1] == 1


def test_more_question_words_beat_one_word_repeated(
    sessions: sessionmaker[Session], models: ModelClient
) -> None:
    add_docs(sessions, models, {
        "list": ("ann", "Related", "Pirates. Pirates movie. Pirates special. Pirates recap. "
                                   "Pirates film. Pirates again and pirates once more."),
        "info": ("anisearch", "Information", "Pirates, a TV series by Toei Animation studio."),
    })  # fmt: skip
    results = search(sessions, models, "which studio made the pirates TV series?")
    assert [r[0] for r in results if r[1] is not None][:2] == ["info", "list"]


def test_a_page_titled_by_the_question_ranks_first_among_equals(
    sessions: sessionmaker[Session], models: ModelClient
) -> None:
    add_docs(sessions, models, {
        "special": ("ann", "Merry Go Special: The Recap Episode", "Merry Go rating: 6.1."),
        "series": ("ann", "Merry Go", "Merry Go rating: 7.9."),
    })  # fmt: skip
    results = search(sessions, models, "Merry Go rating")
    assert [r[0] for r in results if r[1] is not None][:2] == ["series", "special"]


def test_the_site_filter_keeps_one_site(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    results = search(sessions, models, "crew pirates ship", site="ann")
    assert {r[0] for r in results} == {"luffy", "ship"}


def test_the_site_quota_keeps_other_sites_in_the_results(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    add_docs(sessions, models, {
        f"crew{n}": ("ann", f"Crew {n}", f"The pirates crew number {n} sails with pirates.")
        for n in range(4)
    })  # fmt: skip
    query = "pirates crew"
    with sessions.begin() as session:
        vector = models.embed_query(query)
        plain = hybrid_search(session, query, vector, setting="small", limit=4)
        capped = hybrid_search(session, query, vector, setting="small", limit=4, max_per_site=2)
    assert {r.site_key for r in plain} == {"ann"}
    assert [r.site_key for r in capped].count("ann") == 2
    assert len(capped) == 4 and len({r.site_key for r in capped}) >= 2
    assert [r.fused_score for r in capped] == sorted((r.fused_score for r in capped), reverse=True)


def test_removed_pages_are_not_retrieved(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    with sessions.begin() as session:
        session.execute(text("UPDATE pages SET status = 'removed' WHERE id = :id"),
                        {"id": indexed["luffy"]})  # fmt: skip
    assert "luffy" not in {r[0] for r in search(sessions, models, "pirates captain")}


def test_the_vector_side_uses_the_hnsw_index(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    with sessions.begin() as session:
        # A table of four rows is cheaper to sort; on a real one the index wins
        # without help (checked on the compose database, see the tracker).
        session.execute(text("SET LOCAL enable_seqscan = off"))
        session.execute(text("SET LOCAL enable_sort = off"))
        params = {"v": vector_literal(models.embed_query("pirates")), "setting": "small",
                  "site": None, "n": 5}  # fmt: skip
        plan = "\n".join(session.scalars(text(f"EXPLAIN {_VECTOR}"), params))
    assert "ix_chunks_embedding" in plan


# ---------------------------------------------------------------- API


@pytest.fixture
def hybrid_api(
    api: TestClient, sessions: sessionmaker[Session], models: ModelClient
) -> Iterator[TestClient]:
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)  # type: ignore[attr-defined]
    yield api


def test_hybrid_search_route_returns_every_score(
    hybrid_api: TestClient, indexed: dict[str, int]
) -> None:
    response = hybrid_api.get(
        "/search/hybrid", params={"q": "captain of the pirates"}, headers=login(hybrid_api, VIEWER)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["setting"] == "small"
    first = body["items"][0]
    assert first["url"] == "https://example/ann/luffy"
    assert first["document_id"] == indexed["luffy"]
    assert first["keyword_rank"] == 1 and first["vector_rank"] == 1
    assert first["keyword_score"] > 0 and 0 < first["vector_score"] <= 1
    assert first["fused_score"] == pytest.approx(2 / 61)
    assert first["heading_path"] == ["Straw Hat Pirates"]


def test_hybrid_search_route_filters_by_site(
    hybrid_api: TestClient, indexed: dict[str, int]
) -> None:
    response = hybrid_api.get(
        "/search/hybrid",
        params={"q": "pirates", "site": "anisearch"},
        headers=login(hybrid_api, VIEWER),
    )
    assert {item["site"] for item in response.json()["items"]} == {"anisearch"}


def test_a_blank_site_means_every_site(hybrid_api: TestClient, indexed: dict[str, int]) -> None:
    response = hybrid_api.get(
        "/search/hybrid", params={"q": "pirates", "site": ""}, headers=login(hybrid_api, VIEWER)
    )
    body = response.json()
    assert body["site"] is None
    assert len({item["site"] for item in body["items"]}) == 3


# ---------------------------------------------------------------- /ask (R6)


def ask_api(api: TestClient, sessions: sessionmaker[Session], chat: FakeChat) -> TestClient:
    models = ModelClient(
        {"answer": chat}, SynonymEmbedder(), MemoryLedger(), reranker=FakeReranker()
    )
    api.app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)  # type: ignore[attr-defined]
    return api


def test_ask_returns_a_cited_answer(
    api: TestClient, sessions: sessionmaker[Session], indexed: dict[str, int]
) -> None:
    def answer(messages: Sequence[object], json_mode: bool) -> str:
        prompt = str(messages[0]["content"])  # type: ignore[index]
        luffy = re.search(r"\[(\d+)\] site: ann \| url: https://example/ann/luffy", prompt)
        assert luffy, prompt
        return json.dumps({"answer": f"Luffy is the captain [{luffy.group(1)}][42].",
                           "refused": False})  # fmt: skip

    client = ask_api(api, sessions, FakeChat(answer))
    response = client.post(
        "/ask", json={"question": "Who captains the pirates?"}, headers=login(client, VIEWER)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "rag" and body["refused"] is False
    assert body["answer"] == "Luffy is the captain [1]."
    assert body["dropped_citations"] == [42]
    [citation] = body["citations"]
    assert citation["url"] == "https://example/ann/luffy"
    assert citation["snippet"] == "Monkey D. Luffy captains a crew of pirates at sea."
    assert len(body["sources"]) == 4 and body["model"] == "fake:fake-chat"


def test_ask_keeps_a_refusal_a_refusal(
    api: TestClient, sessions: sessionmaker[Session], indexed: dict[str, int]
) -> None:
    reply = json.dumps({"answer": "The sources do not say who wrote it.", "refused": True})
    client = ask_api(api, sessions, FakeChat([reply]))
    body = client.post("/ask", json={"question": "Who wrote Naruto?"},
                       headers=login(client, VIEWER)).json()  # fmt: skip
    assert body["refused"] is True and body["refusal_reason"] == "not_in_sources"
    assert body["citations"] == []


def test_ask_answers_503_when_the_model_is_down(
    api: TestClient, sessions: sessionmaker[Session], indexed: dict[str, int]
) -> None:
    client = ask_api(api, sessions, FakeChat([ModelUnavailable("quota exhausted")]))
    response = client.post("/ask", json={"question": "Who captains the pirates?"},
                           headers=login(client, VIEWER))  # fmt: skip
    assert response.status_code == 503 and "quota exhausted" in response.text


def test_ask_can_rerank_the_fused_candidates(
    api: TestClient, sessions: sessionmaker[Session], indexed: dict[str, int]
) -> None:
    reply = json.dumps({"answer": "Zoro fights with three swords [1].", "refused": False})
    client = ask_api(api, sessions, FakeChat([reply, reply]))
    headers = login(client, VIEWER)
    question = {"question": "Which swordsman fights with three swords?", "top_k": 2}
    plain = client.post("/ask", json=question, headers=headers).json()
    ranked = client.post("/ask", json={**question, "rerank": True}, headers=headers).json()
    assert all(s["rerank_score"] is None for s in plain["sources"])
    scores = [s["rerank_score"] for s in ranked["sources"]]
    assert scores == sorted(scores, reverse=True) and scores[0] > 0
    assert ranked["sources"][0]["url"] == "https://example/anisearch/zoro"


# ---------------------------------------------------------------- distance threshold (C3)


def test_the_threshold_drops_far_chunks_and_reports_the_best(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    query = "captain of the pirates"
    stats: dict[str, object] = {}
    with sessions.begin() as session:
        vector = models.embed_query(query)
        open_ = hybrid_search(session, query, vector, setting="small", limit=10)
        closed = hybrid_search(session, query, vector, setting="small", limit=10,
                               min_similarity=0.3, stats=stats)  # fmt: skip
    best = max(r.vector_score or 0 for r in open_)
    assert stats["best_similarity"] == pytest.approx(best, abs=1e-3)
    assert stats["threshold"] == 0.3 and stats["below_threshold"] >= 1
    assert all(r.vector_rank is None or (r.vector_score or 0) >= 0.3 for r in closed)
    assert closed[0].url.endswith("/luffy")


def test_a_question_nothing_is_close_to_is_refused_without_the_model(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    from onramp_scraper.rag.answer import ask

    chat = FakeChat([])  # any call would fail: no reply left
    asking = ModelClient({"answer": chat}, SynonymEmbedder(), MemoryLedger())
    with sessions.begin() as session:
        answer = ask(session, asking, "What is the boiling point of water at sea level?",
                     setting="small", min_similarity=0.5)  # fmt: skip
        near = ask(session, asking, "Who is the captain of the crew?", setting="small",
                   min_similarity=0.99)  # fmt: skip
    assert answer.refused and answer.refusal_reason == "too_far" and answer.citations == []
    assert near.refusal_reason == "too_far"  # a threshold of 0.99 refuses everything
    assert chat.calls == []
