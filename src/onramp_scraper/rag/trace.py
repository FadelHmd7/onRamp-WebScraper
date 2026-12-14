"""The steps of one answer, recorded as they happen (A3).

Each step has a stable name (the UI draws it), a short label, the
milliseconds since the question arrived and the step's own figures::

    {"step": "walk", "label": "Walked 2 hops", "at_ms": 812, "detail": {...}}

RAG: ``route``, ``embed``, ``search``, ``fuse``, ``prompt``, ``answer``, ``cite``.
GraphRAG: ``route``, ``embed``, ``entities``, ``walk``, ``facts``, ``search``,
``prompt``, ``answer``, ``cite``.

A ``Trace`` keeps every step for the response, and with a ``sink`` also sends
each one at once, so that the page can show it while the model still works.
The worker's sink is a Redis list per question (``RedisProgress``) that
``GET /ask/progress/{id}`` reads. Recording never fails a question: a sink that
raises is dropped.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)

Step = dict[str, Any]
Sink = Callable[[Step], None]

PROGRESS_TTL = 600  # seconds a question's steps stay readable
_PROGRESS_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class Trace:
    def __init__(self, sink: Sink | None = None, *, clock: Callable[[], float] = time.monotonic):
        self.steps: list[Step] = []
        self._sink = sink
        self._clock = clock
        self._started = clock()

    def step(self, name: str, label: str, **detail: Any) -> None:
        step: Step = {
            "step": name,
            "label": label,
            "at_ms": round((self._clock() - self._started) * 1000),
            "detail": detail,
        }
        self.steps.append(step)
        if self._sink is not None:
            try:
                self._sink(step)
            except Exception:  # live progress is a nicety: the answer still comes
                log.warning("progress sink failed; steps go only with the answer", exc_info=True)
                self._sink = None


def valid_progress_id(value: str) -> bool:
    return bool(_PROGRESS_ID.match(value))


def progress_key(progress_id: str) -> str:
    return f"ask:progress:{progress_id}"


class ListStore(Protocol):
    """The part of a Redis client the progress list needs."""

    def rpush(self, name: str, *values: str) -> Any: ...

    def expire(self, name: str, time: int) -> Any: ...

    def lrange(self, name: str, start: int, end: int) -> Any: ...


class RedisProgress:
    """A sink that appends each step to the question's Redis list."""

    def __init__(self, redis: ListStore, progress_id: str) -> None:
        if not valid_progress_id(progress_id):
            raise ValueError("bad progress id")
        self._redis = redis
        self._key = progress_key(progress_id)

    def __call__(self, step: Step) -> None:
        self._redis.rpush(self._key, json.dumps(step, default=str))
        self._redis.expire(self._key, PROGRESS_TTL)


class MemoryList:
    """The three Redis list calls, in memory: for tests and scripts."""

    def __init__(self) -> None:
        self.lists: dict[str, list[str]] = {}
        self.ttl: dict[str, int] = {}

    def rpush(self, name: str, *values: str) -> int:
        self.lists.setdefault(name, []).extend(values)
        return len(self.lists[name])

    def expire(self, name: str, time: int) -> bool:
        self.ttl[name] = time
        return True

    def lrange(self, name: str, start: int, end: int) -> list[str]:
        return list(self.lists.get(name, []))


def read_progress(redis: ListStore, progress_id: str) -> list[Step]:
    raw = redis.lrange(progress_key(progress_id), 0, -1) or []
    return [json.loads(item) for item in raw]
