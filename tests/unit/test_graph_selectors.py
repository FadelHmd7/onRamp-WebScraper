from typing import Any

from onramp_scraper.graph.ontology import Extraction, Fact
from onramp_scraper.graph.selectors import anichart_facts, anisearch_facts, ann_facts


def _edges(facts: Extraction) -> set[tuple[str, str, str, str]]:
    return {(f.type, f.source.name, f.target.name, f.qualifier) for f in facts.edges}


def _p(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "text": text}


def _h(text: str, level: int) -> dict[str, Any]:
    return {"type": "heading", "level": level, "text": text}


def test_ann_staff_genres_and_franchise() -> None:
    fields = {
        "first_aired": "1999-10-20",
        "alternative_titles": ["ワンピース (Japanese)", "One Piece: Wan Pīsu (Chinese (Taiwan))"],
        "staff": {"Director": "Aya Komaki", "Original Manga": "Eiichirō Oda"},
        "genres": ["adventure"],
        "themes": ["pirates"],
    }
    blocks = [
        _p("One Piece (TV 1999)"),
        {"type": "list", "items": ["[adapted from One Piece (manga)]Related anime:", "X (2000)"]},
    ]
    facts = ann_facts("One Piece (TV 1999)", blocks, fields)
    work = facts.nodes[0].mention
    assert (work.name, work.year, work.format) == ("One Piece (TV 1999)", 1999, "tv")
    assert work.aliases == ("ワンピース", "One Piece: Wan Pīsu")
    assert _edges(facts) == {
        ("WORKED_ON", "Aya Komaki", "One Piece (TV 1999)", "Director"),
        ("WORKED_ON", "Eiichirō Oda", "One Piece (TV 1999)", "Original Manga"),
        ("HAS_GENRE", "One Piece (TV 1999)", "adventure", ""),
        ("HAS_GENRE", "One Piece (TV 1999)", "pirates", ""),
        ("PART_OF", "One Piece (TV 1999)", "One Piece", ""),
        ("CREATED", "Eiichirō Oda", "One Piece", ""),
    }
    director = next(f for f in facts.edges if f.qualifier == "Director")
    assert (director.origin.field, director.origin.span) == ("staff", "Director: Aya Komaki")
    part_of = next(f for f in facts.edges if f.type == "PART_OF")
    assert part_of.origin.span == "adapted from One Piece (manga)"


def test_ann_year_from_the_title_when_no_air_date() -> None:
    facts = ann_facts("Naruto (OAV 2023)", [], {})
    assert facts.nodes[0].mention.year == 2023
    assert facts.edges == []


def test_anisearch_show_page() -> None:
    fields = {
        "type": "TV-Series",
        "published": "07.02.1996",
        "season": "Winter 1995/96",
        "studio": "Toei Animation Co., Ltd.",
        "main_genres": ["Action"],
        "genres": ["Fighting-Shounen"],
    }
    facts = anisearch_facts("Dragon Ball GT (1996)", fields)
    work = facts.nodes[0].mention
    assert (work.year, work.format) == (1996, "tv")
    assert _edges(facts) == {
        ("PRODUCED_BY", "Dragon Ball GT (1996)", "Toei Animation Co., Ltd.", ""),
        ("AIRED_IN", "Dragon Ball GT (1996)", "Winter 1995/96", ""),
        ("HAS_GENRE", "Dragon Ball GT (1996)", "Action", ""),
        ("HAS_GENRE", "Dragon Ball GT (1996)", "Fighting-Shounen", ""),
    }


def test_anisearch_index_pages_give_nothing() -> None:
    assert anisearch_facts("Anime index", {"index_page": 3}).edges == []


def test_anichart_cards() -> None:
    blocks = [
        _h("TV", 2),
        _h("ONE PIECE", 3),
        _p("Toei Animation"),
        _p("Aired on"),
        _p("October 20, 1999"),
        _p("Sequel to MONSTERS"),
        _p("87%"),
        _p("Gold Roger was known as the Pirate King …"),
        _p("Action"),
        _p("Adventure"),
        _h("No Studio Show", 3),
        _p("13 Episodes aired on"),
        _p("October 2, 1999"),
        _p("Prequel to Later Show"),
        _h("Leftovers", 2),
        _h("Old Show", 3),
        _p("Sunrise"),
        _p("April 1, 1998"),
    ]
    facts = anichart_facts(blocks, {"season": "Fall 1999"})
    assert _edges(facts) == {
        ("PRODUCED_BY", "ONE PIECE", "Toei Animation", ""),
        ("AIRED_IN", "ONE PIECE", "Fall 1999", ""),
        ("HAS_GENRE", "ONE PIECE", "Action", ""),
        ("HAS_GENRE", "ONE PIECE", "Adventure", ""),
        ("RELATED_TO", "MONSTERS", "ONE PIECE", "sequel"),  # ONE PIECE is the sequel
        ("AIRED_IN", "No Studio Show", "Fall 1999", ""),
        ("RELATED_TO", "No Studio Show", "Later Show", "sequel"),  # Later Show is the sequel
        ("PRODUCED_BY", "Old Show", "Sunrise", ""),  # a leftover: not AIRED_IN this season
    }
    years = {n.mention.name: n.mention.year for n in facts.nodes if n.mention.type == "Anime"}
    assert years["ONE PIECE"] == 1999 and years["Old Show"] == 1998
    assert years["MONSTERS"] is None  # named without a year: resolved later
    relation: Fact = next(f for f in facts.edges if f.source.name == "MONSTERS")
    assert (relation.origin.field, relation.origin.span) == ("card", "Sequel to MONSTERS")
