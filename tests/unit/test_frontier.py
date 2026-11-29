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


def test_crawl_of_saved_index_follows_pagination_and_shows(redis: fakeredis.FakeRedis) -> None:
    """One step of a real crawl: aniSearch index page 1 -> page 2 and the show pages."""
    site = SITES["anisearch"]
    frontier = Frontier(redis)
    frontier.seed("as", site)
    links = extract_links(fixture("anisearch/index-page-1.html"), ANISEARCH_INDEX)
    next_urls = frontier.discover("as", site, links, depth=0)
    assert "https://www.anisearch.com/anime/index/page-2" in next_urls
    shows = [u for u in next_urls if "/index/" not in u]
    assert len(shows) >= 30
    assert all(u.startswith("https://www.anisearch.com/anime/") for u in next_urls)
    assert not [u for u in next_urls if "?" in u]  # no filtered or sorted views
    assert not [u for u in shows if u.count("/") > 4]  # a show's page, never its sub-pages
