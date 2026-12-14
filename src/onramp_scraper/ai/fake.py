"""Deterministic stand-ins for tests: no network, no quota, same answer every run."""

import hashlib
import math
import re
from collections.abc import Callable, Sequence

from onramp_scraper.ai.chat import ChatResult, Message

Reply = str | Exception
Responder = Callable[[Sequence[Message], bool], Reply]


class FakeChat:
    """Answers from a list of replies (in order) or from a function.

    A reply that is an exception is raised instead, to test error paths.
    ``calls`` keeps every request for assertions.
    """

    def __init__(
        self,
        replies: Sequence[Reply] | Responder = (),
        *,
        provider: str = "fake",
        model: str = "fake-chat",
    ) -> None:
        self.provider = provider
        self.model = model
        self._responder = replies if callable(replies) else None
        self._replies = list(replies) if not callable(replies) else []
        self.calls: list[tuple[list[Message], bool]] = []

    def chat(
        self, messages: Sequence[Message], *, json_mode: bool, max_tokens: int | None
    ) -> ChatResult:
        self.calls.append((list(messages), json_mode))
        if self._responder is not None:
            reply = self._responder(messages, json_mode)
        elif self._replies:
            reply = self._replies.pop(0)
        else:
            raise AssertionError("FakeChat has no reply left")
        if isinstance(reply, Exception):
            raise reply
        tokens_in = sum(len(m["content"]) for m in messages) // 4
        return ChatResult(text=reply, tokens_in=tokens_in, tokens_out=len(reply) // 4)


_WORD = re.compile(r"\w+")


class FakeReranker:
    """Scores a passage by how many of the query's distinct words it contains."""

    model = "fake-rerank"

    def __init__(self) -> None:
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        self.calls.append((query, list(texts)))
        words = set(_WORD.findall(query.lower()))
        return [float(len(words & set(_WORD.findall(t.lower())))) for t in texts]


class FakeEmbedder:
    """Bag-of-words vectors: texts sharing words are close, unrelated ones are not.

    Good enough to test ranking logic without a real model.
    """

    def __init__(self, dim: int = 64, model: str = "fake-embed") -> None:
        self._dim = dim
        self._model = model
        self.calls: list[list[str]] = []

    @property
    def model(self) -> str:
        return self._model

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self._dim
        for word in _WORD.findall(text.lower()):
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vector[int.from_bytes(digest, "big") % self._dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        return [x / norm for x in vector]
