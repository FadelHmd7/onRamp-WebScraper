"""Save real pages from the three sites as test fixtures.

Run once, politely; tests then use the saved files and never the live sites.

    uv run python scripts/fetch_fixtures.py            # static pages (plain HTTP)
    uv run python scripts/fetch_fixtures.py --render   # JavaScript pages, like a worker

Every URL is checked against the site's robots.txt first (with protego, like
the crawler, so ``*`` wildcards are understood), requests to the same host are
spaced by that site's rate limit, and the User-Agent names this project. The
script writes tests/fixtures/<site>/<name> plus an entry in
tests/fixtures/manifest.json with the URL, date, status and cache headers.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from protego import Protego

USER_AGENT = (
    "onRamp-WebScraper/0.1 "
    "(+https://github.com/FadelHmd7/onRamp-WebScraper; fixture capture for unit tests)"
)
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
MANIFEST = FIXTURES / "manifest.json"

# Seconds between requests to one host (matches config/sites.yaml).
DELAY = {"www.animenewsnetwork.com": 2.0, "anichart.net": 4.0, "www.anisearch.com": 1.0}


@dataclass(frozen=True)
class Page:
    site: str
    name: str
    url: str
    render: bool = False  # True: save the DOM after JavaScript has run


ANN = "https://www.animenewsnetwork.com/encyclopedia/anime.php?id="
PAGES = [
    # Site A: static (Anime News Network encyclopedia)
    Page("ann", "robots.txt", "https://www.animenewsnetwork.com/robots.txt"),
    Page("ann", "anime-one-piece.html", ANN + "836"),
    Page("ann", "anime-detective-conan.html", ANN + "454"),
    # Site C: pagination (aniSearch's anime index, 537 pages)
    Page("anisearch", "robots.txt", "https://www.anisearch.com/robots.txt"),
    Page("anisearch", "index-page-1.html", "https://www.anisearch.com/anime/index/page-1"),
    Page("anisearch", "index-page-537.html", "https://www.anisearch.com/anime/index/page-537"),
    Page("anisearch", "anime-dragon-ball.html", "https://www.anisearch.com/anime/468,dragon-ball"),
    Page("anisearch", "anime-one-piece.html", "https://www.anisearch.com/anime/2227,one-piece"),
    # Site B: JavaScript (AniChart). The raw shell shows why a browser is needed.
    Page("anichart", "robots.txt", "https://anichart.net/robots.txt"),
    Page("anichart", "season-fall-1999.raw.html", "https://anichart.net/Fall-1999"),
    Page("anichart", "season-fall-1999.html", "https://anichart.net/Fall-1999", render=True),
    Page("anichart", "season-winter-1996.html", "https://anichart.net/Winter-1996", render=True),
]


class Polite:
    """robots.txt check and per-host spacing for this script's few requests."""

    def __init__(self) -> None:
        self.robots: dict[str, Protego] = {}
        self.last_request: dict[str, float] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        if parts.path == "/robots.txt":
            return True
        host = parts.netloc
        if host not in self.robots:
            self.wait(host)
            status, _, body = fetch_http(f"{parts.scheme}://{host}/robots.txt")
            # A 4xx robots.txt means everything is allowed; anything else unexpected, nothing.
            if status == 200:
                text = body
            elif 400 <= status < 500:
                text = ""
            else:
                text = "User-agent: *\nDisallow: /"
            self.robots[host] = Protego.parse(text)
        return bool(self.robots[host].can_fetch(url, USER_AGENT))

    def wait(self, host: str) -> None:
        delay = DELAY.get(host, 1.0)
        elapsed = time.monotonic() - self.last_request.get(host, -1e9)
        if elapsed < delay:
            time.sleep(delay - elapsed)
        self.last_request[host] = time.monotonic()


def fetch_http(url: str) -> tuple[int, dict[str, str], str]:
    if urlsplit(url).scheme != "https":
        raise ValueError(f"only https fixture URLs are fetched: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310 - https checked above
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - https checked above
            return response.status, dict(response.headers), response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read().decode("utf-8", "replace")


def fetch_rendered(site_key: str, url: str) -> tuple[int, dict[str, str], str]:
    """Render with the crawler's own BrowserFetcher and the site's sites.yaml settings.

    The saved page is then exactly what a worker sees: the same waits, the same
    scrolling, and only the hosts the site allows.
    """
    from onramp_scraper.crawler.browser import BrowserFetcher  # needs Playwright (--all-extras)
    from onramp_scraper.sites import load_sites

    site = load_sites()[site_key]
    browser = BrowserFetcher(USER_AGENT)
    try:
        result = browser.fetch(
            url,
            site.browser_wait_until,
            site.browser_wait_for,
            site.browser_settle_ms,
            site.browser_hosts or None,
            site.browser_scroll,
        )
    finally:
        browser.close()
    if result.body is None:
        raise RuntimeError(f"{url}: {result.outcome} {result.error}")
    return result.status or 0, result.headers, result.body


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--render", action="store_true", help="fetch only the rendered pages")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    polite = Polite()
    for page in (p for p in PAGES if p.render == args.render):
        if not polite.allowed(page.url):
            print(f"SKIP (robots.txt) {page.url}", file=sys.stderr)
            continue
        polite.wait(urlsplit(page.url).netloc)
        if page.render:
            status, headers, body = fetch_rendered(page.site, page.url)
        else:
            status, headers, body = fetch_http(page.url)
        target = FIXTURES / page.site / page.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
        lower = {k.lower(): v for k, v in headers.items()}
        manifest[f"{page.site}/{page.name}"] = {
            "url": page.url,
            "fetched_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "status": status,
            "rendered": page.render,
            "etag": lower.get("etag"),
            "last_modified": lower.get("last-modified"),
        }
        print(f"{status} {page.site}/{page.name} ({len(body):,} chars)")
    MANIFEST.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
