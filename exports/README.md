# Sample export

Cleaned documents from the crawls of 2026-11-29, written by [scripts/export.py](../scripts/export.py) through the API (`uv run python scripts/export.py`). [manifest.json](manifest.json) records when, from where, and how many.

| File | Documents | From | Site fields |
| --- | ---: | --- | --- |
| [ann.jsonl](ann.jsonl) | 120 of 150 | a full crawl of the Anime News Network encyclopedia | alternative titles, genres, themes, plot, episodes, first aired, running time, rating, staff |
| [anichart.jsonl](anichart.jsonl) | 120 of 164 | a full crawl of AniChart, rendered in Chromium | season, shows, studios, genres |
| [anisearch.jsonl](anisearch.jsonl) | 120 of 1,234 | two crawls of aniSearch (see below) | show pages: type, episodes, status, studio, season, published, genres, rating, description; index pages: page number, listed shows and studios |
| [testsite.jsonl](testsite.jsonl) | 120 of 631 | the local test site | price, SKU |

Every file starts with the pages of the four franchises every crawl begins from (Dragon Ball, One Piece, Naruto, Detective Conan): their ANN and aniSearch entries, and AniChart's seasons in config order (Winter 1986 to Fall 2015).

**aniSearch was crawled twice.** The first crawl stored 700 pages, but only 3 of them were index pages: every show page links to a dozen related shows, and those used up the page budget. The site was then limited to its index and the four franchises, and a second crawl walked all 537 index pages. The 697 show pages from the first crawl are still in the database and in this sample.

**Documents with several versions.**
- AniChart's three current seasons (Spring, Summer and Fall 2026) were crawled again an hour later and got a version 2: their "next episode in N days, N hours" countdowns had moved on. A real change on the live site, if a small one.
- aniSearch index pages 1 to 3 were stored by both crawls; version 2 adds the index fields introduced between them.
- `http://testsite:8000/editable/pricing`: the test-site page was edited between crawls, so version 2 has new prices. The test site exists to show versioning on demand.

aniSearch allows its descriptions to be reused with a credit and a link: every record keeps its source `url`.

## Format

One JSON object per line, keys sorted:

| Key | |
| --- | --- |
| `id` | the document id in the API (`/documents/{id}`), the same for every version |
| `url`, `site`, `status` | source URL (normalized), site key, `active` or `removed` |
| `title`, `blocks` | the cleaned content in page order: `heading`, `paragraph`, `list`, `table` (header, rows, row headers), `code`, `quote` |
| `fields` | site-specific values from CSS selectors in [config/sites.yaml](../config/sites.yaml) |
| `links` | the links on the page, in order: target URL, link text, nofollow |
| `version`, `content_hash`, `crawled_at` | the current version, the SHA-256 of title + blocks + fields, and when it was stored |
| `first_seen_at`, `last_seen_at` | when the crawler first and last saw the page |
| `versions` | only when there are older versions: each one in full (`version`, `crawled_at`, `content_hash`, `title`, `blocks`, `fields`, `crawl_id`), newest first |

Which documents, per site: every document with several versions, then the site's seed pages in config order, then pages with site fields, then the rest, by URL.
