"""Re-ranking models: score how well each passage answers a query.

A cross-encoder reads the query and one passage together, so it judges
relevance better than comparing two separately computed vectors, but it must
run once per passage: it re-orders the few dozen fused candidates, it does
not search. ``FastEmbedReranker`` runs locally (ONNX, CPU) and costs nothing.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol


class Reranker(Protocol):
    @property
    def model(self) -> str: ...

    def score(self, query: str, texts: Sequence[str]) -> list[float]: ...


class FastEmbedReranker:
    def __init__(
        self,
        model: str,
        cache_dir: Path | None = None,
        batch_size: int = 16,
        threads: int | None = None,
    ) -> None:
        self._model_name = model
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._threads = threads
        self._model: Any = None  # loaded on first use, like the embedder

    @property
    def model(self) -> str:
        return self._model_name

    def score(self, query: str, texts: Sequence[str]) -> list[float]:
        if not texts:
            return []
        if self._model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            cache = str(self._cache_dir) if self._cache_dir else None
            self._model = TextCrossEncoder(self._model_name, cache_dir=cache, threads=self._threads)
        scores = self._model.rerank(query, list(texts), batch_size=self._batch_size)
        return [float(s) for s in scores]
