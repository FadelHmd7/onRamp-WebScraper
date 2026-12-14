"""How the API gets model work done: on a worker, waiting for the result.

The API process never loads the embedding model nor calls a language model
itself. ``CeleryQueryRunner`` sends a job to the ``query`` queue and waits
for its result (Redis result backend); a worker runs the same code as
``LocalQueryRunner``. Tests (and scripts) use ``LocalQueryRunner`` directly.

Results travel as plain JSON dicts, the shape of the API's response models.

Every ``ask`` first chooses RAG, GraphRAG's walk or its global search over
community reports (``rag/router.py``, unless the request forces one), rewriting
a follow-up question with the conversation the page sends, and records its
steps (``rag/trace.py``). With a
``progress_id`` in the request and a progress store (Redis on the worker), each
step is also stored as it happens, for ``GET /ask/progress/{id}``.
"""

from collections.abc import Mapping
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelError
from onramp_scraper.rag.answer import Answer, ask
from onramp_scraper.rag.retrieval import RERANK_POOL, Retrieved
from onramp_scraper.rag.router import Route, choose_route
from onramp_scraper.rag.trace import ListStore, RedisProgress, Step, Trace, read_progress


class QueryUnavailable(Exception):
    """No worker answered in time, or the model failed: the API answers 503."""


class QueryRunner(Protocol):
    def embed_query(self, query: str) -> list[float]: ...

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]: ...

    def progress(self, progress_id: str) -> list[Step]: ...


def source_dict(number: int, source: Retrieved) -> dict[str, Any]:
    return {
        "number": number,
        "chunk_id": source.chunk_id,
        "document_id": source.page_id,
        "version": source.version,
        "url": source.url,
        "title": source.title,
        "site": source.site_key,
        "heading_path": list(source.heading_path),
        "text": source.text,
        "fused_score": source.fused_score,
        "keyword_rank": source.keyword_rank,
        "keyword_score": source.keyword_score,
        "vector_rank": source.vector_rank,
        "vector_score": source.vector_score,
        "rerank_score": source.rerank_score,
    }


def answer_dict(answer: Answer, mode: str) -> dict[str, Any]:
    return {
        "question": answer.question,
        "mode": mode,
        "answer": answer.text,
        "refused": answer.refused,
        "refusal_reason": answer.refusal_reason,
        "citations": [
            {
                "number": c.number,
                "chunk_id": c.source.chunk_id,
                "document_id": c.source.page_id,
                "url": c.source.url,
                "title": c.source.title,
                "site": c.source.site_key,
                "heading_path": list(c.source.heading_path),
                "snippet": c.snippet,
            }
            for c in answer.citations
        ],
        "sources": [source_dict(n, s) for n, s in enumerate(answer.sources, start=1)],
        "dropped_citations": answer.dropped_citations,
        "model": answer.model,
        "elapsed_ms": answer.elapsed_ms,
    }


MODE_LABELS = {"rag": "RAG", "graph": "GraphRAG", "global": "GraphRAG global search"}


def route_label(route: Route) -> str:
    return f"Chose {MODE_LABELS[route.mode]}"


class LocalQueryRunner:
    """Does the work in this process (a worker, a test or a script)."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        models: ModelClient,
        setting: str = "small",
        *,
        progress_store: ListStore | None = None,
        min_similarity: float | None = None,
    ) -> None:
        self._sessions = sessions
        self._models = models
        self._setting = setting
        self._store = progress_store
        # The distance threshold (C3): calibrated for the real embedding model,
        # so it is passed in from settings, not assumed for every embedder.
        self._min_similarity = min_similarity

    def embed_query(self, query: str) -> list[float]:
        return self._models.embed_query(query)

    def progress(self, progress_id: str) -> list[Step]:
        return read_progress(self._store, progress_id) if self._store is not None else []

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]:
        progress_id = request.get("progress_id")
        sink = RedisProgress(self._store, progress_id) if self._store and progress_id else None
        trace = Trace(sink)
        route = choose_route(
            self._models,
            request["question"],
            mode=request.get("mode") or "auto",
            site=request.get("site"),
            history=request.get("history") or (),
        )
        trace.step("route", route_label(route), **route.as_dict())
        # The standalone question is the one searched for and answered.
        request = {**request, "question": route.question or request["question"]}
        if route.mode == "graph":
            result = self._ask_graph(request, trace)
        elif route.mode == "global":
            result = self._ask_global(request, trace)
        else:
            result = self._ask_rag(request, trace)
        return {**result, "route": route.as_dict(), "trace": trace.steps}

    def _ask_rag(self, request: Mapping[str, Any], trace: Trace) -> dict[str, Any]:
        try:
            with self._sessions.begin() as session:
                answer = ask(
                    session,
                    self._models,
                    request["question"],
                    setting=request.get("setting") or self._setting,
                    site=request.get("site"),
                    top_k=request.get("top_k", 8),
                    rerank_pool=RERANK_POOL if request.get("rerank") else None,
                    min_similarity=self._min_similarity,
                    trace=trace,
                )
        except ModelError as exc:
            raise QueryUnavailable(f"the model failed: {exc}") from exc
        return answer_dict(answer, "rag")

    def _ask_graph(self, request: Mapping[str, Any], trace: Trace) -> dict[str, Any]:
        from onramp_scraper.graph.retrieval import ask_graph

        try:
            with self._sessions.begin() as session:
                found = ask_graph(
                    session,
                    self._models,
                    request["question"],
                    setting=request.get("setting") or self._setting,
                    top_k=request.get("top_k", 8),
                    depth=request.get("depth", 2),
                    links=bool(request.get("links", False)),
                    min_similarity=self._min_similarity,
                    trace=trace,
                )
        except ModelError as exc:
            raise QueryUnavailable(f"the model failed: {exc}") from exc
        return {**answer_dict(found.answer, "graph"), "subgraph": found.subgraph.as_dict()}

    def _ask_global(self, request: Mapping[str, Any], trace: Trace) -> dict[str, Any]:
        from onramp_scraper.graph.communities import ask_global

        try:
            with self._sessions.begin() as session:
                answer = ask_global(
                    session, self._models, request["question"],
                    top_k=request.get("top_k", 8), min_similarity=self._min_similarity,
                    trace=trace,
                )  # fmt: skip
        except ModelError as exc:
            raise QueryUnavailable(f"the model failed: {exc}") from exc
        return answer_dict(answer, "global")


class CeleryQueryRunner:
    """Sends the work to a worker (``worker/app.py``: ``rag.*`` tasks) and waits."""

    def __init__(self, timeout: float) -> None:
        self._timeout = timeout

    def embed_query(self, query: str) -> list[float]:
        result = self._call("rag.embed_query", {"query": query})
        return [float(x) for x in result["vector"]]

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self._call("rag.ask", {"request": dict(request)})

    def progress(self, progress_id: str) -> list[Step]:
        """The steps the worker has stored so far (it writes them to Redis)."""
        from redis import Redis

        from onramp_scraper.config import get_settings

        redis = Redis.from_url(get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)
        try:
            return read_progress(redis, progress_id)
        except Exception as exc:  # Redis down: the page just shows no live steps
            raise QueryUnavailable(f"progress is unavailable: {exc}") from exc
        finally:
            redis.close()

    def _call(self, task: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        from celery.exceptions import TimeoutError as CeleryTimeout

        from onramp_scraper.worker.app import app

        try:
            result = app.send_task(task, kwargs=kwargs).get(timeout=self._timeout)
        except CeleryTimeout:
            raise QueryUnavailable(f"no worker answered within {self._timeout:.0f}s") from None
        except Exception as exc:  # the broker or the result backend is down
            raise QueryUnavailable(f"the job could not run: {exc}") from exc
        if isinstance(result, dict) and "error" in result:
            raise QueryUnavailable(str(result["error"]))
        return dict(result)
