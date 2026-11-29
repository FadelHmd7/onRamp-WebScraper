# Test fixtures

Real pages saved once from each site, so unit tests never touch a live site. `manifest.json` records each file's source URL, fetch time, HTTP status and cache headers (`ETag`, `Last-Modified`).

| Folder | Site | Role |
| --- | --- | --- |
| `ann/` | www.animenewsnetwork.com | A, static. Encyclopedia pages for One Piece and Detective Conan; `robots.txt` with `Crawl-delay: 2`. |
| `anichart/` | anichart.net | B, JavaScript. `*.raw.html` is the empty app shell plain HTTP gets; the other pages are rendered in Chromium, scrolled to the end. Its `robots.txt` is the app's HTML page (no rules). |
| `anisearch/` | www.anisearch.com | C, pagination. The first and last of 537 index pages, and the Dragon Ball and One Piece pages. |

Regenerate with `scripts/fetch_fixtures.py` (see its docstring). It checks `robots.txt`, spaces requests by each site's rate limit and identifies itself in the User-Agent. JavaScript pages are rendered by the crawler's own `BrowserFetcher` with the site's `sites.yaml` settings, so a saved page is exactly what a worker sees. Only regenerate when a test needs a new page: tests are written against these exact files.

```
uv sync --all-extras && uv run playwright install chromium
uv run python scripts/fetch_fixtures.py            # static pages
uv run python scripts/fetch_fixtures.py --render   # rendered pages
```
