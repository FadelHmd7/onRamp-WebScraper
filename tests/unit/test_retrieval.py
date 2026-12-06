"""R5/R7: fusion, the per-site quota and query embeddings, without a database."""

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.answer import site_quota
from onramp_scraper.rag.retrieval import (
    RRF_K,
    Retrieved,
    cap_per_site,
    content_words,
    fuse,
    vector_literal,
)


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


def item(n: int, site: str) -> Retrieved:
    return Retrieved(n, n, 1, f"https://x/{n}", site, "t", ("t",), "t", 1 / (60 + n))


def sites_of(items: list[Retrieved]) -> list[str]:
    return [f"{i.site_key}{i.chunk_id}" for i in items]


def test_the_quota_makes_room_for_other_sites_in_fused_order() -> None:
    fused = [item(1, "a"), item(2, "a"), item(3, "a"), item(4, "a"), item(5, "b"), item(6, "c")]
    assert sites_of(cap_per_site(fused, 4, 2)) == ["a1", "a2", "b5", "c6"]
    assert sites_of(cap_per_site(fused, 4, None)) == ["a1", "a2", "a3", "a4"]


def test_the_quota_never_shortens_the_list() -> None:
    one_site = [item(n, "a") for n in range(1, 6)]
    assert len(cap_per_site(one_site, 4, 2)) == 4  # a single site fills every place
    fused = [item(1, "a"), item(2, "a"), item(3, "a"), item(4, "b")]
    assert sites_of(cap_per_site(fused, 4, 1)) == ["a1", "a2", "a3", "b4"]


def test_site_quota_is_half_the_sources_rounded_up() -> None:
    assert [site_quota(k) for k in (1, 2, 7, 8)] == [1, 1, 4, 4]


SITE_NAMES = ["ann", "Anime News Network", "anisearch", "aniSearch"]


def test_task_words_and_site_names_are_not_content() -> None:
    assert content_words("Compare One Piece's rating on ANN and aniSearch", SITE_NAMES) == (
        "One Piece's rating on and"
    )
    assert content_words("What does Anime News Network say about Naruto?", SITE_NAMES) == (
        "What does say about Naruto?"
    )
    assert content_words('"Pirate King" versus Hokage', SITE_NAMES) == '"Pirate King" Hokage'


def test_a_query_of_only_framing_words_is_kept() -> None:
    assert content_words("compare ANN", SITE_NAMES) == "compare ANN"
    assert content_words("Annie and Hannah", SITE_NAMES) == "Annie and Hannah"  # whole words only
