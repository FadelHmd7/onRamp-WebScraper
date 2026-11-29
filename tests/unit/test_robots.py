"""Required test area 2: robots.txt checks, against saved robots.txt files."""

import threading
from pathlib import Path

import fakeredis
import pytest

from onramp_scraper.crawler import robots as robots_module
from onramp_scraper.crawler.robots import RobotsChecker, RobotsFile, RobotsPolicy, robots_url

FIXTURES = Path(__file__).parents[1] / "fixtures"
UA = "onRamp-WebScraper/0.1 (+https://github.com/FadelHmd7/onRamp-WebScraper; contact: x@y.z)"


def saved(site: str) -> RobotsFile:
    return RobotsFile(200, (FIXTURES / site / "robots.txt").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- rules from real files


ANN = "https://www.animenewsnetwork.com"


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (f"{ANN}/encyclopedia/anime.php?id=836", True),
        (f"{ANN}/encyclopedia/anime-list.php", False),  # Disallow: /encyclopedia/anime-
        (f"{ANN}/encyclopedia/search/name?q=naruto", False),
        (f"{ANN}/encyclopedia/releases.php?id=1&sort=date", False),  # ...releases.php?*sort=
        (f"{ANN}/encyclopedia/reports.php?id=155", False),
        (f"{ANN}/search?q=conan", False),
    ],
)
def test_ann_rules(url: str, allowed: bool) -> None:
    assert RobotsPolicy(saved("ann")).can_fetch(url, UA) is allowed


def test_ann_crawl_delay_after_a_blank_line_still_counts() -> None:
    """ANN's "Crawl-delay: 2" sits after a blank line, still in the "*" group."""
    assert RobotsPolicy(saved("ann")).crawl_delay(UA) == 2.0


def test_ann_named_bot_gets_its_own_group() -> None:
    policy = RobotsPolicy(saved("ann"))
    assert (
        policy.can_fetch(f"{ANN}/encyclopedia/anime.php?id=836", "Domain Re-Animator Bot") is False
    )


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://www.anisearch.com/anime/index/page-537", True),
        ("https://www.anisearch.com/anime/2227,one-piece", True),
        ("https://www.anisearch.com/usercp/settings", False),
        ("https://www.anisearch.com/redirect/123", False),
    ],
)
def test_anisearch_rules_for_our_agent(url: str, allowed: bool) -> None:
    assert RobotsPolicy(saved("anisearch")).can_fetch(url, UA) is allowed


def test_anisearch_blocks_named_ai_crawlers_but_not_us() -> None:
    policy = RobotsPolicy(saved("anisearch"))
    url = "https://www.anisearch.com/anime/2227,one-piece"
    assert policy.can_fetch(url, "CCBot") is False
    assert policy.can_fetch(url, UA) is True


def test_anichart_serves_its_app_page_as_robots_txt() -> None:
    """anichart.net answers /robots.txt with its HTML app shell: no rules at all."""
    body = (FIXTURES / "anichart" / "robots.txt").read_text(encoding="utf-8")
    assert body.lstrip().lower().startswith("<!doctype html")
    policy = RobotsPolicy(saved("anichart"))
    assert policy.can_fetch("https://anichart.net/Fall-1999", UA) is True
    assert policy.crawl_delay(UA) is None


def test_wildcard_and_longest_match() -> None:
    policy = RobotsPolicy(
        RobotsFile(
            200,
            "User-agent: *\nDisallow: /private/\nAllow: /private/open/\nDisallow: /*.pdf$\n",
        )
    )
    assert policy.can_fetch("https://a.example/private/x", UA) is False
    assert policy.can_fetch("https://a.example/private/open/x", UA) is True  # longer rule wins
    assert policy.can_fetch("https://a.example/docs/file.pdf", UA) is False
    assert policy.can_fetch("https://a.example/docs/file.pdf?v=2", UA) is True  # "$" anchors


def test_testsite_private_is_disallowed() -> None:
    from onramp_testsite.app import ROBOTS_TXT

    policy = RobotsPolicy(RobotsFile(200, ROBOTS_TXT))
    assert policy.can_fetch("http://testsite:8000/private/secret", UA) is False
    assert policy.can_fetch("http://testsite:8000/items/1", UA) is True


# ---------------------------------------------------------------- fetch status meaning


@pytest.mark.parametrize(
    ("status", "allowed"),
    [
        (404, True),  # unavailable: no rules, allow all
        (403, True),
        (500, False),  # unreachable: disallow all
        (503, False),
        (0, False),  # network error
    ],
)
def test_status_without_rules(status: int, allowed: bool) -> None:
    policy = RobotsPolicy(RobotsFile(status))
    assert policy.can_fetch("https://a.example/anything", UA) is allowed
    assert policy.crawl_delay(UA) is None


def test_robots_txt_itself_is_always_fetchable() -> None:
    policy = RobotsPolicy(RobotsFile(200, "User-agent: *\nDisallow: /\n"))
    assert policy.can_fetch("https://a.example/robots.txt", UA) is True
    assert policy.can_fetch("https://a.example/", UA) is False


def test_robots_url_keeps_scheme_and_port() -> None:
    assert robots_url("http://testsite:8000/items/1?x=1") == "http://testsite:8000/robots.txt"
    assert robots_url(f"{ANN}/encyclopedia/anime.php?id=1") == f"{ANN}/robots.txt"


# ---------------------------------------------------------------- shared cache


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class CountingFetch:
    def __init__(self, result: RobotsFile) -> None:
        self.result = result
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def __call__(self, url: str, user_agent: str) -> RobotsFile:
        with self.lock:
            self.calls.append(url)
        return self.result


@pytest.fixture
def redis() -> fakeredis.FakeRedis:
    return fakeredis.FakeRedis()


def test_two_workers_share_one_fetch(redis: fakeredis.FakeRedis) -> None:
    fetch = CountingFetch(saved("ann"))
    worker_a = RobotsChecker(redis, UA, fetch=fetch)
    worker_b = RobotsChecker(redis, UA, fetch=fetch)  # separate process, same Redis
    assert worker_a.allowed(f"{ANN}/encyclopedia/anime.php?id=1") is True
    assert worker_b.allowed(f"{ANN}/search?q=x") is False
    assert fetch.calls == [f"{ANN}/robots.txt"]


def test_concurrent_workers_fetch_once(redis: fakeredis.FakeRedis) -> None:
    fetch = CountingFetch(saved("ann"))
    checkers = [RobotsChecker(redis, UA, fetch=fetch) for _ in range(8)]
    threads = [
        threading.Thread(target=c.allowed, args=(f"{ANN}/encyclopedia/anime.php?id=1",))
        for c in checkers
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(fetch.calls) == 1


def test_each_host_has_its_own_rules(redis: fakeredis.FakeRedis) -> None:
    def fetch(url: str, user_agent: str) -> RobotsFile:
        return saved("ann") if "animenewsnetwork" in url else RobotsFile(404)

    checker = RobotsChecker(redis, UA, fetch=fetch)
    assert checker.allowed(f"{ANN}/search") is False
    assert checker.allowed("https://other.example/search") is True


def test_unreachable_result_expires_quickly(redis: fakeredis.FakeRedis) -> None:
    fetch = CountingFetch(RobotsFile(503))
    clock = FakeClock()
    checker = RobotsChecker(redis, UA, fetch=fetch, clock=clock)
    assert checker.allowed("https://a.example/x") is False
    ttl = redis.ttl("robots:https://a.example/robots.txt")
    assert 0 < ttl <= robots_module.ERROR_TTL


def test_good_result_is_cached_for_a_day(redis: fakeredis.FakeRedis) -> None:
    checker = RobotsChecker(redis, UA, fetch=CountingFetch(saved("ann")))
    checker.allowed(f"{ANN}/encyclopedia/anime.php?id=1")
    ttl = redis.ttl(f"robots:{ANN}/robots.txt")
    assert robots_module.ERROR_TTL < ttl <= robots_module.CACHE_TTL


def test_local_copy_is_refreshed_from_redis(redis: fakeredis.FakeRedis) -> None:
    clock = FakeClock()
    checker = RobotsChecker(redis, UA, fetch=CountingFetch(RobotsFile(404)), clock=clock)
    assert checker.allowed("https://a.example/x") is True
    # Another worker stores stricter rules; this worker sees them after LOCAL_TTL.
    redis.set(
        "robots:https://a.example/robots.txt",
        '{"status": 200, "body": "User-agent: *\\nDisallow: /\\n"}',
    )
    assert checker.allowed("https://a.example/x") is True  # still the local copy
    clock.now += robots_module.LOCAL_TTL + 1
    assert checker.allowed("https://a.example/x") is False
