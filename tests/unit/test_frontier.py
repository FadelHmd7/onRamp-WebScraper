"""Link extraction on saved pages, crawl scope, and the shared seen-set and page budget."""

import threading
from pathlib import Path

import fakeredis
import pytest

from onramp_scraper.crawler.frontier import (
    Frontier,
    Link,
    extract_links,
    in_scope,
    page_nofollow,
)
from onramp_scraper.sites import SiteConfig, load_sites

ROOT = Path(__file__).parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SITES = load_sites(ROOT / "config" / "sites.yaml")


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text("utf-8")


# ---------------------------------------------------------------- link extraction


ANISEARCH_INDEX = "https://www.anisearch.com/anime/index/page-1"
ANN_ONE_PIECE = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836"


def test_anisearch_index_links_to_the_next_page_and_its_shows() -> None:
    links = extract_links(fixture("anisearch/index-page-1.html"), ANISEARCH_INDEX)
    texts = {link.url: link.text for link in links}
    assert texts["https://www.anisearch.com/anime/index/page-2"] in ("2", "Page 2")
    assert "https://www.anisearch.com/anime/index/page-537" in texts  # the last page
    shows = {u for u in texts if "/anime/" in u and "," in u and "/index/" not in u}
    assert len(shows) >= 30


def test_ann_series_links_to_its_movies_and_specials() -> None:
    links = extract_links(fixture("ann/anime-one-piece.html"), ANN_ONE_PIECE)
    texts = {link.url: link.text for link in links}
    movie = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=3708"
    assert texts[movie] == "One Piece: The Movie"


def test_link_text_falls_back_to_image_alt() -> None:
    html = '<a href="/anime/2227,one-piece"><img src="c.jpg" alt="One Piece cover"></a>'
    [link] = extract_links(html, "https://www.anisearch.com/")
    assert (link.url, link.text) == (
        "https://www.anisearch.com/anime/2227,one-piece",
        "One Piece cover",
    )


def test_anisearch_rating_links_are_nofollow() -> None:
    url = "https://www.anisearch.com/anime/2227,one-piece"
    links = extract_links(fixture("anisearch/anime-one-piece.html"), url)
    ratings = [link for link in links if "/ratings/star" in link.url]
    assert ratings and all(link.nofollow for link in ratings)


def test_rendered_anichart_season_links_to_its_shows() -> None:
    links = extract_links(
        fixture("anichart/season-fall-1999.html"), "https://anichart.net/Fall-1999"
    )
    shows = {link.url for link in links if link.url.startswith("https://anilist.co/anime/")}
    assert len(shows) >= 50
    assert "https://anilist.co/anime/21/ONE-PIECE" in shows


def test_raw_anichart_shell_has_no_show_links() -> None:
    """Why site B needs the browser: plain HTML offers nothing to read or follow."""
    links = extract_links(
        fixture("anichart/season-fall-1999.raw.html"), "https://anichart.net/Fall-1999"
    )
    assert not [link for link in links if "anilist.co/anime/" in link.url]


def test_extraction_rules() -> None:
    html = """
      <html><head><base href="https://a.example/docs/"></head><body>
        <a href="intro.html">  Intro
           page </a>
        <a href="intro.html">Intro page</a>
        <a href="#top">Top</a>
        <a href="mailto:x@a.example">Mail</a>
        <a href="https://a.example/page"></a>
        <a href="/x" title="Titled">  </a>
        <a href="/y" rel="NoFollow sponsored">Ad</a>
      </body></html>"""
    links = extract_links(html, "https://a.example/page")
    assert links == [
        Link("https://a.example/docs/intro.html", "Intro page"),  # <base>, text collapsed, once
        # "#top" resolves against <base>, not the page, exactly as a browser does.
        Link("https://a.example/docs/", "Top"),
        Link("https://a.example/x", "Titled"),
        Link("https://a.example/y", "Ad", nofollow=True),
    ]


@pytest.mark.parametrize(
    ("meta", "nofollow"),
    [
        ('<meta name="robots" content="NOARCHIVE,NOCACHE">', False),
        ('<meta name="robots" content="noindex, nofollow">', True),
        ('<meta name="ROBOTS" content="none">', True),
        ('<meta name="onramp-webscraper" content="nofollow">', True),
        ('<meta name="googlebot" content="nofollow">', False),  # not addressed to us
    ],
)
def test_page_meta_nofollow(meta: str, nofollow: bool) -> None:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(f"<html><head>{meta}</head></html>", "lxml")
    assert page_nofollow(soup) is nofollow


# ---------------------------------------------------------------- scope


@pytest.mark.parametrize(
    ("key", "url", "depth", "expected"),
    [
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=3708", 2, True),
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=3708", 3, False),
        ("ann", "https://www.animenewsnetwork.com/encyclopedia/people.php?id=1", 1, False),
        ("anisearch", "https://www.anisearch.com/anime/2227,one-piece", 1, True),
        ("anisearch", "https://www.anisearch.com/anime/index/page-541", 541, False),  # max 540
        ("anisearch", "https://www.anisearch.de/anime/2227,one-piece", 1, False),  # other host
        ("anichart", "https://anichart.net/Fall-1999", 0, True),
        ("anichart", "https://anichart.net/Fall-2000", 1, False),  # seeds only: max_depth 0
        ("anichart", "https://anilist.co/anime/21/ONE-PIECE", 1, False),  # other host
    ],
)
def test_scope(key: str, url: str, depth: int, expected: bool) -> None:
    assert in_scope(SITES[key], url, depth) is expected


# ---------------------------------------------------------------- shared seen-set and budget


def small_site(max_pages: int = 100, max_depth: int = 5) -> SiteConfig:
    return SITES["testsite"].model_copy(update={"max_pages": max_pages, "max_depth": max_depth})


def items(n: int, start: int = 1) -> list[Link]:
    return [Link(f"http://testsite:8000/items/{i}", f"Item {i}") for i in range(start, start + n)]


@pytest.fixture
def redis() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis()


def test_seeds_are_accepted_once(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = SITES["anisearch"]
    seeds = frontier.seed("c1", site)
    assert seeds[0] == ANISEARCH_INDEX
    assert len(seeds) == 5  # the index and the four franchises
    assert frontier.seed("c1", site) == []


def test_a_link_seen_by_one_worker_is_skipped_by_another(redis: fakeredis.FakeRedis) -> None:
    worker_a, worker_b = Frontier(redis), Frontier(redis)
    site = small_site()
    assert len(worker_a.discover("c1", site, items(5), depth=0)) == 5
    assert worker_b.discover("c1", site, items(7), depth=0) == [
        "http://testsite:8000/items/6",
        "http://testsite:8000/items/7",
    ]


def test_each_crawl_has_its_own_seen_set(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = small_site()
    assert len(frontier.discover("full-1", site, items(3), depth=0)) == 3
    assert len(frontier.discover("recrawl-2", site, items(3), depth=0)) == 3  # visits again


def test_depth_limit(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = small_site(max_depth=2)
    assert frontier.discover("c1", site, items(1), depth=1) != []  # children at depth 2
    assert frontier.discover("c1", site, items(1, start=50), depth=2) == []  # would be depth 3


def test_nofollow_links_and_pages_are_not_followed(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = small_site()
    hidden = Link("http://testsite:8000/items/9", "trap", nofollow=True)
    assert frontier.discover("c1", site, [hidden], depth=0) == []
    assert frontier.discover("c1", site, items(3), depth=0, follow=False) == []


def test_out_of_scope_links_are_not_counted(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = small_site()
    outside = [Link("http://testsite:8000/private/x", "p"), Link("https://other.example/", "o")]
    assert frontier.discover("c1", site, outside, depth=0) == []
    assert frontier.accepted_count("c1") == 0


def test_page_budget_is_exact(redis: fakeredis.FakeRedis) -> None:
    frontier = Frontier(redis)
    site = small_site(max_pages=10)
    assert len(frontier.discover("c1", site, items(8), depth=0)) == 8
    assert len(frontier.discover("c1", site, items(8, start=100), depth=0)) == 2
    assert frontier.discover("c1", site, items(5, start=200), depth=0) == []
    assert frontier.accepted_count("c1") == 10


def test_racing_workers_share_one_seen_set_and_budget(redis: fakeredis.FakeRedis) -> None:
    """8 workers find overlapping links at the same moment: each URL is taken once,
    and the budget of 50 holds exactly."""
    site = small_site(max_pages=50)
    accepted: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(8)

    def worker(offset: int) -> None:
        frontier = Frontier(redis)  # one per worker, like separate containers
        start.wait()
        for batch in range(10):
            got = frontier.discover("race", site, items(10, start=batch * 5 + offset), depth=0)
            with lock:
                accepted.extend(got)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(accepted) == 50
    assert len(set(accepted)) == 50  # no URL accepted twice


def test_state_expires(redis: fakeredis.FakeRedis) -> None:
    Frontier(redis).discover("c1", small_site(), items(1), depth=0)
    assert 0 < redis.ttl("crawl:c1:seen") <= 7 * 24 * 3600


def test_crawl_of_saved_index_follows_pagination_only(redis: fakeredis.FakeRedis) -> None:
    """One step of a real crawl: aniSearch index page 1 -> the next index pages, not its shows.

    The first real crawl followed every show and their related shows, and used its
    whole budget after 3 index pages; the index is now walked to the end. Show
    pages are reached only through the franchises' "Relations" boxes.
    """
    site = SITES["anisearch"]
    frontier = Frontier(redis)
    frontier.seed("as", site)
    links = extract_links(fixture("anisearch/index-page-1.html"), ANISEARCH_INDEX, site.follow)
    next_urls = frontier.discover("as", site, links, depth=0)
    # Only rel="next": aniSearch marks its links to other page numbers nofollow,
    # so the index is walked page by page to the end, and no show page is queued.
    assert next_urls == ["https://www.anisearch.com/anime/index/page-2"]


# ---------------------------------------------------------------- follow and depth_limits

ANISEARCH_ONE_PIECE = "https://www.anisearch.com/anime/2227,one-piece"


def test_anisearch_follows_only_a_shows_relations() -> None:
    site = SITES["anisearch"]
    links = extract_links(
        fixture("anisearch/anime-one-piece.html"), ANISEARCH_ONE_PIECE, site.follow
    )
    candidates = Frontier.candidates(site, links, depth=0)
    # The 81 related shows (sequels, movies, specials), not the 20
    # "recommendations" or any other link on the page.
    assert len(candidates) == 81
    assert "https://www.anisearch.com/anime/21911,one-piece-film-god-valley" in candidates
    followable = {link.url for link in links if link.followable}
    assert all(url in followable for url in candidates)
    # Every link is still returned, for the links table.
    assert len(links) > 300


def test_anisearch_index_follows_only_its_next_page() -> None:
    site = SITES["anisearch"]
    links = extract_links(fixture("anisearch/index-page-1.html"), ANISEARCH_INDEX, site.follow)
    assert Frontier.candidates(site, links, depth=0) == [
        "https://www.anisearch.com/anime/index/page-2"
    ]
    # Deep in the index chain, the next page is still in scope.
    assert Frontier.candidates(site, links, depth=500) == [
        "https://www.anisearch.com/anime/index/page-2"
    ]


def test_anisearch_show_pages_stop_two_relations_from_a_franchise() -> None:
    site = SITES["anisearch"]
    show = "https://www.anisearch.com/anime/21911,one-piece-film-god-valley"
    assert in_scope(site, show, 2)
    assert not in_scope(site, show, 3)
    assert in_scope(site, "https://www.anisearch.com/anime/index/page-300", 299)


def test_without_follow_rules_every_link_is_followable() -> None:
    links = extract_links(fixture("anisearch/anime-one-piece.html"), ANISEARCH_ONE_PIECE)
    assert all(link.followable for link in links)


def test_a_follow_selector_may_match_the_anchor_itself_or_a_container() -> None:
    html = (
        '<div id="box"><a href="/a">A</a><p><a href="/b">B</a></p></div>'
        '<a class="go" href="/c">C</a><a href="/d">D</a>'
    )
    links = extract_links(html, "https://demo.example/", ["#box", "a.go"])
    assert {link.url.rsplit("/", 1)[1]: link.followable for link in links} == {
        "a": True,
        "b": True,
        "c": True,
        "d": False,
    }


def test_links_outside_the_follow_area_are_not_candidates() -> None:
    site = SITES["testsite"]
    links = [
        Link("http://testsite:8000/items/1", "in", followable=True),
        Link("http://testsite:8000/items/2", "out", followable=False),
    ]
    assert Frontier.candidates(site, links, depth=0) == ["http://testsite:8000/items/1"]
