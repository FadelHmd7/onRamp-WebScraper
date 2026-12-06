"""R5: hybrid retrieval over indexed chunks, and GET /search/hybrid.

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
from onramp_scraper.ai.fake import FakeEmbedder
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


@pytest.fixture
def indexed(sessions: sessionmaker[Session], models: ModelClient) -> dict[str, int]:
    """The documents, indexed in the small setting. Returns page ids by suffix."""
    ids: dict[str, int] = {}
    with sessions.begin() as session:
        for suffix, (site, title, paragraph) in DOCS.items():
            page_id = session.scalar(
                text(
                    "INSERT INTO pages (site_key, url, current_version) "
                    "VALUES (:site, :url, 1) RETURNING id"
                ),
                {"site": site, "url": f"https://example/{site}/{suffix}"},
            )
            blocks = [{"type": "heading", "level": 1, "text": title},
                      {"type": "paragraph", "text": paragraph}]  # fmt: skip
            session.execute(
                text(
                    "INSERT INTO document_versions (page_id, version, content_hash, title, "
                    "blocks, text_content, crawled_at) VALUES (:page, 1, :hash, :title, "
                    "CAST(:blocks AS jsonb), :text, now())"
                ),
                {
                    "page": page_id,
                    "hash": suffix[0] * 64,
                    "title": title,
                    "blocks": json.dumps(blocks),
                    "text": paragraph,
                },
            )
            ids[suffix] = page_id
    ctx = IndexContext(sessions=sessions, models=models, sites={},
                       send=lambda job, delay: None, settings=("small",))  # fmt: skip
    with sessions() as session:
        versions = session.scalars(text("SELECT id FROM document_versions")).all()
    for version_id in versions:
        assert index_version(ctx, version_id).status == "indexed"
    return ids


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


def test_the_site_filter_keeps_one_site(
    sessions: sessionmaker[Session], models: ModelClient, indexed: dict[str, int]
) -> None:
    results = search(sessions, models, "crew pirates ship", site="ann")
    assert {r[0] for r in results} == {"luffy", "ship"}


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
