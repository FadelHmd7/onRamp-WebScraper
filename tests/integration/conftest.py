"""A real PostgreSQL for storage tests.

Runs only when DATABASE_URL is set explicitly (CI sets it). Tables are
emptied before each test, so never point it at a database you care about.
"""

import os
import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn
from alembic import command
from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.api.app import create_app
from onramp_scraper.api.deps import get_query_runner, get_sessions
from onramp_scraper.api.routes.health import get_queue_probe
from onramp_scraper.api.routes.stats import get_index_queue_probe
from onramp_scraper.queue_stats import QueueDepth
from onramp_scraper.rag.service import LocalQueryRunner
from onramp_scraper.storage.db import sqlalchemy_url
from onramp_scraper.storage.migrate import alembic_config, sync_sites
from onramp_scraper.storage.models import EMBEDDING_DIMENSIONS
from onramp_scraper.storage.users import SeedUser, seed_users
from onramp_testsite import app as testsite

# Everything that crawls write; sites and users are kept.
CRAWL_TABLES = (
    "kg_evidence, kg_edge, kg_alias, kg_node, kg_rejections, kg_extraction_cache, "
    "chunks, embedding_cache, links, document_versions, fetches, crawl_urls, dead_letters, "
    "pages, crawls, model_calls, kg_community_member, kg_community"
)


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("set DATABASE_URL to run against a real PostgreSQL")
    engine = create_engine(sqlalchemy_url(url))
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError:
        pytest.skip("PostgreSQL is not reachable")
    command.upgrade(alembic_config(url), "head")
    sync_sites(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(pg_engine: Engine) -> sessionmaker[Session]:
    """A session factory on freshly emptied crawl tables."""
    with pg_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {CRAWL_TABLES} RESTART IDENTITY CASCADE"))
    return sessionmaker(bind=pg_engine, expire_on_commit=False)


@pytest.fixture(scope="module")
def live_testsite() -> Iterator[str]:
    """The test site served by uvicorn on a free local port, without added latency."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    testsite.LATENCY_SECONDS = 0
    testsite.state.reset()
    server = uvicorn.Server(
        uvicorn.Config(testsite.app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            httpx.get(f"{base}/health", timeout=0.5)
            break
        except httpx.TransportError:
            time.sleep(0.05)
    yield base
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def redis_client() -> Iterator[Redis]:
    url = os.environ.get("REDIS_URL")
    if not url:
        pytest.skip("set REDIS_URL to run against a real Redis")
    client = Redis.from_url(url)
    try:
        client.ping()
    except RedisError:
        pytest.skip("Redis is not reachable")
    yield client
    client.close()


# ---------------------------------------------------------------- the API


def _clear_login_failures() -> None:
    """Each test starts with no failed logins counted (the login lockout)."""
    url = os.environ.get("REDIS_URL")
    if not url:
        return
    client = Redis.from_url(url)
    try:
        keys = list(client.scan_iter("login:failed:*"))
        if keys:
            client.delete(*keys)
    except RedisError:
        pass
    finally:
        client.close()


ADMIN = ("ada", "admin-test-password")
VIEWER = ("vic", "viewer-test-password")


@pytest.fixture
def api(sessions: sessionmaker[Session]) -> Iterator[TestClient]:
    """The real API app on the test database, with one admin and one viewer."""
    with sessions.begin() as session:
        session.execute(text("DELETE FROM users"))
        seed_users(
            session,
            [SeedUser(*ADMIN, role="admin"), SeedUser(*VIEWER, role="viewer")],
        )
    _clear_login_failures()
    app = create_app()
    app.dependency_overrides[get_sessions] = lambda: sessions
    # No RabbitMQ management API in tests: an empty queue (test_api_health swaps it).
    app.dependency_overrides[get_queue_probe] = lambda: lambda: QueueDepth(0, 0, 0)
    app.dependency_overrides[get_index_queue_probe] = lambda: lambda: QueueDepth(0, 0, 0)
    # No workers in tests: model work runs here, with fake models (tests may swap it).
    models = ModelClient(
        {"answer": FakeChat()}, FakeEmbedder(dim=EMBEDDING_DIMENSIONS), MemoryLedger()
    )
    app.dependency_overrides[get_query_runner] = lambda: LocalQueryRunner(sessions, models)
    with TestClient(app) as client:
        yield client


def login(client: TestClient, user: tuple[str, str]) -> dict[str, str]:
    """Headers with a bearer token for ``user``."""
    response = client.post("/auth/token", data={"username": user[0], "password": user[1]})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
