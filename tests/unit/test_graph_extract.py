"""G4: validating the model's extraction answer, with the fake model."""

import json
from typing import Any

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.graph.extract import (
    ChunkToExtract,
    LlmChunk,
    ask,
    batches,
    facts_from,
    validate_chunk,
)
from onramp_scraper.graph.jobs import wanted
from onramp_scraper.graph.ontology import Mention

CHUNK = (
    "One Piece (TV 1999)\n- [adapted from One Piece (manga)]Related anime:\n"
    "- One Piece: The Movie (2000-03-04, sequel)\n"
    "- One Piece: Strong World Episode 0 (OAV) (2010-04, prequel)\n"
    "Animation Production: Toei Animation"
)
PAGE = Mention("Anime", "One Piece (TV 1999)", year=1999, format="tv")


def _answer(entities: list[dict[str, Any]], relations: list[dict[str, Any]]) -> LlmChunk:
    return LlmChunk.model_validate({"chunk": 1, "entities": entities, "relations": relations})


MOVIE = {"ref": "a1", "type": "Anime", "name": "One Piece: The Movie", "year": 2000}
EPISODE0 = {"ref": "a2", "type": "Anime", "name": "One Piece: Strong World Episode 0"}
TOEI = {"ref": "s1", "type": "Studio", "name": "Toei Animation"}
SEQUEL = {
    "type": "RELATED_TO",
    "source": "page",
    "target": "a1",
    "kind": "sequel",
    "evidence": "One Piece: The Movie (2000-03-04, sequel)",
}


def test_a_valid_answer_is_kept_and_a_prequel_is_stored_reversed() -> None:
    prequel = {
        "type": "RELATED_TO",
        "source": "page",
        "target": "a2",
        "kind": "prequel",
        "evidence": "One Piece: Strong World Episode 0 (OAV) (2010-04, prequel)",
    }
    checked = validate_chunk(_answer([MOVIE, EPISODE0], [SEQUEL, prequel]), CHUNK)
    assert checked.rejections == []
    assert [(r["source"], r["target"], r["qualifier"]) for r in checked.relations] == [
        ("page", "a1", "sequel"),
        ("a2", "page", "sequel"),  # Episode 0 is the prequel: the page is its sequel
    ]


def _reasons(entities: list[dict[str, Any]], relations: list[dict[str, Any]]) -> list[str]:
    return [r.reason for r in validate_chunk(_answer(entities, relations), CHUNK).rejections]


def test_an_unknown_type_is_rejected() -> None:
    character = {"ref": "c1", "type": "Character", "name": "One Piece"}
    likes = {**SEQUEL, "type": "INSPIRED_BY"}
    assert _reasons([character, MOVIE], [likes]) == ["unknown_type", "unknown_type"]


def test_a_relation_in_the_wrong_direction_is_rejected() -> None:
    backwards = {
        "type": "PRODUCED_BY",
        "source": "s1",
        "target": "page",
        "evidence": "Animation Production: Toei Animation",
    }
    checked = validate_chunk(_answer([TOEI], [backwards]), CHUNK)
    assert [r.reason for r in checked.rejections] == ["direction"]
    assert "Studio -> Anime, allowed Anime -> Studio" in checked.rejections[0].detail
    assert checked.relations == []


def test_evidence_or_a_name_not_in_the_chunk_is_rejected() -> None:
    made_up = {**SEQUEL, "evidence": "One Piece: The Movie is a sequel"}
    ghost = {"ref": "a9", "type": "Anime", "name": "Dragon Ball"}
    assert _reasons([MOVIE, ghost], [made_up]) == ["span", "span"]


def test_an_unknown_ref_and_kind_are_rejected() -> None:
    dangling = {**SEQUEL, "target": "a7"}
    odd_kind = {**SEQUEL, "kind": "rival"}
    assert _reasons([MOVIE], [dangling, odd_kind]) == ["unknown_ref", "unknown_kind"]


def test_whitespace_and_case_in_evidence_do_not_matter() -> None:
    loose = {**SEQUEL, "evidence": "one piece:  the movie\n(2000-03-04, sequel)"}
    assert _reasons([MOVIE], [loose]) == []


def _client(*replies: str) -> tuple[ModelClient, FakeChat]:
    chat = FakeChat(list(replies))
    return ModelClient({"extract": chat}, FakeEmbedder(), MemoryLedger()), chat


def _chunk(text_: str, n: int = 0, tokens: int = 100) -> ChunkToExtract:
    return ChunkToExtract(n + 1, n, text_, f"{n:064x}", tokens)


def test_bad_json_rejects_every_chunk_of_the_request() -> None:
    models, _ = _client("not json at all")
    results, rejections = ask(models, PAGE, "ann", [_chunk(CHUNK, 0), _chunk(CHUNK, 1)])
    assert [r.reason for _, r, _ in rejections] == ["bad_json", "bad_json"]
    assert rejections[0][2] == "not json at all"  # the raw answer is kept for the log
    assert all(c.relations == [] for c in results.values())


def test_a_chunk_missing_from_the_answer_is_logged() -> None:
    reply = {"chunks": [{"chunk": 1, "entities": [MOVIE], "relations": [SEQUEL]}]}
    models, chat = _client(json.dumps(reply))
    results, rejections = ask(models, PAGE, "ann", [_chunk(CHUNK, 0), _chunk("Other text", 1)])
    assert [r.reason for _, r, _ in rejections] == ["missing_chunk"]
    assert len(results[f"{0:064x}"].relations) == 1
    prompt = chat.calls[0][0][0]["content"]
    assert "PAGE: One Piece (TV 1999), first released 1999" in prompt
    assert "CHUNK 2:\nOther text" in prompt


def test_batches_keep_requests_small() -> None:
    chunks = [_chunk("x", i, tokens) for i, tokens in enumerate([420, 300, 100, 150, 90, 80])]
    assert [[c.position for c in b] for b in batches(chunks)] == [[0], [1, 2, 3], [4, 5]]


def test_facts_carry_the_chunk_as_evidence() -> None:
    checked = validate_chunk(_answer([MOVIE, TOEI], [SEQUEL]), CHUNK)
    facts = facts_from(checked.cached(), chunk_id=42, page=PAGE)
    assert [(f.type, f.source.name, f.target.name) for f in facts.edges] == [
        ("RELATED_TO", "One Piece (TV 1999)", "One Piece: The Movie")
    ]
    assert facts.edges[0].origin.chunk_id == 42
    unlinked = [n.mention.name for n in facts.nodes if n.origin.span == n.mention.name]
    assert unlinked == ["Toei Animation"]  # an entity with no relation is still a node


def test_only_relation_chunks_are_sent() -> None:
    assert wanted("ann", ["One Piece (TV 1999)"], CHUNK)
    assert not wanted("ann", ["One Piece (TV 1999)"], "Blu-ray (Region A)\nSeason 1 (DVD 3)")
    assert wanted("anisearch", ["One Piece", "Relations"], "Side Story Movie, 1 (2029)")
    assert not wanted("anisearch", ["One Piece", "Characters"], "Luffy")
    assert not wanted("anichart", ["Fall 1999"], "Sequel to X")
