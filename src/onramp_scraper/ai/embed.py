"""Text embeddings computed locally, on the worker's CPU.

fastembed runs a small ONNX model (``BAAI/bge-small-en-v1.5``, 384
dimensions) without PyTorch or a GPU. Embedding is the most frequent model
call (every chunk, every question), so keeping it local means no quota, no
network and no cost. The worker image has the model built in; elsewhere it is
downloaded once into the cache directory.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

# Text put before a search query (not before passages), as each model's
# authors recommend for retrieval; fastembed does not add it itself.
QUERY_INSTRUCTIONS = {
    "BAAI/bge-small-en-v1.5": "Represent this sentence for searching relevant passages: ",
    "BAAI/bge-base-en-v1.5": "Represent this sentence for searching relevant passages: ",
}


class Embedder(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def dim(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class FastEmbedEmbedder:
    def __init__(
        self,
        model: str,
        cache_dir: Path | None = None,
        batch_size: int = 32,
        threads: int | None = None,
    ) -> None:
        self._model_name = model
        self._cache_dir = cache_dir
        self._batch_size = batch_size
        self._threads = threads
        self._model: Any = None  # loaded on first use: a few seconds, and only workers need it

    @property
    def model(self) -> str:
        return self._model_name

    @property
    def dim(self) -> int:
        from fastembed import TextEmbedding

        for description in TextEmbedding.list_supported_models():
            if description["model"] == self._model_name:
                return int(description["dim"])
        raise ValueError(f"fastembed does not know the model {self._model_name!r}")

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._model is None:
            from fastembed import TextEmbedding

            cache = str(self._cache_dir) if self._cache_dir else None
            self._model = TextEmbedding(self._model_name, cache_dir=cache, threads=self._threads)
        # Shortest first: a batch is padded to its longest text, and the model's
        # cost grows with length, so similar lengths together waste less work.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        vectors = self._model.embed([texts[i] for i in order], batch_size=self._batch_size)
        result: list[list[float]] = [[] for _ in texts]
        for i, vector in zip(order, vectors, strict=True):
            result[i] = [float(x) for x in vector]
        return result
