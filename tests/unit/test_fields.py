"""Site-specific fields: exact values from saved pages, and each rule option on small examples."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from onramp_scraper.parsing import parse_html
from onramp_scraper.processing.clean import clean_html
from onramp_scraper.processing.document import build_document
from onramp_scraper.processing.fields import extract_cover, extract_field, extract_fields
from onramp_scraper.sites import CoverRule, FieldRule, load_sites
from onramp_testsite import content

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SITES = load_sites(ROOT / "config" / "sites.yaml")
ANN_ONE_PIECE = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836"


def fields_of(site: str, name: str) -> dict[str, Any]:
    return extract_fields((FIXTURES / site / name).read_text("utf-8"), SITES[site].fields)


# ---------------------------------------------------------------- Anime News Network (static)


def test_ann_series_fields() -> None:
    fields = fields_of("ann", "anime-one-piece.html")
    assert fields["genres"] == ["adventure", "comedy", "drama", "fantasy"]
    assert fields["themes"][:3] == ["developing powers", "fanservice", "fighting"]
    assert "ワンピース (Japanese)" in fields["alternative_titles"]
    assert fields["plot"].startswith("Before he was executed, the legendary Pirate King Gold Roger")
    assert {k: fields[k] for k in ("episodes", "first_aired", "running_time_minutes")} == {
        "episodes": 1179,  # "Episode titles: We have 1179"
        "first_aired": "1999-10-20",
        "running_time_minutes": 25,
    }
    assert fields["rating"] == 7.925  # the Bayesian estimate, out of 10
    assert fields["objectionable_content"] == "Significant"


def test_ann_second_series() -> None:
    fields = fields_of("ann", "anime-detective-conan.html")
    assert fields["alternative_titles"][0] == "Case Closed"  # its English title
    assert fields["genres"] == ["adventure", "comedy", "drama", "mystery", "thriller"]
    assert (fields["episodes"], fields["first_aired"], fields["rating"]) == (
        1206,
        "1996-01-08",
        7.393,
    )


# ---------------------------------------------------------------- AniChart (rendered)


def test_anichart_season_fields() -> None:
    fields = fields_of("anichart", "season-fall-1999.html")
    assert fields["season"] == "Fall 1999"
    assert fields["shows"][:3] == ["ONE PIECE", "HUNTER\u00d7HUNTER", "Initial D SECOND STAGE"]
    assert len(fields["shows"]) == 60  # one per show card, once scrolled into view
    assert {"Toei Animation", "Nippon Animation", "Sunrise"} <= set(fields["studios"])
    assert {"Action", "Adventure", "Comedy"} <= set(fields["genres"])


def test_anichart_season_with_two_of_our_franchises() -> None:
    fields = fields_of("anichart", "season-winter-1996.html")
    assert fields["season"] == "Winter 1996"
    assert {"Dragon Ball GT", "Meitantei Conan"} <= set(fields["shows"])


def test_anichart_raw_shell_has_no_fields() -> None:
    """Plain HTTP gets the empty app shell: no season, no shows."""
    raw = (FIXTURES / "anichart" / "season-fall-1999.raw.html").read_text("utf-8")
    assert extract_fields(raw, SITES["anichart"].fields) == {}


# ---------------------------------------------------------------- aniSearch (pagination)


def test_anisearch_show_fields() -> None:
    fields = fields_of("anisearch", "anime-one-piece.html")
    description = fields.pop("description")
    assert description.startswith("Wealth, power and fame")
    assert fields == {
        "type": "TV-Series",
        "episodes": 1200,
        "status": "On Hold",
        "studio": "Toei Animation Co., Ltd.",
        "season": "Fall 1999",  # the same label as AniChart's season page
        "published": "20.10.1999",
        "main_genres": ["Fighting-Shounen"],
        "genres": [
            "Action",
            "Adventure",
            "Comedy",
            "Drama",
            "Fantasy",
            "Fighting-Shounen",
            "Ganbatte",
        ],
        "rating": 4.18,  # out of 5
        "rating_percent": 84,
    }


def test_anisearch_second_show() -> None:
    fields = fields_of("anisearch", "anime-dragon-ball.html")
    assert (fields["episodes"], fields["status"], fields["published"]) == (
        153,
        "Completed",
        "26.02.1986",
    )
    assert fields["season"] == "Winter 1985/86"  # aniSearch's label for a season across new year


# ---------------------------------------------------------------- all sites


def test_anisearch_index_page_fields() -> None:
    first = fields_of("anisearch", "index-page-1.html")
    assert first["index_page"] == 1
    assert first["listed_shows"][:2] == ["_Summer", "_Summer Specials"]
    assert len(first["listed_shows"]) == 40
    last = fields_of("anisearch", "index-page-537.html")
    assert (last["index_page"], len(last["listed_shows"])) == (537, 16)
    assert not {"type", "episodes", "rating"} & set(first)  # show-page fields stay out


def test_anisearch_show_page_has_no_index_fields() -> None:
    """A show page's recommendations use the same markup as the index; they are not listed."""
    assert not {"index_page", "listed_shows"} & set(fields_of("anisearch", "anime-one-piece.html"))


def test_testsite_fields() -> None:
    item = content.item(4)
    fields = extract_fields(content.layout("x", content.item_body(item)), SITES["testsite"].fields)
    assert fields == {"price": float(item.price), "sku": item.sku}  # "$42.15" -> 42.15


@pytest.mark.parametrize(
    ("site", "name", "url"),
    [
        ("ann", "anime-one-piece.html", ANN_ONE_PIECE),
        ("anichart", "season-fall-1999.html", "https://anichart.net/Fall-1999"),
        ("anisearch", "anime-one-piece.html", "https://www.anisearch.com/anime/2227,one-piece"),
    ],
)
def test_extracted_fields_pass_the_document_schema(site: str, name: str, url: str) -> None:
    config = SITES[site]
    html = (FIXTURES / site / name).read_text("utf-8")
    fields = extract_fields(html, config.fields)  # before cleaning, which changes nothing here
    page = clean_html(html, config.title_selector, config.remove)
    doc = build_document(
        page, url=url, site=config, version=1, crawled_at=datetime.now(UTC), fields=fields
    )
    assert doc.fields == fields


# ---------------------------------------------------------------- rule options, one at a time


def field(html: str, **rule: Any) -> Any:
    return extract_field(parse_html(html), FieldRule(**rule))


def test_text_of_the_first_match_with_a_value() -> None:
    html = "<p class='a'> </p><p class='a'>  Two \n words </p><p class='a'>Three</p>"
    assert field(html, selector="p.a") == "Two words"


def test_missing_field_is_none() -> None:
    assert field("<p>x</p>", selector="span.price") is None
    assert extract_fields("<p>x</p>", {"price": FieldRule(selector="span.price")}) == {}


def test_attribute_and_class_list() -> None:
    html = "<a href='/x' class='star-rating Four'>link</a>"
    assert field(html, selector="a", attr="href") == "/x"
    assert field(html, selector="a", attr="class") == "star-rating Four"
    assert field(html, selector="a", attr="class", pattern=r"star-rating (\w+)") == "Four"
    assert field(html, selector="a", attr="title") is None


def test_many_keeps_order_and_drops_empty_and_repeated_values() -> None:
    html = "<li>b</li><li></li><li>a</li><li>b</li>"
    assert field(html, selector="li", many=True) == ["b", "a"]
    assert field("<p>x</p>", selector="li", many=True) is None


def test_key_value_pairs() -> None:
    html = """
      <div class="c"><b>Genre:</b><i>novel</i></div>
      <div class="c"><b>Genre:</b><i>ignored, first wins</i></div>
      <div class="c"><b>Pages</b><i>345</i></div>
      <div class="c"><b>No value</b></div>"""
    assert field(html, selector=".c", key="b", value="i") == {"Genre": "novel", "Pages": "345"}


@pytest.mark.parametrize(
    ("text", "rule", "expected"),
    [
        ("£51.77", {"pattern": r"(\d+(?:\.\d+)?)", "type": "float"}, 51.77),
        ("In stock (22 available)", {"pattern": r"\((\d+) available\)", "type": "int"}, 22),
        ("1,234 words", {"pattern": r"[\d,]+", "type": "int"}, 1234),  # whole match, no group
        ("£51.77", {"pattern": r"^\D+"}, "£"),
        ("Out of stock", {"pattern": r"\((\d+) available\)", "type": "int"}, None),
        ("n/a", {"type": "int"}, None),
        ("12.5", {"type": "int"}, None),  # not silently truncated
        ("n/a", {"type": "float"}, None),
        ("-3", {"type": "int"}, -3),
    ],
)
def test_pattern_and_type(text: str, rule: dict[str, Any], expected: Any) -> None:
    assert field(f"<p>{text}</p>", selector="p", **rule) == expected


@pytest.mark.parametrize(
    ("rule", "error"),
    [
        ({"pattern": "(unclosed"}, "invalid regex"),
        ({"pattern": "(a)(b)"}, "use at most one"),
        ({"many": True, "type": "int"}, "type applies to single values"),
        ({"key": "b", "value": "i", "type": "float"}, "type applies to single values"),
        ({"key": "b"}, "key and value must be given together"),
        ({"type": "date"}, "type"),
    ],
)
def test_bad_rules_are_refused_at_startup(rule: dict[str, Any], error: str) -> None:
    with pytest.raises(ValidationError, match=error):
        FieldRule(selector="p", **rule)


# ---------------------------------------------------------------- cover images


def cover_of(site: str, name: str, url: str) -> str | None:
    soup = parse_html((FIXTURES / site / name).read_text("utf-8"))
    return extract_cover(soup, SITES[site].cover, url)


def test_ann_cover_is_the_picture_box_made_absolute() -> None:
    url = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=454"
    assert cover_of("ann", "anime-detective-conan.html", url) == (
        "https://cdn.animenewsnetwork.com/thumbnails/fit200x200/encyc/A454-1482.jpg"
    )


def test_ann_entry_without_a_picture_has_no_cover() -> None:
    assert cover_of("ann", "anime-one-piece.html", ANN_ONE_PIECE) is None


def test_anisearch_show_cover_but_not_the_index_logo() -> None:
    show = "https://www.anisearch.com/anime/2227,one-piece"
    assert cover_of("anisearch", "anime-one-piece.html", show) == (
        "https://cdn.anisearch.com/images/anime/cover/2/2227_600.webp"
    )
    index = "https://www.anisearch.com/anime/index/page-1"
    assert cover_of("anisearch", "index-page-1.html", index) is None


def test_sites_without_covers() -> None:
    assert SITES["anichart"].cover is None  # a season page shows many shows
    assert extract_cover(parse_html("<img src='/a.jpg'>"), None, "https://x.test/") is None


@pytest.mark.parametrize(
    ("src", "expected"),
    [
        ("/img/a.jpg", "https://x.test/img/a.jpg"),
        ("//cdn.x.test/a.jpg", "https://cdn.x.test/a.jpg"),
        ("  https://cdn.x.test/b.webp ", "https://cdn.x.test/b.webp"),
        ("data:image/png;base64,AAAA", None),
        ("javascript:alert(1)", None),
        ("", None),
        ("https://x.test/" + "a" * 2000, None),
    ],
)
def test_cover_url_is_absolute_http_or_nothing(src: str, expected: str | None) -> None:
    soup = parse_html(f'<div class="c"><img src="{src}"></div>')
    assert extract_cover(soup, CoverRule(selector=".c img"), "https://x.test/show/1") == expected
