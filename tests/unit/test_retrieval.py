"""R5: reciprocal rank fusion and query embeddings, without a database."""

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.retrieval import RRF_K, fuse, vector_literal


def test_a_chunk_in_both_lists_beats_one_first_in_a_single_list() -> None:
    keyword = [(1, 9.0), (2, 5.0)]
    vector = [(3, 0.9), (2, 0.8)]
    fused = fuse(keyword, vector)
    assert [cid for cid, _ in fused] == [2, 1, 3]
    assert fused[0][1] == 1 / (RRF_K + 2) + 1 / (RRF_K + 2)


def test_fusion_uses_ranks_not_scores() -> None:
    """A huge keyword score does not outweigh a better vector rank."""
    fused = fuse([(1, 1000.0)], [(2, 0.1), (1, 0.05)])
    assert [cid for cid, _ in fused] == [1, 2]
    assert fuse([(5, 1.0)], [(6, 1.0)]) == [(5, 1 / 61), (6, 1 / 61)]  # ties by id


def test_empty_lists_fuse_to_nothing() -> None:
    assert fuse([], []) == []


def test_vector_literal_is_pgvector_text() -> None:
    assert vector_literal([0.5, -1.0, 1e-9]) == "[0.5,-1,1e-09]"


def test_query_embeddings_get_the_model_instruction() -> None:
    embedder = FakeEmbedder(model="BAAI/bge-small-en-v1.5")
    ModelClient({}, embedder, MemoryLedger()).embed_query("who is luffy")
    assert embedder.calls == [
        ["Represent this sentence for searching relevant passages: who is luffy"]
    ]
    other = FakeEmbedder()
    ModelClient({}, other, MemoryLedger()).embed_query("who is luffy")
    assert other.calls == [["who is luffy"]]
