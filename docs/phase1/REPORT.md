# onRamp Web Scraper — Phase 1 report

A distributed, fault-tolerant crawler for three anime websites, each crawl starting from the same four franchises: Dragon Ball, One Piece, Naruto and Detective Conan. It cleans and versions their pages and serves them through an authenticated API and a web UI. Code: https://github.com/FadelHmd7/onRamp-WebScraper (branch `phase-1`). Phase 2, retrieval-augmented answers and a knowledge graph over the same pages, has its own report: [docs/phase2/REPORT.pdf](../phase2/REPORT.pdf).

**Results in one table**

| | |
| --- | --- |
| Pages crawled from real sites | Anime News Network 150, AniChart 164 (every season since 1986), aniSearch 1,234 (all 537 index pages and 697 show pages); no page failed |
| Scaling | 396 → 674 → 1,083 → 1,273 pages per minute with 1, 2, 4, 8 workers (630-page test site) |
| Failure demos | worker killed mid-page, timeout, 429, always-failing page: all four recover as specified, scripted and repeatable |
| Tests | 803 Python tests (unit, integration with real PostgreSQL and Redis, browser) and 50 UI tests, all run in CI on every push |

---

## 1. Theme and sites

**Theme: anime.** All three sites describe anime series, movies and specials, and every crawl starts from the same four franchises, so Phase 2 can combine sites: "Which of these franchises' series aired in Fall 1999, which studio made it, and how do ANN's and aniSearch's ratings compare?" One Piece, for example, is 1999, Toei Animation and Fall 1999 on both AniChart and aniSearch, with an ANN rating of 7.9/10 and an aniSearch rating of 4.18/5.

| | Site | Role | Why it fits |
| --- | --- | --- | --- |
| A | [Anime News Network encyclopedia](https://www.animenewsnetwork.com/encyclopedia/) | static HTML | server-rendered entries with genres, themes, plot, episodes, ratings and staff, and a releases **table** (our extra content type); each series links to its movies and specials |
| B | [AniChart](https://anichart.net) | **rendered by JavaScript** | one page per season; the raw HTML is an empty shell, even for crawlers, and only a browser sees the shows; cards fill in only when scrolled into view |
| C | [aniSearch](https://www.anisearch.com) | **pagination, 500+ pages** | an anime index of 537 pages linked by `rel="next"`, plus a page per show |

None of the three is a scraping sandbox. Rejected along the way:

- **Terms forbid scraping:** MyAnimeList, Kitsu, LiveChart.
- **Behind a Cloudflare bot challenge:** AniDB, Anime-Planet.
- **AniList:** with a plain browser User-Agent its pages are an empty app shell, but it sends pre-rendered HTML to any User-Agent that names a contact, as ours must. For a compliant crawler it is not a JavaScript site.
- **Other themes:** football and art museums were checked too, and neither had a compliant set of three.
- **Books:** the project first crawled three book sites; they were a starting point and were replaced by this theme.

Details in [SITES.md](SITES.md).

### 1.1 What was crawled

| Site | Pages stored | Content | Time | Failures |
| --- | ---: | --- | ---: | ---: |
| Anime News Network | 150 (page budget) | every entry with site fields (genres, themes, plot, episodes, first aired, rating, staff); 78 with a releases table | 44 min | 0 |
| AniChart | 164 of 164 | one season per page: its shows, studios and genres | 37 min | 0 (55 seasons needed a second attempt, see 1.2) |
| aniSearch, first crawl | 700 (page budget) | 697 show pages (type, episodes, status, studio, season, genres, rating, description, rating and member tables) and 3 index pages | 44 min | 0 |
| aniSearch, second crawl | 537 index pages + the 4 franchises | the whole index: page number, listed shows and studios | 10 min | 0 |

The first three crawls ran at the same time on 4 workers, each site at its own rate. An hour later, a small incremental re-crawl of the franchises' pages and of AniChart's current seasons stored **no new version for the 8 unchanged franchise pages** and **a version 2 for the 3 current seasons**, whose "next episode in N days, N hours" countdowns had moved on. A sample of cleaned documents is in [exports/](../../exports/): 120 per site, starting with the four franchises' pages.

### 1.2 What the real crawl taught us

- **A page too big for the time limit.** ANN's One Piece entry is 2.5 MB of HTML with 35,000 elements; its per-episode staff and cast table alone is 2.2 million characters, more than our document limit. It is removed from the content, and the role → person pairs are kept in a `staff` field. Even so, the first attempt hit the 120 s task limit. The cleaner ran one CSS selector per clutter rule, and each one walked the whole tree: 25 walks, 35 s. It now applies the site's rules first, in one joined selector: 7 s, identical output. The retry succeeded.
- **A data API with its own rate limit.** AniChart's season pages are filled by AniList's API, which currently allows about 30 requests a minute, and each page makes several. At one page every 4 s, a third of the seasons timed out waiting for their first card. Slowed to one page every 10 s, every retry succeeded. The browser also contacts only `anichart.net` and that API (`browser_hosts`): the page normally loads about 30 ad and tracking hosts, some of which disallow us in their own robots.txt.
- **Content that appears only on scroll.** AniChart fills in show cards as they scroll into view. Without scrolling, a third of each season was missing; the fetcher now scrolls to the end first (`browser_scroll`). A test page with lazy cards reproduces it.
- **A page budget eaten before the pagination.** aniSearch's first crawl reached its 700-page budget after only 3 of its 537 index pages: every show page links to a dozen related shows. The site is now limited to its index and the four franchises. The index is walked page by page (aniSearch marks links to other page numbers `nofollow`, so only `rel="next"` is followed). The second crawl ran incrementally, so the show pages it no longer reaches were not marked removed.

---

## 2. Architecture and the life of a URL

```mermaid
flowchart LR
    UI["Web UI<br/>React + nginx :9070"] -->|"/api"| API["API<br/>FastAPI :9060"]
    CLI["CLI, curl, Swagger"] --> API
    API -->|"start crawl: seed jobs<br/>read queue length"| MQ[["RabbitMQ<br/>crawl queue"]]
    API -->|"read and search"| PG[("PostgreSQL 16<br/>pages, versions, links,<br/>crawls, dead letters,<br/>full-text index")]
    API -->|"active workers"| R[("Redis 7<br/>frontier, rate limits,<br/>robots cache, heartbeats")]
    MQ -->|"one job at a time"| WK["workers × N<br/>identical, stateless<br/>(docker compose --scale)"]
    WK -->|"jobs for new links"| MQ
    WK <-->|"seen-set, rate-limit slots,<br/>robots.txt, heartbeats"| R
    WK -->|"pages, versions, links"| PG
    WK -->|"HTTP (httpx) or<br/>Chromium (Playwright)"| WEB(("3 websites<br/>+ test site"))
    AS["autoscaler<br/>(optional)"] -.->|"Docker API: add or<br/>remove workers"| WK
```

Every box is its own container, started by one `docker compose up`. Workers keep no state: they share only the **queue** (RabbitMQ), the **database** (PostgreSQL) and the **cache** (Redis), so `--scale worker=N` gives N identical, independent workers.

- **Redis** holds what must be shared and fast: the crawl's *seen* set and page budget (one Lua script per page, so two workers can never both take the same link), a token bucket per host (one Lua script per request, so the rate holds however many workers there are), the robots.txt cache, and worker heartbeats (keys that expire).
- **PostgreSQL** holds what must last: pages, their versions as structured blocks, links, raw fetches, crawl progress, dead letters and users.
- **RabbitMQ** holds the work: one message per URL to crawl.

### The life of a URL, including retries

```mermaid
flowchart TD
    A["URL found on a page<br/>(or a seed)"] --> B{"in scope?<br/>host, include/exclude<br/>patterns, depth"}
    B -- no --> X1["ignored"]
    B -- yes --> C{"already seen in this crawl,<br/>or page budget spent?<br/>(Redis, atomic)"}
    C -- yes --> X2["ignored"]
    C -- no --> D["recorded as queued,<br/>job sent to RabbitMQ"]
    D --> E["a worker takes the job<br/>(prefetch 1, acks late)"]
    E --> F{"robots.txt allows it?"}
    F -- no --> S1["skipped: robots"]
    F -- yes --> G["wait for the site's<br/>rate-limit slot (Redis)"]
    G --> H["fetch: HTTP, or Chromium<br/>for JavaScript sites;<br/>incremental: If-None-Match"]
    H --> I{"outcome"}
    I -- "200" --> J["clean into blocks, extract fields,<br/>hash, validate (Pydantic)"]
    I -- "304 / same ETag" --> U["unchanged:<br/>links from stored version"]
    I -- "3xx" --> RD["target URL becomes<br/>a new candidate"]
    I -- "404 / 410" --> RM["page marked removed<br/>(versions kept)"]
    I -- "timeout, 5xx, 429,<br/>connection error" --> RT{"attempts left?<br/>(5 by default)"}
    RT -- yes --> BO["sent again after backoff:<br/>random up to 2·2ⁿ⁻¹ s,<br/>never sooner than Retry-After"]
    BO --> E
    RT -- no --> DL["dead-letter queue<br/>(admin can retry)"]
    J --> K{"valid and changed?"}
    K -- "invalid" --> S2["skipped, reason logged"]
    K -- "same hash" --> U
    K -- "new hash" --> V["new version stored<br/>(old ones kept)"]
    V & U --> L["new links offered to the frontier"]
    L --> A
```

---

## 3. A worker crashing mid-job

```mermaid
sequenceDiagram
    autonumber
    participant MQ as RabbitMQ
    participant W1 as worker 1
    participant W2 as worker 2
    participant R as Redis
    participant PG as PostgreSQL
    MQ->>W1: job: /items/42 (prefetch 1)
    Note over W1: acks_late: the job stays<br/>unacknowledged while it runs
    W1->>R: heartbeat (TTL 15 s), current URL /items/42
    W1->>W1: fetching /items/42 …
    Note over W1: docker kill (SIGKILL):<br/>nothing can run any more
    W1--xMQ: connection lost (TCP close, or AMQP heartbeats<br/>missed for ~10 s if the network vanished first)
    MQ->>W2: the same job, flagged redelivered
    W2->>PG: is /items/42 already done in this crawl? no
    W2->>W2: fetch, clean, validate
    W2->>PG: store page + version + links (ON CONFLICT: a<br/>half-finished first run cannot duplicate rows)
    W2->>R: redelivered: re-offer links the first run<br/>accepted but never recorded
    W2->>MQ: jobs for new links
    W2->>PG: mark /items/42 done, then check if the crawl is finished
    W2->>MQ: ack
    Note over R: W1's heartbeat key expires:<br/>"active workers" drops by one
```

Why nothing is lost or duplicated:

- **Nothing lost:** a job is acknowledged only after its last write (`acks_late`), and one worker holds one job at a time (`prefetch 1`). A dead worker's job goes back to the queue.
- **Nothing duplicated:** every write is keyed on a natural unique key — `(crawl, page)` for the raw fetch, `(page, version)` for versions, `(version, position)` for links — so running a job twice leaves the same rows. A test snapshots every row, stores the same result again (and six times concurrently), and compares.
- **No link forgotten:** a job records its children *before* it marks itself done, so a crawl cannot finish while a crashed job's links are missing; the redelivered job sends again any link its first run had taken in Redis but not recorded.

Measured (`scripts/demo/kill_worker.py`, three runs): another worker took the job over **5–12 s** after `docker kill`, the page was stored exactly once, and the heartbeat count dropped by one. The demo found one real problem on the way: a killed container does not always get to close its TCP connection, and RabbitMQ then learned of the death only from missed AMQP heartbeats — about 30 s with Celery's default of 120 s. Setting `broker_heartbeat=5` fixed it.

---

## 4. Data model and versioning

```mermaid
erDiagram
    sites ||--o{ pages : has
    sites ||--o{ crawls : "crawled by"
    crawls ||--o{ crawl_urls : "one row per URL"
    crawls ||--o{ fetches : "raw data"
    pages ||--o{ fetches : ""
    pages ||--o{ document_versions : "versions"
    document_versions ||--o{ links : contains
    crawls ||--o{ dead_letters : ""
    users ||--o{ crawls : starts
    pages {
        bigint id PK
        text url UK "normalized"
        text status "active | removed"
        int current_version
        char content_hash
        text etag "for conditional requests"
    }
    document_versions {
        bigint id PK
        bigint page_id FK
        int version "UK with page_id"
        char content_hash "SHA-256 of title + blocks + fields"
        jsonb blocks "headings, paragraphs, lists, tables, code, quotes"
        jsonb fields "price, author, ..."
        tsvector search "generated, GIN index"
        timestamptz crawled_at
    }
    fetches {
        bigint id PK
        uuid crawl_id FK "UK with page_id"
        int status_code
        text html "as fetched"
        jsonb headers
        timestamptz fetched_at
    }
    links {
        bigint version_id PK
        int position PK
        text target_url
        text text
    }
    crawl_urls {
        uuid crawl_id PK
        text url PK
        text status "queued | fetched | unchanged | skipped | failed | dead"
        int attempts
        text last_error
    }
```

(Full columns, including `crawls`, `dead_letters` and `users`: [DATA_MODEL.md](DATA_MODEL.md).)

- **Raw data:** each fetch keeps the HTML, status code, headers and time, per crawl.
- **Cleaned document:** an ordered list of typed **blocks** — never one flattened text — plus site fields from CSS selectors, validated by a Pydantic schema; an invalid document is rejected with a logged reason. Tables keep rows and columns, with merged cells expanded and row headers marked.
- **Versioning:** the content hash covers title, blocks and fields (not the crawl time, not ads or scripts the cleaner removes). Same hash: no new version. Different hash: version + 1, old versions untouched. A→B→A is three versions. On an incremental crawl a `304` or an unchanged `ETag` decides without even downloading the page.
- **Removal:** a 404/410, or a page a finished full crawl did not reach, is marked `removed` with its versions kept — but only when the crawl started from the configured seeds and did not run out of page budget, because then "not reached" really means gone.
- **Links** belong to a version, so "what this page links to" changes with the page; Phase 2 can walk `links.target_url → pages.url`.
- **Search:** a generated `tsvector` column (title weight A, text weight B) with a GIN index — an inverted index, not `LIKE`. For a selective word PostgreSQL uses it unprompted (`Bitmap Index Scan on ix_document_versions_search`); for a word on every page it reads the table instead, which is cheaper.

---

## 5. Technology choices

| Concern | Choice | Rejected | Why |
| --- | --- | --- | --- |
| Job queue | **Celery on RabbitMQ** | Celery on Redis | A killed worker's unacknowledged job comes back at once with RabbitMQ; with Redis as broker it waits for a visibility timeout (an hour by default). |
| Coordination | **Redis** (Lua scripts) | PostgreSQL locks | The rate limiter runs before every request of every worker: it must be atomic and fast. |
| Database | **PostgreSQL 16** | MongoDB | Versions, links and crawls are relational; `ON CONFLICT` gives idempotent writes; `JSONB` keeps blocks structured; built-in full-text search. |
| Search | **tsvector + GIN + ts_headline** | Elasticsearch | A real inverted index with snippets and no second store to keep in sync at this size. |
| JavaScript pages | **Playwright (Chromium)**, only for browser sites | Selenium | Selector waits and request routing built in (we allow only the site's own hosts and scroll lazy pages to the end); started lazily, so static sites never pay for it. |
| Parsing | **BeautifulSoup + lxml** | selectolax | Cleaning edits the tree (drops nav, ads, footers); BeautifulSoup's editing API is the clearest. |
| robots.txt | **protego** (RFC 9309) | `urllib.robotparser` | Wildcards, longest match and `Crawl-delay`; the standard-library parser has no wildcards. |
| Schema | **Pydantic v2** | database constraints only | Readable rejection reasons, and the same models document the API. |
| API | **FastAPI** + JWT (Argon2 hashes) | Django REST Framework | OpenAPI from type hints; one dependency per role check. |
| UI | **React + Vite + TypeScript** behind nginx | server-rendered pages | Uses only the public API (which proves it complete); nginx proxies `/api`, so no CORS. |
| Extra content type | **tables as rows and columns** | PDF text | ANN's releases tables and aniSearch's rating and member tables; no extra libraries. |
| Failure testing | **local test site** | real sites | Delays, 429s, failing and editable pages on demand, without stressing anyone's server. |

Every choice with its reasoning: [DECISIONS.md](../DECISIONS.md).

---

## 6. Fault tolerance and scaling

### Failure scenarios

Each is a script in `scripts/demo/` that causes the failure on the test site, watches the system recover, and prints PASS or FAIL with the evidence (`run_all.py` runs all four):

| Scenario | What happens | Measured |
| --- | --- | --- |
| Worker killed mid-page | RabbitMQ redelivers the unacknowledged job to another worker | taken over in 5–12 s; page stored once; active workers −1 |
| Request times out | the 30 s read timeout fires; the job is retried after a backoff | stored on attempt 2 |
| 429 with `Retry-After: 10` | retried after exactly 10 s, and the host is paused for every worker meanwhile | `retry in 10.0s`; stored on attempt 2 |
| Page always fails | 5 attempts with growing, jittered delays (0.2, 2.6, 7.4, 13.2 s), then the dead-letter queue | dead with `HTTP 503`; admin retry → back in the queue when it fails again, `resolved` when it succeeds |

Also covered by tests: a job that crashes *after* storing its page (re-delivery leaves identical rows), eight workers storing the same page at once (the page-row lock serializes them), and a bug in the cleaner (counts as a failed attempt instead of looping). By design but not tested: when PostgreSQL or Redis is briefly down the pipeline cannot even record an attempt, so Celery itself re-publishes the job with backoff (up to 12 times).

### Scaling benchmark

The same 630 test-site pages, stored from scratch, three runs per worker count, on an otherwise idle machine (Docker Desktop VM, 4 CPUs):

![Pages per minute by number of workers](benchmark/chart.svg)

| Workers | Time (median) | Pages/min | Speedup | Per-worker efficiency |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 95.4 s | 396 | 1.00× | 100% |
| 2 | 56.1 s | 674 | 1.70× | 85% |
| 4 | 34.9 s | 1,083 | 2.73× | 68% |
| 8 | 29.7 s | 1,273 | 3.21× | 40% |

**Where it stops, and why: the CPU.** One worker keeps a full CPU busy (104%) — parsing, cleaning, validating and hashing in Python take ~150 ms of the page's time; the test site's 50 ms latency is the only real waiting. More workers split the same 4 CPUs: CPU per worker falls 104% → 74% → 49% → 30%, and at 8 workers the workers, PostgreSQL and the test site together use ~300% of the 400% available. PostgreSQL rises with the write rate (12% → 38%) but is not the limit yet. The rate limiter (100 req/s for the test site; 21/s were used) and Redis were not limits either.

**On the real sites, politeness is the limit, by design.** One worker handles ~6.6 test-site pages/s, more than any real site allows (0.5, 0.25 and 1 requests per second). Extra workers pay off when several sites are crawled at once. One limitation showed during the real crawls: all sites share one queue, so workers waiting for a slow site's rate-limit slot are not free for a faster one. Per-site queues would remove this.

**Bonus — autoscaling:** an optional container reads the queue backlog every 5 s and scales `worker` through the Docker API: one worker per 25 waiting jobs, 1 to 8, up at once, down one at a time after 30 s of low backlog. Measured: 1 → 8 workers within 49 s of a crawl starting, back to 1 about 3.5 minutes after the queue drained, the crawl unaffected (630/630).

Details and raw data: [BENCHMARK.md](BENCHMARK.md).

---

## 7. Compliance

Rules for every site: robots.txt is checked before **every** request (protego, cached per host in Redis); our URL patterns only narrow the crawl further. Every request names the project: `onRamp-WebScraper/0.1 (+https://github.com/FadelHmd7/onRamp-WebScraper)`. One rate limit per host is shared by all workers; 429 and 503 back off and honour `Retry-After`. No logins, paywalls, CAPTCHAs or bot-detection bypass. `nofollow` links are stored but never followed. Re-crawls use conditional requests where a site supports them.

| | Anime News Network | AniChart | aniSearch |
| --- | --- | --- | --- |
| robots.txt | disallows search, list pages, reports, sorted views and account pages; **Crawl-delay 2** | none: `/robots.txt` returns the app's HTML page, so nothing is disallowed | `User-agent: *`: only redirect and account paths; named AI crawlers are blocked, which does not apply to us |
| What we crawl | only `anime.php?id=N` entries, all allowed | 164 season pages, seeded (seasons do not link to each other); the shows come from `graphql.anilist.co`, whose robots.txt allows the requests; about 30 ad and tracking hosts are blocked | the 537-page index and show pages, never their sub-pages |
| Terms | no rule against crawling; content stays ANN's and is shown only to our logged-in users | AniList's terms set no rule against crawling; its robots.txt asks for no AI training, and we do none | community rules ban spam bots, not crawling; descriptions may be reused with credit and a link, and every document keeps its source URL |
| Our rate | 1 req / 2 s (its crawl delay) | 1 page / 4 s (a page load counts as one) | 1 req/s |
| Re-crawls | content hash (no ETag) | content hash | content hash (no ETag) |

Rejected for terms or bot walls: MyAnimeList, Kitsu and LiveChart forbid scraping; AniDB and Anime-Planet sit behind a Cloudflare challenge. AniList was rejected because it sends pre-rendered HTML to any User-Agent that names a contact, so for a compliant crawler it is not a JavaScript site. Per-site details: [COMPLIANCE.md](COMPLIANCE.md).
