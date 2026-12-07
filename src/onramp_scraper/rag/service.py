"""How the API gets model work done: on a worker, waiting for the result.

The API process never loads the embedding model nor calls a language model
itself. ``CeleryQueryRunner`` sends a job to the ``query`` queue and waits
for its result (Redis result backend); a worker runs the same code as
``LocalQueryRunner``. Tests (and scripts) use ``LocalQueryRunner`` directly.

Results travel as plain JSON dicts, the shape of the API's response models.
"""

from collections.abc import Mapping
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelError
from onramp_scraper.rag.answer import Answer, ask
from onramp_scraper.rag.retrieval import RERANK_POOL, Retrieved


class QueryUnavailable(Exception):
    """No worker answered in time, or the model failed: the API answers 503."""


class QueryRunner(Protocol):
    def embed_query(self, query: str) -> list[float]: ...

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]: ...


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


class LocalQueryRunner:
    """Does the work in this process (a worker, a test or a script)."""

    def __init__(
        self, sessions: sessionmaker[Session], models: ModelClient, setting: str = "small"
    ) -> None:
        self._sessions = sessions
        self._models = models
        self._setting = setting

    def embed_query(self, query: str) -> list[float]:
        return self._models.embed_query(query)

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]:
        if request.get("mode") == "graph":
            return self._ask_graph(request)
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
                )
        except ModelError as exc:
            raise QueryUnavailable(f"the model failed: {exc}") from exc
        return answer_dict(answer, request.get("mode", "rag"))

    def _ask_graph(self, request: Mapping[str, Any]) -> dict[str, Any]:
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
                )
        except ModelError as exc:
            raise QueryUnavailable(f"the model failed: {exc}") from exc
        return {**answer_dict(found.answer, "graph"), "subgraph": found.subgraph.as_dict()}


class CeleryQueryRunner:
    """Sends the work to a worker (``worker/app.py``: ``rag.*`` tasks) and waits."""

    def __init__(self, timeout: float) -> None:
        self._timeout = timeout

    def embed_query(self, query: str) -> list[float]:
        result = self._call("rag.embed_query", {"query": query})
        return [float(x) for x in result["vector"]]

    def ask(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self._call("rag.ask", {"request": dict(request)})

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
