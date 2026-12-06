"""R2: the structure-aware chunker, on small built documents and on saved pages of every site."""

import itertools
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from onramp_scraper.parsing import parse_html
from onramp_scraper.processing.clean import clean_site_page
from onramp_scraper.processing.fields import extract_fields
from onramp_scraper.rag.chunker import (
    PATH_SEPARATOR,
    SETTINGS,
    ChunkDraft,
    ChunkSetting,
    SourceDocument,
    chunk_document,
    count_tokens,
)
from onramp_scraper.sites import SiteConfig, load_sites

FIXTURES = Path(__file__).parents[1] / "fixtures"
PAGES = sorted(
    p.relative_to(FIXTURES).as_posix()
    for p in FIXTURES.glob("*/*.html")
    if not p.name.endswith(".raw.html")
)
TINY = ChunkSetting("tiny", max_tokens=40, overlap_tokens=10)


def doc(blocks: list[dict[str, Any]], fields: dict[str, Any] | None = None) -> SourceDocument:
    return SourceDocument(
        page_id=7,
        version_id=70,
        version=3,
        url="http://testsite:8000/items/7",
        site_key="testsite",
        title="Book",
        blocks=blocks,
        fields=fields or {},
    )


def heading(level: int, text: str) -> dict[str, Any]:
    return {"type": "heading", "level": level, "text": text}


def para(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "text": text}


def body(chunk: ChunkDraft) -> str:
    """The chunk's text without its heading-path line."""
    return chunk.text.split("\n", 1)[1]


# ---------------------------------------------------------------- rules


def test_small_blocks_merge_into_one_chunk_with_the_heading_path() -> None:
    chunks = chunk_document(
        doc([heading(1, "Book"), heading(2, "Plot"), para("One."), para("Two.")]),
        SETTINGS["small"],
    )
    assert len(chunks) == 1
    assert chunks[0].heading_path == ("Book", "Plot")
    assert chunks[0].text == "Book > Plot\nOne.\nTwo."
    assert (chunks[0].page_id, chunks[0].version_id, chunks[0].version) == (7, 70, 3)
    assert chunks[0].url == "http://testsite:8000/items/7" and chunks[0].setting == "small"


def test_chunks_never_cross_a_top_level_heading() -> None:
    chunks = chunk_document(
        doc([heading(2, "Plot"), para("One."), heading(2, "Cast"), para("Two.")]),
        SETTINGS["large"],
    )
    assert [c.heading_path for c in chunks] == [("Book", "Plot"), ("Book", "Cast")]


def test_deeper_headings_stay_inside_a_section_as_text() -> None:
    blocks = [heading(2, "TV"), heading(3, "Show A"), para("Fact a."), heading(3, "Show B")]
    chunks = chunk_document(doc([*blocks, para("Fact b.")]), SETTINGS["small"])
    assert len(chunks) == 1
    assert chunks[0].heading_path == ("Book", "TV")  # only what every block sits under
    assert body(chunks[0]) == "Show A\nFact a.\nShow B\nFact b."


def test_a_card_that_fits_is_never_cut_and_keeps_its_name() -> None:
    cards = []
    for n in range(6):
        cards += [
            heading(3, f"Show {n}"),
            para(f"Studio {n} made it in {1990 + n}."),
            para("x " * 8),
        ]
    chunks = chunk_document(doc([heading(2, "TV"), *cards]), TINY)
    for chunk in chunks:
        assert body(chunk).startswith("Show "), chunk.text
    assert chunks[0].heading_path == ("Book", "TV", "Show 0")


def test_a_heading_never_ends_a_chunk() -> None:
    blocks = [heading(2, "S"), para("word " * 25), heading(3, "Next"), para("word " * 25)]
    chunks = chunk_document(doc(blocks), TINY)
    for chunk in chunks:
        assert body(chunk).split("\n")[-1] != "Next"


def test_long_text_splits_on_sentences_with_overlap() -> None:
    sentences = [f"Sentence number {n} says something." for n in range(20)]
    chunks = chunk_document(doc([para(" ".join(sentences))]), TINY)
    assert len(chunks) > 2
    for chunk in chunks:
        assert chunk.token_count <= TINY.max_tokens
        assert body(chunk).endswith(".")  # whole sentences only
    for before, after in itertools.pairwise(chunks):
        assert body(before).split(". ")[-1] in body(after)  # the last sentence repeats
    joined = " ".join(body(c) for c in chunks)
    assert all(s in joined for s in sentences)


def test_a_sentence_longer_than_the_budget_is_cut_between_words() -> None:
    words = [f"w{n}" for n in range(100)]
    chunks = chunk_document(doc([para(" ".join(words))]), TINY)
    assert len(chunks) > 1
    assert [w for c in chunks for w in body(c).split()] == words  # no overlap without sentences


def test_lists_split_between_items() -> None:
    items = [f"Item {n} with a few words" for n in range(30)]
    chunks = chunk_document(doc([{"type": "list", "ordered": False, "items": items}]), TINY)
    assert len(chunks) > 1
    lines = [line for c in chunks for line in body(c).split("\n")]
    assert lines == [f"- {i}" for i in items]


def test_tables_split_between_rows_and_repeat_the_header() -> None:
    table = {
        "type": "table",
        "caption": "Episodes",
        "header": ["No.", "Title"],
        "rows": [[str(n), f"Episode title {n}"] for n in range(40)],
        "row_headers": False,
    }
    chunks = chunk_document(doc([table]), TINY)
    assert len(chunks) > 1
    rows = []
    for chunk in chunks:
        lines = body(chunk).split("\n")
        assert lines[:2] == ["Episodes", "No. | Title"]
        rows += lines[2:]
    assert rows == [f"{n} | Episode title {n}" for n in range(40)]


def test_fields_become_a_facts_section() -> None:
    fields = {"genres": ["Action", "Comedy"], "staff": {"Director": "Ann"}, "rating": 7.5}
    chunks = chunk_document(doc([para("Text.")], fields), SETTINGS["small"], ["staff", "rating"])
    assert chunks[-1].heading_path == ("Book", "Facts")
    assert body(chunks[-1]) == "- Staff: Director: Ann\n- Rating: 7.5"
    assert "Genres" not in chunks[-1].text  # not listed in index_fields


def test_empty_documents_have_no_chunks() -> None:
    assert chunk_document(doc([]), SETTINGS["small"]) == []
    assert chunk_document(doc([heading(1, "Book"), heading(2, "Empty")]), SETTINGS["small"]) == []


def test_content_hash_follows_the_text() -> None:
    a, b = (chunk_document(doc([para(t)]), SETTINGS["small"])[0] for t in ("Same.", "Other."))
    again = chunk_document(doc([para("Same.")]), SETTINGS["small"])[0]
    assert a.content_hash == again.content_hash != b.content_hash
    assert len(a.content_hash) == 64


# ---------------------------------------------------------------- saved pages


@cache
def sites() -> dict[str, SiteConfig]:
    return load_sites(Path("config/sites.yaml"))


@cache
def saved(page: str) -> tuple[SourceDocument, SiteConfig]:
    site = sites()[page.split("/")[0]]
    html = (FIXTURES / page).read_text(encoding="utf-8")
    cleaned = clean_site_page(html, site)
    fields = extract_fields(parse_html(html), site.fields)
    source = SourceDocument(1, 10, 2, f"https://example/{page}", site.key, cleaned.title,
                            cleaned.blocks, fields)  # fmt: skip
    return source, site


@pytest.mark.parametrize("setting", sorted(SETTINGS))
@pytest.mark.parametrize("page", PAGES)
def test_saved_pages_chunk_validly(page: str, setting: str) -> None:
    source, site = saved(page)
    chunks = chunk_document(source, SETTINGS[setting], site.index_fields)
    assert chunks, page
    assert [c.position for c in chunks] == list(range(len(chunks)))
    top_level = min((b["level"] for b in source.blocks[1:] if b["type"] == "heading"), default=0)
    top = {
        b["text"] for b in source.blocks[1:] if b["type"] == "heading" and b["level"] == top_level
    }
    for chunk in chunks:
        assert (chunk.page_id, chunk.version_id, chunk.version) == (1, 10, 2)
        assert chunk.url == source.url and chunk.site_key == site.key
        assert chunk.heading_path[0] == source.title
        assert chunk.text.startswith(PATH_SEPARATOR.join(chunk.heading_path) + "\n")
        assert chunk.token_count == count_tokens(chunk.text) <= SETTINGS[setting].max_tokens
        # Never across a top-level heading: none appears inside a chunk's body.
        assert not top & set(body(chunk).split("\n")), chunk.text


@pytest.mark.parametrize("page", PAGES)
def test_saved_tables_are_never_split_mid_row(page: str) -> None:
    source, site = saved(page)
    for setting in SETTINGS.values():
        texts = [c.text for c in chunk_document(source, setting, site.index_fields)]
        for table in (b for b in source.blocks if b["type"] == "table"):
            for row in table["rows"]:
                if any(row):
                    line = " | ".join(row)
                    assert any(line in t.split("\n") for t in texts), line


@pytest.mark.parametrize("page", PAGES)
def test_saved_pages_lose_no_text(page: str) -> None:
    """Every paragraph's words are somewhere in the chunks, in both settings."""
    source, _site = saved(page)
    for setting in SETTINGS.values():
        words = set(" ".join(c.text for c in chunk_document(source, setting)).split())
        for block in source.blocks:
            if block["type"] == "paragraph":
                assert set(block["text"].split()) <= words


def test_small_setting_makes_more_chunks_than_large() -> None:
    source, site = saved("ann/anime-one-piece.html")
    small = chunk_document(source, SETTINGS["small"], site.index_fields)
    large = chunk_document(source, SETTINGS["large"], site.index_fields)
    assert len(small) > len(large) * 1.5


def test_ann_staff_is_in_the_chunks() -> None:
    """The cleaner removes ANN's credits table; the staff field brings it back."""
    source, site = saved("ann/anime-one-piece.html")
    chunks = chunk_document(source, SETTINGS["small"], site.index_fields)
    facts = [c for c in chunks if c.heading_path[-1] == "Facts"]
    assert any("Staff: Director:" in c.text for c in facts)


def test_anichart_cards_keep_their_show_name() -> None:
    source, site = saved("anichart/season-fall-1999.html")
    chunks = chunk_document(source, SETTINGS["small"], site.index_fields)
    one_piece = next(c for c in chunks if "Gold Roger" in c.text)
    assert "ONE PIECE" in one_piece.text
