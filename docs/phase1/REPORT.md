# onRamp Web Scraper — report, Phases 1 and 2

A distributed, fault-tolerant crawler for three anime websites, each crawl starting from the same four franchises: Dragon Ball, One Piece, Naruto and Detective Conan. It cleans and versions their pages and serves them through an authenticated API and a web UI. Code: https://github.com/FadelHmd7/onRamp-WebScraper (branches `phase-1` and `phase-2`, both merged into `main`). Phase 1 is sections 1–7; Phase 2, retrieval-augmented answers and a knowledge graph over the same pages, is sections 8–15.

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

---

# Phase 2 — RAG and GraphRAG over the crawled pages

Phase 2 answers questions about the crawled pages, with citations, in two ways: plain retrieval-augmented generation over chunks (RAG), and Track 1, a knowledge graph built from the same pages and walked to answer questions that need two hops (GraphRAG). Every model is free: embeddings run locally, and answers come from free hosted tiers. Code: branch `phase-2`.

**Results in one table**

| | |
| --- | --- |
| Indexed | every current version (1,729 pages): 22,431 small and 12,076 large chunks, 384-dimension embeddings in pgvector |
| Knowledge graph | 17,982 nodes, 72,236 edges (1,572 of them optional link edges), 199,354 evidence rows: 197,856 from selector fields, 1,498 from the LLM |
| Evaluation (30 questions) | answerable score 62% with RAG, 69% with GraphRAG; multi-hop 38% → 62%; all 4 unanswerable questions refused in both modes |
| Cost | $0: about 4.2 hours of local embedding on 4 workers, 0.6 M Groq tokens for answers and graph extraction |
| Tests | 888 unit, 178 integration (real PostgreSQL with pgvector, and Redis) and 9 browser tests, 63 UI tests, all in CI |

## 8. Architecture

```mermaid
flowchart LR
    UI["Web UI :9070<br/>Ask, Graph, Dashboard"] -->|"/api"| API["API<br/>FastAPI :9060"]
    API -->|"crawl jobs,<br/>rag.ask"| MQ[["RabbitMQ<br/>crawl · index · query"]]
    API -.->|"waits for<br/>the answer"| R
    MQ -->|"crawl, index"| WK["workers × 4<br/>crawl + index<br/>(fastembed inside)"]
    MQ -->|"query"| QW["query-worker<br/>embeds the question,<br/>retrieves, asks the LLM"]
    WK -->|"HTTP or Chromium"| WEB(("3 websites<br/>+ test site"))
    WK -->|"relation chunks"| LLM(("Groq free tier<br/>gpt-oss-120b"))
    QW -->|"numbered sources"| LLM
    WK -->|"versions, chunks,<br/>vectors, graph"| PG[("PostgreSQL 16 + pgvector<br/>chunks (HNSW + GIN), graph,<br/>model_calls ledger")]
    QW -->|"hybrid search,<br/>graph walk"| PG
    QW -->|"answer"| R[("Redis<br/>results, rate limits")]
```

What Phase 2 added to the Phase 1 stack, all in the same `docker compose up`:

- **pgvector in the same PostgreSQL**, not a separate vector store: a page's chunks and graph evidence point at its version, so a new version replaces them in the same transaction (DECISIONS, "vector store").
- **An `index` queue** taken by the same workers as crawling: every new version is chunked, embedded and added to the graph without slowing the crawl job that stored it, with the Phase 1 retries and dead-letter queue.
- **A `query-worker`**: the API never loads a model. `/ask` sends a job to the `query` queue and waits for the result; a search never waits behind an indexing job.
- **One model interface** (`ai/client.py`): every call names a role (`answer`, `extract`, `judge`), goes through the shared rate limiter and is written to the `model_calls` ledger, so the cost is one SQL query.

### From a URL to a cited answer

```mermaid
sequenceDiagram
    autonumber
    participant W as Crawl worker
    participant PG as PostgreSQL
    participant I as Index worker
    participant L as LLM (Groq)
    participant A as API
    participant Q as query-worker
    W->>PG: store page, version (hash changed), links
    W->>I: index.version job (index queue)
    I->>I: chunk (small, large), embed (cache by text hash)
    I->>PG: replace the page's chunks in one transaction
    I->>PG: selector facts → nodes, edges, evidence
    I->>L: relation chunks only (cached per chunk hash)
    L-->>I: facts as JSON, checked against ontology and chunk text
    I->>PG: write facts, drop edges left without evidence
    Note over A,Q: later, a user asks
    A->>Q: rag.ask (query queue)
    Q->>PG: keyword + vector search, RRF (graph mode: entities, walk)
    Q->>L: numbered sources + question
    L-->>Q: {"answer": "... [1] ... [2]", "refused": false}
    Q->>Q: drop citations of chunks not retrieved, attach URLs
    Q-->>A: answer, citations (URL, our copy, snippet), subgraph
```

## 9. Phase 1 fixes before indexing

Indexing needs clean, complete documents, so Phase 2 began with an audit of what Phase 1 stored (tracker Q3):

- **aniSearch show pages were missing**: the database held 4 of them. New config rules, `follow` (follow only the links inside a show's relations box and the index's next-page link) and `depth_limits`, and a polite re-crawl: 783 URLs in 43 minutes, none failed.
- **AniChart cards were loose paragraphs**: each card's title is now a heading, so a show's facts stay under its name in a chunk.
- **ANN's "Related anime" was one long paragraph**: now a list, one relation per line, which the graph extraction needs.
- **aniSearch noise**: a 300-genre filter panel and site-wide boxes removed (an index page went from 7,700 to 3,057 characters).
- **Re-processing without re-crawling**: `storage/reprocess.py` cleans the saved HTML again: 1,099 new versions, 0 invalid.

Two Phase 1 bugs were also found and fixed while running Phase 2: a retry race in which a URL that went dead on one worker was set back to "queued" by the previous attempt's late write (CI caught it; the retry write now leaves a later attempt's row alone), and an indexing job slower than the crawl time limit (index jobs have their own limit).

## 10. Chunking: two settings compared

The chunker (`rag/chunker.py`) follows the cleaned document's structure rather than cutting fixed windows: a chunk never crosses a section, a table is split only between rows with its header repeated, an AniChart card is never cut, and every chunk carries its heading path (page > section > card) and the page's selector fields as a "Facts" section. Two settings were indexed for every page and compared on the 30 Part B questions (same answer model, judge and top 8):

| | Small (200 tokens, overlap 30) | Large (450 tokens, overlap 60) |
| --- | ---: | ---: |
| Chunks | 22,431 | 12,076 |
| Recall@5, answerable | 85% | 85% |
| Single fact | 90% | **100%** |
| Multi-source | **58%** | 50% |
| Multi-hop | **38%** | 25% |
| Answerable score | 62% | 60% |

They tie overall (one question apart). Large chunks hold a whole facts table, so single facts are found more often; small chunks leave room for more pages in the prompt, which comparisons and chains need. **Small is the default**, also because its prompts stay under the free tier's 8,000 tokens per request. Re-ranking the fused top 30 with a local cross-encoder (bonus R8) raised the answerable score from 62% to 73%, but costs 30 to 45 s per question on this laptop's CPU, so it is a per-request option.

## 11. Models, alternatives and cost

| Role | Model | Rejected alternative | Why |
| --- | --- | --- | --- |
| Embeddings | `BAAI/bge-small-en-v1.5`, local (fastembed, ONNX on CPU) | Gemini embeddings (free API) | Every chunk and every question is embedded: locally there is no quota, no network and no cost, and vectors never change under us. A cache by text hash means a re-crawl embeds only changed text. |
| Answers | Groq `openai/gpt-oss-120b`, free tier | Gemini 3.5 Flash | Gemini's free tier allowed 20 answer requests a day, less than one evaluation run. |
| Graph extraction | Groq `openai/gpt-oss-120b`, reasoning effort low | gpt-oss-20b, Qwen 3.8, a local model | Measured on the relation lists: gpt-oss-20b broke JSON on long lists, Qwen's output limit made one list take minutes, a local 8B model on this CPU takes minutes per request. |
| Judge | Groq `qwen/qwen3.8-27b` | The answer model judging itself | Another model family, so it does not favour its own wording; checked by hand on 10 answers (9 of 10 agreed). |
| Re-ranking | `ms-marco-MiniLM-L-12-v2`, local | An LLM scoring each chunk | 30 LLM calls per question would use the free answer quota. |

**Total cost: $0.** From the ledger: 29,839 chunk embeddings in about 4.2 hours of wall-clock time on 4 workers (14.7 CPU-hours), 28,425 distinct texts in the cache; Groq answers 412,000 tokens in and 49,000 out over all evaluation runs, graph extraction 41,000 in and 67,000 out in 57 calls. The free tiers' limits shaped the design more than money did: Groq allows 200,000 tokens a day per model, which one GraphRAG evaluation run nearly uses, so the extraction sends only the chunks that carry relations, answers are cached, and graph prompts have a token budget (section 14).

**On a paid tier** the same Groq calls would cost about **$0.23**, at Groq's list price for `gpt-oss-120b` of $0.33 per million input tokens and $0.71 per million output tokens ([console.groq.com/docs/models](https://console.groq.com/docs/models), read on 8 December 2026): answers $0.17 (412,093 in, 49,141 out), extraction $0.06 (41,369 in, 66,624 out). The judge's calls are not in the ledger and are not included; embeddings and re-ranking run locally, so a paid tier would not change them.

## 12. Knowledge graph: ontology and merge check

The ontology (`graph/ontology.md`) was written before any graph code. Six node types, each with an identity key, and seven typed edges, each with its allowed ends (a `RELATED_TO` kind is sequel, side story, spin-off, summary, remake or other):

```mermaid
flowchart LR
    P["Person<br/>(name)"] -->|"WORKED_ON {role}"| A["Anime<br/>(title | first year)"]
    P -->|"CREATED"| F["Franchise"]
    A -->|"RELATED_TO {kind}"| A
    A -->|"PART_OF"| F
    A -->|"PRODUCED_BY"| S["Studio"]
    A -->|"AIRED_IN"| SE["Season"]
    A -->|"HAS_GENRE"| G["Genre"]
```

- **Most facts cost nothing**: Phase 1 already extracts structured fields by CSS selector (ANN staff and genres, aniSearch studio and season, AniChart cards), and those give 197,856 evidence rows with no LLM. The LLM reads only the chunks that carry relations between works (ANN's related-anime lists, aniSearch's relations box): 24 calls for the franchises' 8 pages.
- **Every fact has evidence**: its page, version and chunk or field, and the quoted text. An LLM fact whose quote is not in the chunk is rejected and logged (12 of 1,510). A new version deletes its page's old evidence, and an edge or node left without evidence is deleted.
- **Identity**: an Anime is its normalized title and first year, so a remake is another node, and a film and a TV series of one name and year stay apart. Strict rules run while writing; looser rules (same title words in the same order and year; a person's name in another order or with an initial, on the same work) run as a separate pass, and every merge is tagged with its rule.

**Merge check.** 20 merges checked by hand against the pages (9 by the looser title rule, 6 by other names, 5 year-less mentions): 19 correct. The wrong one joined *Duel Masters Zero* with *Zero Duel Masters*, a different series; earlier checks had found three more (Dragon Ball Z merged into the Dead Zone film; two titles whose only difference is a repeated word). Each led to a rule fix and a test, and the looser rule now skips two works an edge already relates.

## 13. Evaluation

30 questions (`eval/questions.json`), each checked against the stored page: 10 single fact, 6 multi-source (the sites disagree: One Piece has 1,179 episodes on ANN and 1,200 on aniSearch), 8 multi-hop, 2 listing and 4 unanswerable. `scripts/eval/run.py` asks each one through `POST /ask` and an LLM judge grades it against the reference: correct, partial (half a point) or incorrect; a refused answerable question is wrong, an unanswerable one is right only when refused. Recall@5: is an expected source among the first five the model saw.

| Category | n | RAG Recall@5 | RAG score | GraphRAG Recall@5 | GraphRAG score |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single fact | 10 | 90% | 90% | 90% | **100%** |
| Multi-source | 6 | 100% | **58%** | 100% | 42% |
| Multi-hop | 8 | 75% | 38% | 100% | **62%** |
| Listing | 2 | 50% | 25% | 100% | 25% |
| Unanswerable | 4 | - | 100% | - | 100% |
| **Answerable** | 26 | 85% | 62% | **96%** | **69%** |

Answerable questions refused: 23% with RAG, 8% with GraphRAG. Full tables: `eval/results/`.

## 14. RAG vs GraphRAG, and three failures

**GraphRAG wins on multi-hop questions** (62% against 38%). "Who was the series director of the series Dragon Ball GT is a sequel to?" needs two pages: RAG retrieves Dragon Ball GT's page but never Dragon Ball Z's staff list, so it refuses or answers half. The graph walk goes Dragon Ball GT → sequel of → Dragon Ball Z ← worked on (Series Director) ← Daisuke Nishio, and gives the model those facts with the pages they came from, which it cites. Recall@5 on multi-hop rises from 75% to 100%.

**GraphRAG loses on multi-source comparisons** (42% against 58%). Their answer is a figure in each site's page text, which hybrid search finds well; graph mode gives much of the prompt to facts about the work's staff and genres, leaving less room for those chunks, and answers from one or two sites instead of three.

**A token budget.** The first GraphRAG run failed three questions outright: the walk found hundreds of facts and the request reached 10,000 to 12,000 tokens, which the free tier refuses. Graph sources are now cut to about 4,500 tokens, the farthest facts first. This fixed the three errors and cost one correct answer, the first failure below.

Three failures, examined against the graph and the stored pages:

1. **H06, refused.** "The director of Dragon Ball Super: Broly also directed which One Piece movie?" Both facts are in the graph (Tatsuya Nagamine directed Broly and One Piece Film Z). But "directed" selects every staff role containing "director", and Broly has a dozen (Art, CGI, Animation, Trailer Director...). Those first-hop facts fill the budget before the second hop, so the model never sees One Piece Film Z and rightly refuses. Fix: rank the exact role first.
2. **H07, incorrect.** "Who directed the series that Boruto: Naruto Next Generations is a sequel to, according to ANN?" The graph knows Boruto is a sequel of Naruto Shippūden and that Chiaki Kon directed it, but at the second hop, behind Boruto's own 18 "director" credits; the model answered from the other relation it saw (Boruto is also a sequel of a film). Same cause as H06.
3. **L02, incorrect.** "List the Dragon Ball Z movies directed by Shigeyasu Yamauchi." The graph facts were right, but the answer listed one film twice, under ANN's English title and aniSearch's Japanese one (*Moetsukiro!! Nessen, Ressen, Chōgekisen*), and dropped a third. The two titles share no words, so the identity rules keep two nodes. Fix: merge works by the other titles aniSearch lists on the page.

**Bonus: link edges.** Phase 1's links between two works' pages became 1,572 `LINKS_TO` edges. With them, multi-hop dropped from 62% to 44%: a show page links to every related work, and a link does not say how two works relate, so these edges crowd out the typed facts. They stay off by default (`links: true` turns them on).

## 15. A changed page changes the answer

`scripts/demo/answer_update.py` edits the test site's Pricing page, re-crawls it and asks "How much does the basic plan cost per month?" before and after. Before: "The basic plan costs $10 per month [1]", citing the Pricing page. After the edit, the incremental crawl stores version 8, the index job replaces the page's chunks in one transaction, and the answer is "$19 per month [1]", citing the same page; no chunk of version 7 is left. A new version also replaces the page's graph evidence and deletes the edges no other page supports (integration test). The whole database, chunks, vectors and graph included, is in a dump that restores into an empty PostgreSQL (`scripts/dump_db.py`, section in the README): the 281 MB dump restored in 333 s into a new pgvector container with 1,736 pages, 3,840 versions, 34,509 chunks, 17,982 nodes, 72,236 edges and 199,354 evidence rows, and a second API started on it answered a search, a document and a graph query.
