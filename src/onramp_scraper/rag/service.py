"""How the API gets model work done: on a worker, waiting for the result.

The API process never loads the embedding model nor calls a language model
itself. ``CeleryQueryRunner`` sends a job to the ``query`` queue and waits
for its result (Redis result backend); a worker runs the same code as
``LocalQueryRunner``. Tests (and scripts) use ``LocalQueryRunner`` directly.

Results travel as plain JSON dicts, the shape of the API's response models.
"""

from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.ai.client import ModelClient


class QueryUnavailable(Exception):
    """No worker answered in time, or the model failed: the API answers 503."""


class QueryRunner(Protocol):
    def embed_query(self, query: str) -> list[float]: ...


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


class CeleryQueryRunner:
    """Sends the work to a worker (``worker/app.py``: ``rag.*`` tasks) and waits."""

    def __init__(self, timeout: float) -> None:
        self._timeout = timeout

    def embed_query(self, query: str) -> list[float]:
        result = self._call("rag.embed_query", {"query": query})
        return [float(x) for x in result["vector"]]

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
