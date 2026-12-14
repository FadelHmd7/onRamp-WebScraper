"""G4/G6: the graph step of an indexing job on a real PostgreSQL, fake model."""

import json
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.chat import Message
from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.graph.jobs import GraphSettings, graph_version
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS

pytestmark = pytest.mark.integration

URL = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836"
LIST_V1 = (
    "One Piece (TV 1999)\n- [adapted from One Piece (manga)]Related anime:\n"
    "- One Piece: The Movie (2000-03-04, sequel)\n"
    "- One Piece: Dead End (movie 4) (2003-03-01, sequel)"
)
LIST_V2 = (
    "One Piece (TV 1999)\n- [adapted from One Piece (manga)]Related anime:\n"
    "- One Piece: Dead End (movie 4) (2003-03-01, sequel)"
)
OTHER = "One Piece (TV 1999)\nBlu-ray (Region A) 2011-11-08"


def _version(sessions: sessionmaker[Session], version: int, chunks: Sequence[str]) -> int:
    with sessions.begin() as session:
        page_id = session.execute(
            text(
                "INSERT INTO pages (site_key, url) VALUES ('ann', :u) ON CONFLICT (url) "
                "DO UPDATE SET url = EXCLUDED.url RETURNING id"
            ),
            {"u": URL},
        ).scalar_one()
        version_id = session.execute(
            text(
                "INSERT INTO document_versions (page_id, version, content_hash, title, blocks, "
                "fields, crawled_at) VALUES (:p, :v, :h, 'One Piece (TV 1999)', '[]', "
                "CAST(:f AS jsonb), now()) RETURNING id"
            ),
            {"p": page_id, "v": version, "h": str(version) * 64,
             "f": json.dumps({"first_aired": "1999-10-20"})},
        ).scalar_one()  # fmt: skip
        session.execute(
            text("UPDATE pages SET current_version = :v WHERE id = :p"),
            {"v": version, "p": page_id},
        )
        session.execute(text("DELETE FROM chunks WHERE page_id = :p"), {"p": page_id})
        vector = "[" + ",".join(["0.1"] * EMBEDDING_DIMENSIONS) + "]"
        for position, chunk in enumerate(chunks):
            session.execute(
                text(
                    "INSERT INTO chunks (version_id, page_id, version, site_key, url, setting, "
                    "position, heading_path, text, token_count, content_hash, embedding_model, "
                    "embedding) VALUES (:vid, :p, :v, 'ann', :u, 'large', :pos, "
                    "ARRAY['One Piece (TV 1999)'], :t, 400, :h, 'test', CAST(:e AS vector))"
                ),
                {"vid": version_id, "p": page_id, "v": version, "u": URL, "pos": position,
                 "t": chunk, "h": f"{abs(hash(chunk)):064x}"[-64:], "e": vector},
            )  # fmt: skip
    return int(version_id)


def _reply(messages: Sequence[Message], json_mode: bool) -> str:
    """Extract the movies listed in the prompt's chunk, plus one relation backwards."""
    prompt = messages[0]["content"]
    entities: list[dict[str, Any]] = [{"ref": "s1", "type": "Studio", "name": "One Piece"}]
    relations: list[dict[str, Any]] = [
        {"type": "PRODUCED_BY", "source": "s1", "target": "page", "evidence": "One Piece"}
    ]
    for i, (title, line) in enumerate(
        [
            ("One Piece: The Movie", "One Piece: The Movie (2000-03-04, sequel)"),
            ("One Piece: Dead End", "One Piece: Dead End (movie 4) (2003-03-01, sequel)"),
        ]
    ):
        if line in prompt:
            entities.append({"ref": f"a{i}", "type": "Anime", "name": title, "format": "movie"})
            relations.append(
                {"type": "RELATED_TO", "source": "page", "target": f"a{i}", "kind": "sequel",
                 "evidence": line}
            )  # fmt: skip
    return json.dumps({"chunks": [{"chunk": 1, "entities": entities, "relations": relations}]})


def _models() -> tuple[ModelClient, FakeChat]:
    chat = FakeChat(_reply, provider="fake", model="extractor")
    return ModelClient({"extract": chat}, FakeEmbedder(), MemoryLedger()), chat


SETTINGS = GraphSettings(setting="large", llm_sites=("ann",), sleep=lambda _: None)


def _related(sessions: sessionmaker[Session]) -> set[str]:
    with sessions() as session:
        return set(
            session.execute(
                text(
                    "SELECT d.name FROM kg_edge e JOIN kg_node d ON d.id = e.target_id "
                    "WHERE e.type = 'RELATED_TO'"
                )
            ).scalars()
        )


def test_extraction_writes_facts_once_and_logs_rejections(sessions: sessionmaker[Session]) -> None:
    models, chat = _models()
    version = _version(sessions, 1, [LIST_V1, OTHER])
    first = graph_version(sessions, models, SETTINGS, version)
    assert (first.llm_chunks, first.llm_calls) == (1, 1)  # the Blu-ray chunk is not sent
    assert first.llm_evidence > 0 and first.rejected == 1
    assert _related(sessions) == {"One Piece: The Movie", "One Piece: Dead End"}
    with sessions() as session:
        rejection = session.execute(text("SELECT reason, url FROM kg_rejections")).one()
        evidence = session.execute(
            text(
                "SELECT v.source, v.extractor, v.chunk_id IS NOT NULL, v.span FROM kg_evidence v "
                "JOIN kg_edge e ON e.id = v.edge_id WHERE e.type = 'RELATED_TO' ORDER BY v.span"
            )
        ).all()
    assert tuple(rejection) == ("direction", URL)
    assert tuple(evidence[0]) == (
        "llm", "fake:extractor", True, "One Piece: Dead End (movie 4) (2003-03-01, sequel)"
    )  # fmt: skip

    again = graph_version(sessions, models, SETTINGS, version)
    assert again.llm_calls == 0 and again.llm_evidence == 0
    assert len(chat.calls) == 1  # the second run made no model call


def test_a_new_version_that_drops_a_relation_loses_its_edge(
    sessions: sessionmaker[Session],
) -> None:
    models, chat = _models()
    graph_version(sessions, models, SETTINGS, _version(sessions, 1, [LIST_V1]))
    assert _related(sessions) == {"One Piece: The Movie", "One Piece: Dead End"}
    graph_version(sessions, models, SETTINGS, _version(sessions, 2, [LIST_V2]))
    assert _related(sessions) == {"One Piece: Dead End"}
    with sessions() as session:
        names = set(session.execute(text("SELECT name FROM kg_node")).scalars())
        versions = set(session.execute(text("SELECT version_id FROM kg_evidence")).scalars())
    assert "One Piece: The Movie" not in names  # it had no other evidence
    assert len(versions) == 1  # only the new version's evidence is left
    assert len(chat.calls) == 2


def test_pages_of_other_sites_are_not_sent(sessions: sessionmaker[Session]) -> None:
    models, chat = _models()
    version = _version(sessions, 1, [LIST_V1])
    result = graph_version(sessions, models, GraphSettings(llm_sites=("anisearch",)), version)
    assert result.llm_calls == 0 and chat.calls == []
    assert result.selector_evidence > 0  # selector facts are built for every site
