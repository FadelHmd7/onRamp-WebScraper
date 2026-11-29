"""Required test area 4: HTML cleaning, on saved pages and on small examples."""

from pathlib import Path
from typing import Any

import pytest

from onramp_scraper.processing.clean import CleanedPage, block_text, clean_html
from onramp_scraper.processing.text import collapse
from onramp_scraper.sites import load_sites
from onramp_testsite import content

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SITES = load_sites(ROOT / "config" / "sites.yaml")


def clean_fixture(site: str, name: str) -> CleanedPage:
    config = SITES[site]
    html = (FIXTURES / site / name).read_text("utf-8")
    return clean_html(html, config.title_selector, config.remove)


def kinds(page: CleanedPage) -> list[str]:
    return [b["type"] for b in page.blocks]


# ---------------------------------------------------------------- saved pages


def test_ann_series_page() -> None:
    page = clean_fixture("ann", "anime-one-piece.html")
    assert page.title == "One Piece (TV 1999)"
    assert page.blocks[0] == {"type": "heading", "level": 1, "text": "One Piece (TV 1999)"}
    assert "Genres: adventure, comedy, drama, fantasy" in page.text
    assert "Before he was executed, the legendary Pirate King Gold Roger" in page.text
    assert "table" in kinds(page)  # the releases table
    for clutter in ("USA & Canada", "Have you seen this?", "Newsletter", "Umineko"):
        assert clutter not in page.text, clutter  # region picker, widgets, menus, news sidebar
    assert "Kenji Kodama" not in page.text  # per-episode credits are removed (kept as a field)


def test_ann_page_with_huge_credits_fits_the_document_limit() -> None:
    page = clean_fixture("ann", "anime-detective-conan.html")
    assert page.title == "Detective Conan (TV)"
    assert len(page.text) < 100_000  # 2.2M characters with the credits table


def test_anisearch_show_page() -> None:
    page = clean_fixture("anisearch", "anime-one-piece.html")
    assert page.title == "One Piece (1999)"
    assert page.blocks[:2] == [
        {"type": "heading", "level": 1, "text": "One Piece (1999)"},
        {"type": "paragraph", "text": "ワンピース"},
    ]
    headings = [b["text"] for b in page.blocks if b["type"] == "heading"]
    assert {"Information", "Synopsis", "Characters", "Relations"} <= set(headings)
    for gone in ("Streams", "New Items", "Trailers"):  # shop and media promotions
        assert gone not in headings, gone
    assert "Cookie" not in page.text  # a member name in the contributors sidebar


def test_anisearch_index_page_drops_its_breadcrumb() -> None:
    page = clean_fixture("anisearch", "index-page-1.html")
    assert page.title == "Anime Index"
    assert page.blocks[0]["type"] == "heading"  # not the "Anime > Index" breadcrumb
    assert "Page 1 of 537" in page.text


def test_anichart_rendered_season() -> None:
    page = clean_fixture("anichart", "season-fall-1999.html")
    assert page.title == "AniChart: Fall 1999 Seasonal Chart"
    headings = [b["text"] for b in page.blocks if b["type"] == "heading"]
    assert headings[:2] == ["TV", "TV Short"]
    assert {"Movie", "OVA / ONA / Special"} <= set(headings)
    assert "ONE PIECE" in page.text and "Toei Animation" in page.text
    for clutter in ("requires a modern browser", "Filter", "Loading", "Crunchyroll"):
        assert clutter not in page.text, clutter


def test_anichart_raw_shell_has_no_content() -> None:
    page = clean_fixture("anichart", "season-fall-1999.raw.html")
    assert "ONE PIECE" not in page.text
    assert "Fall 1999" not in page.text


@pytest.mark.parametrize(
    ("site", "name"),
    [
        ("ann", "anime-detective-conan.html"),
        ("anichart", "season-winter-1996.html"),
        ("anisearch", "anime-dragon-ball.html"),
        ("anisearch", "index-page-537.html"),
    ],
)
def test_every_saved_page_cleans_to_titled_structured_blocks(site: str, name: str) -> None:
    page = clean_fixture(site, name)
    assert page.title
    assert "heading" in kinds(page)
    for block in page.blocks:
        assert block_text(block).strip(), block  # no empty blocks
    assert not any(
        tag in page.text for tag in ("<div", "<span", "<a ", "<script")
    )  # text, not markup


# ---------------------------------------------------------------- rules, one at a time


def blocks_of(body: str, **kwargs: Any) -> list[dict[str, Any]]:
    return clean_html(
        f"<html><head><title>T</title></head><body>{body}</body></html>", **kwargs
    ).blocks


def test_scripts_styles_nav_footer_ads_hidden_and_forms_are_removed() -> None:
    blocks = blocks_of(
        """
        <header>Site name</header>
        <nav><a href="/">Home</a></nav>
        <script>var x = 1;</script><style>p { color: red }</style>
        <div class="ad-banner">Buy now</div><div id="sponsored-box">Promo</div>
        <p hidden>secret</p><div aria-hidden="true">icon</div>
        <form><label>Search</label><input><button>Go</button></form>
        <main><p>Real content.</p></main>
        <aside>Related</aside>
        <footer>Copyright</footer>
        """
    )
    assert blocks == [{"type": "paragraph", "text": "Real content."}]


def test_structure_is_kept_in_order() -> None:
    blocks = blocks_of(
        """<main>
          <h1>Title</h1><p>Intro <em>with</em> <a href="/x">a link</a>.</p>
          <h2>List</h2><ol><li>one</li><li>two<ul><li>two-a</li></ul></li></ol>
          <dl><dt>Pages</dt><dd>345</dd></dl>
          <table><tr><th>Field</th><th>Value</th></tr><tr><td>SKU</td><td>A1</td></tr></table>
          <pre>code  line</pre>
          <blockquote>A quote.</blockquote>
        </main>"""
    )
    assert blocks == [
        {"type": "heading", "level": 1, "text": "Title"},
        {"type": "paragraph", "text": "Intro with a link."},
        {"type": "heading", "level": 2, "text": "List"},
        {"type": "list", "ordered": True, "items": ["one", "two", "two-a"]},
        {"type": "list", "ordered": False, "items": ["Pages: 345"]},
        {
            "type": "table",
            "caption": None,
            "header": ["Field", "Value"],
            "rows": [["SKU", "A1"]],
            "row_headers": False,
        },
        {"type": "code", "text": "code  line"},
        {"type": "quote", "text": "A quote."},
    ]


def test_loose_text_in_divs_becomes_paragraphs() -> None:
    blocks = blocks_of("<div>First <span>part</span></div><div><div>Second</div></div>")
    assert blocks == [
        {"type": "paragraph", "text": "First part"},
        {"type": "paragraph", "text": "Second"},
    ]


def test_title_order_of_preference() -> None:
    page = clean_html("<title>Doc</title><nav><h1>Logo</h1></nav><main><h2>Name</h2></main>")
    assert page.title == "Doc"  # the only <h1> was navigation
    page = clean_html(
        "<title>Doc</title><nav><h1>Logo</h1></nav><main><h2 class='n'>Name</h2></main>",
        title_selector="main h2.n",
    )
    assert page.title == "Name"


def test_site_specific_removals() -> None:
    blocks = blocks_of("<p>Keep</p><div class='notice'>Drop</div>", remove=[".notice"])
    assert blocks == [{"type": "paragraph", "text": "Keep"}]


def test_adjacent_duplicates_are_merged() -> None:
    assert blocks_of("<p>Same</p><p>Same</p><p>Other</p><p>Same</p>") == [
        {"type": "paragraph", "text": "Same"},
        {"type": "paragraph", "text": "Other"},
        {"type": "paragraph", "text": "Same"},
    ]


def test_testsite_item_page() -> None:
    page = clean_html(content.layout("x", content.item_body(content.item(7))))
    title = content.item(7).title
    assert page.title == title
    assert "Sponsored" not in page.text and "analytics" not in page.text
    assert "Catalog" not in page.text and "Terms" not in page.text  # nav, footer
    assert [b["text"] for b in page.blocks if b["type"] == "heading"] == [
        title,
        "Summary",
        "Features",
        "Specifications",
        "Related",
    ]


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("  a \n\t b  ", "a b"),
        ("Austen , Brontë .", "Austen, Brontë."),
        ("( 1813 )", "(1813)"),
        ("50 %", "50%"),
    ],
)
def test_collapse(raw: str, clean: str) -> None:
    assert collapse(raw) == clean


def test_text_is_the_plain_text_of_all_blocks() -> None:
    page = clean_html(
        "<main><h1>T</h1><ul><li>a</li><li>b</li></ul>"
        "<table><tr><th>k</th><th>v</th></tr><tr><td>1</td><td>2</td></tr></table></main>"
    )
    assert page.text == "T\na\nb\nk | v\n1 | 2"


def test_inline_hidden_elements_are_dropped() -> None:
    html = """<main><h1>Fall 1999</h1>
      <div class="noscript" style="display: none">Sorry, this site requires a modern browser.</div>
      <p style="color: red; visibility:hidden">Invisible</p>
      <p style="display:block">ONE PIECE</p></main>"""
    page = clean_html(html)
    assert page.text.split() == ["Fall", "1999", "ONE", "PIECE"]
