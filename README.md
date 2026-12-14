# onRamp-WebScraper

[![CI](https://github.com/FadelHmd7/onRamp-WebScraper/actions/workflows/ci.yml/badge.svg)](https://github.com/FadelHmd7/onRamp-WebScraper/actions/workflows/ci.yml)

A distributed, fault-tolerant web crawler. Phase 1 crawls three anime sites, each starting from Dragon Ball, One Piece, Naruto and Detective Conan: the [Anime News Network encyclopedia](https://www.animenewsnetwork.com/encyclopedia/) (static), [AniChart](https://anichart.net) (a JavaScript app) and [aniSearch](https://www.anisearch.com) (a 537-page index). It then cleans, validates, versions and serves the pages through an authenticated API and a web UI. Phase 2 answers questions about those pages with citations, from retrieved chunks and from a knowledge graph built from them. See [docs/phase1/SITES.md](docs/phase1/SITES.md) for why these three.

- **Distributed:** any number of identical worker containers share one RabbitMQ queue; a shared Redis frontier hands each URL to exactly one worker, and a shared rate limiter keeps every site's limit across all of them.
- **Fault tolerant:** kill a worker mid-page and another finishes it; timeouts, 5xx and 429 are retried with backoff (never sooner than `Retry-After`); pages that fail every attempt go to a dead-letter queue an admin can retry.
- **Polite:** `robots.txt` and `Crawl-delay` are honoured, every request names this project, and each site has its own rate.
- **Versioned:** a page that changes gets a new version; old versions are kept; pages that disappear are marked removed, not deleted.

```mermaid
flowchart LR
    UI[Web UI<br/>React, nginx :9070] -->|/api| API[API<br/>FastAPI :9060]
    API --> PG[(PostgreSQL<br/>pages, versions,<br/>links, full-text index)]
    API -->|start crawl| MQ[[RabbitMQ<br/>crawl queue]]
    MQ --> W1[worker 1]
    MQ --> W2[worker 2]
    MQ --> WN[worker N]
    W1 & W2 & WN --> R[(Redis<br/>frontier, rate limits,<br/>robots cache, heartbeats)]
    W1 & W2 & WN --> PG
    W1 & W2 & WN -->|HTTP or Chromium| WEB((websites))
    W1 & W2 & WN -->|new links| MQ
```

## For the instructor

A step-by-step guide to run and test the project on its own data. Everything needed is in the repository: the narrated demo video, the database (every crawled page, version, chunk, vector and graph fact) and the two reports ([Phase 1](docs/phase1/REPORT.pdf), [Phase 2](docs/phase2/REPORT.pdf)).

### 1. Watch the demo video

[`video/onramp-demo-voiced.mp4`](video/onramp-demo-voiced.mp4): 9:57, 1920×1080, narrated, with subtitles under the picture. GitHub does not play a file this size in the browser: open the link and click **Download** (or **View raw**), or play it from the cloned folder with any player (VLC, Windows Media Player, QuickTime, or drag it into a browser tab). The subtitles are also in [`video/onramp-demo-voiced.srt`](video/onramp-demo-voiced.srt), which VLC loads automatically.

### 2. What to install

- **Docker Desktop** (Windows, macOS) or Docker Engine with Compose v2 (Linux). Give Docker at least **8 GB of memory** (Docker Desktop → Settings → Resources): the stack runs PostgreSQL, Redis, RabbitMQ, the API, a query worker and four crawl workers with a headless browser and a local embedding model.
- **Git**, and **Python 3.12 or newer** for the helper scripts (they use only the standard library: no packages to install). On Windows the command may be `py` instead of `python`.

Check: `docker compose version` prints v2.x, and `python --version` (or `py --version`) prints 3.12 or newer.

### 3. Get the code

```
git clone https://github.com/FadelHmd7/onRamp-WebScraper.git
cd onRamp-WebScraper
git checkout phase-2        # or stay on main once phase-2 is merged into it
```

The clone is about 500 MB: it includes the database dump (`backups/`, four parts of up to 90 MB, because GitHub refuses files over 100 MB) and the video.

### 4. Get the free model keys

Only needed to **ask questions** (the Ask page and `/ask`). Crawling, search, the graph view and the dashboard work without any key.

- **Groq (needed).** Every model role uses Groq by default. Go to [console.groq.com](https://console.groq.com) and sign in with Google, GitHub or an email address; no credit card is asked for. Open **API Keys**, click **Create API Key**, give it any name and copy the key, which starts with `gsk_`. It is shown only once.
- **Gemini (optional).** Only used if a model role is switched to Gemini, for example `ANSWER_MODEL=gemini:gemini-3.5-flash` in `.env`. Go to [aistudio.google.com/apikey](https://aistudio.google.com/apikey), sign in with a Google account, click **Create API key** and copy it (it starts with `AIza`). Its free tier allows far fewer requests a day than Groq's, which is why Groq is the default.

Copy `.env.example` to `.env` in the project folder (`copy .env.example .env` on Windows, `cp .env.example .env` elsewhere) and fill in:

```
GROQ_API_KEY=gsk_...
GEMINI_API_KEY=AIza...     # optional
```

`.env` is git-ignored: the keys never reach the repository. The free tier allows about 8,000 tokens a minute per model; a GraphRAG question uses about 5,000. If an answer says *No answer this time … try again shortly*, wait a minute and click **Try again**.

### 5. Load the database and start the stack

Run these in the project folder, in this order (the database must be restored while it is still empty):

```
docker compose up -d postgres                  # 1. the database alone, still empty
python scripts/dump_db.py restore              # 2. joins the four parts, checks the hash, loads the dump (about 4 minutes)
docker compose up -d --build --scale worker=4  # 3. everything else (the first build takes 5 to 15 minutes)
```

Step 2 ends with the rows it loaded: **1,736 pages, 3,848 versions, 34,509 chunks, 17,982 graph nodes, 72,236 edges, 207 communities**. Nothing has to be crawled or indexed again. If step 2 says the database already has tables, it was not empty: `docker compose down -v` (this deletes the database volume), then start again from step 1.

Check that it is up: http://localhost:9060/health answers `"status": "ok"`, and the web UI at http://localhost:9070 shows **All systems up** in the navbar after signing in.

| | Where | Login |
| --- | --- | --- |
| Web UI | http://localhost:9070 | `admin` / `admin-dev-password` (all actions) or `viewer` / `viewer-dev-password` (read only) |
| API and Swagger | http://localhost:9060/docs | **Authorize** with the same users |
| RabbitMQ console | http://localhost:15672 | `scraper` / `scraper` |

### 6. Test it

**a. Ask questions (needs the Groq key).** On the **Ask** page, each of these shows one part of the system; the page shows every step as it runs, and each `[n]` in an answer links to its source page:

| Question | What it shows | Expected |
| --- | --- | --- |
| Who directed Dragon Ball Super: Broly? | RAG, one fact | Tatsuya Nagamine, cited to ANN |
| Compare One Piece's rating on ANN and aniSearch. | RAG, one value per site | two ratings, one citation each |
| Who was the series director of the series Dragon Ball GT is a sequel to? | GraphRAG, two hops | Daisuke Nishio (the walk is drawn ring by ring) |
| Besides the four main franchises, what other groups of anime does the collection cover? | GraphRAG global search | groups and their studios, one community report each |
| When did Dragon Ball Z first air? then: Who directed it? | follow-up rewriting | the second is read as "Who directed Dragon Ball Z?" |
| When was Akira Toriyama born? | not in the pages | refused: "Not in the sources" |
| What is the capital of France? | distance threshold | refused at once, without calling the model |

**b. The graph.** Under a GraphRAG answer click **Open … in the graph**, or use the **Graph** page: click a link between two nodes to see the page and the exact text it was read from.

**c. Crawling and failures.** In the UI as `admin`, pick **Local test site** and **Start crawl**: the dashboard shows the workers crawling its 630 pages. Then, in a terminal (each script prints its steps and ends with **PASS** or **FAIL**):

```
python scripts/demo/kill_worker.py      # a worker killed mid-page; another finishes it, stored once
python scripts/demo/run_all.py          # all the failure demos: kill, timeout, 429, dead-letter queue (about 3 minutes)
python scripts/demo/answer_update.py    # a changed page changes the answer: $10, then $19 (needs the Groq key)
docker compose up -d --scale worker=6 --no-deps worker   # scale the workers while a crawl runs
```

**d. The automated tests (optional).** They need [uv](https://docs.astral.sh/uv/), and for the integration tests two throwaway containers so the compose data is never touched:

```
uv sync --all-extras
uv run pytest                                   # unit tests (about 940)
docker run -d --rm --name test-pg -p 127.0.0.1:55432:5432 -e POSTGRES_USER=scraper -e POSTGRES_PASSWORD=scraper -e POSTGRES_DB=scraper pgvector/pgvector:0.8.7-pg16
docker run -d --rm --name test-redis -p 127.0.0.1:56379:6379 redis:7-alpine
DATABASE_URL=postgresql://scraper:scraper@127.0.0.1:55432/scraper REDIS_URL=redis://127.0.0.1:56379/0 uv run pytest -m "integration and not browser"
```

On Windows PowerShell, set the two variables first: `$env:DATABASE_URL="postgresql://scraper:scraper@127.0.0.1:55432/scraper"; $env:REDIS_URL="redis://127.0.0.1:56379/0"`, then `uv run pytest -m "integration and not browser"`.

**Stopping.** `docker compose down` stops everything and keeps the data; `docker compose down -v` also deletes it (restore the dump again to get it back).

## Quick start

Needs Docker with Compose v2. From a clean clone:

```
docker compose up -d --build
```

The first build takes a few minutes (it downloads Chromium for the workers). No `.env` file is needed: every setting has a working default for local use. A one-shot `migrate` service creates the database schema, syncs `config/sites.yaml` and creates the two users; the API and workers start after it.

| | Where | Login |
| --- | --- | --- |
| Web UI | http://localhost:9070 | `admin` / `admin-dev-password` or `viewer` / `viewer-dev-password` |
| API and Swagger | http://localhost:9060/docs | **Authorize** with the same users |
| RabbitMQ console | http://localhost:15672 | `scraper` / `scraper` |
| Test site | http://localhost:9050 | local only |

Then, as admin in the UI, pick **Local test site** and **Start crawl**: the dashboard shows 630 pages being crawled by the workers. `docker compose down` stops everything; add `-v` to also delete the data.

Before crawling the real sites, copy `.env.example` to `.env` and check `USER_AGENT`: it is sent with every request and must let a site owner reach you. Outside local development set `APP_ENV=production` and real values for `JWT_SECRET`, `ADMIN_PASSWORD` and `VIEWER_PASSWORD`; the API refuses to start on the defaults.

## Scaling workers

Each worker is a separate container that runs one page at a time and keeps no state, so workers can be added or removed at any moment, even during a crawl:

```
docker compose up -d --scale worker=4
```

A worker that is stopped finishes its current page first (30 s grace); one that is killed loses nothing, because RabbitMQ hands its unacknowledged job to another worker. The dashboard and `GET /health` show how many workers are alive (from their heartbeats).

**Autoscaling (optional).** `docker compose --profile autoscale up -d` adds a container that scales `worker` from the queue backlog: one worker per 25 waiting jobs, between 1 and 8, up at once and down one at a time after 30 s of low backlog (`AUTOSCALE_*` in `.env.example`). It uses the Docker socket, which gives it full control of Docker, so it is off by default and meant for local use.

How far scaling helps is measured in [docs/phase1/BENCHMARK.md](docs/phase1/BENCHMARK.md): 396, 674, 1,083 and 1,273 pages per minute with 1, 2, 4 and 8 workers on a 4-CPU machine.

## Using it

**Web UI** (http://localhost:9070):

- **Dashboard** — queue length, active workers and what each is fetching, crawl progress and errors, refreshed every 3 s. Admins also start crawls and retry dead-letter jobs.
- **Search** — full-text search with highlighted snippets and a site filter; with no query, the newest documents.
- **Document** — the cleaned content (headings, lists, tables), site fields, links, the raw HTML, and every version with what changed between them.

**API** (Swagger at http://localhost:9060/docs). Every route needs a token except `GET /health` and the login:

```
TOKEN=$(curl -s -d username=admin -d password=admin-dev-password localhost:9060/auth/token | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"site": "testsite", "mode": "full"}' localhost:9060/crawls
curl -H "Authorization: Bearer $TOKEN" "localhost:9060/search?q=distributed+systems&site=testsite"
```

| Endpoint | Role | |
| --- | --- | --- |
| `POST /auth/token`, `GET /auth/me` | anyone / logged in | log in (JWT), who am I |
| `GET /health` | public | dependencies, queue length, active workers |
| `GET /sites` | viewer | the configured sites |
| `POST /crawls` | admin | start a full or incremental crawl (409 while the site already has one running) |
| `GET /crawls`, `GET /crawls/{id}` | viewer | progress, counts by status, recent errors |
| `GET /crawls/{id}/urls?status=` | viewer | the crawl's URLs and their state, newest first |
| `GET /documents`, `GET /documents/{id}` | viewer | cleaned documents, filtered and paginated |
| `GET /documents/{id}/versions[/{n}]` | viewer | version history, any old version in full |
| `GET /pages/{id}/raw` | viewer | the HTML as fetched, with status, headers and time |
| `GET /search?q=&site=` | viewer | PostgreSQL full-text search (GIN index) with snippets |
| `GET /dlq`, `POST /dlq/{id}/retry` | admin | failed jobs and retry (409 if its crawl was cancelled) |
| `GET /search/hybrid?q=&site=` | viewer | chunks by keyword and vector search, with each side's rank and the fused score |
| `POST /ask` | viewer | a cited answer: `{"question", "mode": "auto" (default: the backend chooses), "rag", "graph" or "global", "history" (the last exchanges, to read a follow-up), "site", "top_k", "rerank", "depth", "progress_id"}`; the response says which mode was used, why and how the question was read (`route`), and lists every step (`trace`); a question no passage comes near is refused as `too_far` |
| `GET /ask/progress/{progress_id}` | viewer | the steps of an answer still being made, as the worker reports them |
| `GET /graph/nodes?q=`, `GET /graph/nodes/{id}/neighbors?depth=` | viewer | find nodes, a node's neighbourhood |
| `GET /graph/edges/{id}` | viewer | an edge's evidence: pages, versions and the text it was read from |
| `GET /stats/index` | viewer | index queue, chunks per setting, graph size, model use and cost |

**Command line**, inside any worker container:

```
docker compose exec worker python -m onramp_scraper.worker.cli start testsite            # prints the crawl id
docker compose exec worker python -m onramp_scraper.worker.cli start testsite --mode incremental
docker compose exec worker python -m onramp_scraper.worker.cli start testsite --seed http://testsite:8000/items/1 --max-depth 0
docker compose exec worker python -m onramp_scraper.worker.cli wait <crawl-id>           # progress until it ends
docker compose exec worker python -m onramp_scraper.worker.cli workers                   # live heartbeats
docker compose exec worker python -m onramp_scraper.worker.cli dead                      # dead-letter queue
docker compose exec worker python -m onramp_scraper.worker.cli retry <dead-letter-id>
```

A **full** crawl downloads every page; an **incremental** crawl sends the stored `ETag` / `Last-Modified`, so an unchanged page costs a `304` and nothing is downloaded. Either way a new version is stored only when the cleaned content changed.

## Phase 2: questions with cited answers (Track 1, GraphRAG)

Phase 2 answers questions about the crawled pages with citations to their source URLs. **RAG** mode retrieves chunks by keyword and vector search (fused by rank) and has a model answer only from them; **GraphRAG** mode also walks a knowledge graph of anime, franchises, studios, people, genres and seasons built from the same pages, which answers questions that need two pages ("who directed the series this one is a sequel to?"). Every model is free: embeddings run locally in the workers, answers come from Groq's free tier.

**Model keys.** Answers and graph extraction need a free [Groq](https://console.groq.com/keys) key (`gsk_…`); [Gemini](https://aistudio.google.com/apikey) is optional. Copy `.env.example` to `.env`, set `GROQ_API_KEY` (and `GEMINI_API_KEY`), then restart the services that call models:

```
docker compose up -d --scale worker=4 api query-worker worker
```

Without a key, crawling and search still work and `/ask` answers 503; indexing ANN and aniSearch pages also needs it for graph extraction, unless `GRAPH_ENABLED=false`.

**Indexing.** Every new version is indexed automatically: a job on the `index` queue chunks it (two settings, `small` and `large`), embeds the chunks with `BAAI/bge-small-en-v1.5` (cached by text) and adds its facts to the graph. For pages crawled before, or after restoring data:

```
docker compose exec worker python -m onramp_scraper.rag.cli index --wait    # chunks and embeddings for every current version
docker compose exec worker python -m onramp_scraper.rag.cli status          # pages and chunks per site
docker compose exec worker python -m onramp_scraper.graph.cli build         # graph facts from every page
docker compose exec worker python -m onramp_scraper.graph.cli resolve       # looser merges (each tagged with its rule)
docker compose exec worker python -m onramp_scraper.graph.cli embed         # node-name embeddings, used to find a question's entities
docker compose exec worker python -m onramp_scraper.graph.cli status        # nodes and edges per type
docker compose exec worker python -m onramp_scraper.graph.cli walk "Who directed the series Dragon Ball GT is a sequel to?"
docker compose exec worker python -m onramp_scraper.graph.cli communities  # communities and their reports, for global search
```

Embedding runs on the CPU (about one small chunk a second per worker), so the full corpus takes a few hours on 4 workers; the dashboard's **Indexing** panel shows the queue, chunk and graph counts and the model cost as it goes.

**In the UI:**

- **Ask** — a chat: pick a starting question or type one, optionally on one site. The backend chooses RAG, GraphRAG or a global search over the graph's community reports for each question (a small model reads it; `ROUTE_MODEL`), and the page animates how the answer is made: the choice and its reason, then each step as the worker reports it (RAG's two searches merging, GraphRAG's walk hop by hop, the tokens TOON saved). Each answer's `[n]` link to source cards (the source URL and our stored copy); a question the pages cannot answer is refused as "Not in the sources". In GraphRAG mode the facts walked are listed, with a link to the graph. The thread stays while the tab is open, and a follow-up ("who directed it?") is rewritten with the last few exchanges before the search; the page shows how it was read.
- **Graph** — find a node and draw its neighbourhood (1–3 hops) across the page; click a node to re-centre, click an edge or a fact to open a card over the graph with the pages and the exact text it was read from (Escape closes it).

**Evaluation.** 30 checked questions in [eval/questions.json](eval/questions.json); the runner asks each through `/ask` and a judge model grades the answers (results and the comparison in [eval/results/](eval/results/), [rag-vs-graph.md](eval/results/rag-vs-graph.md)):

```
uv run python scripts/eval/run.py                  # RAG, small chunks
uv run python scripts/eval/run.py --mode graph     # GraphRAG
```

**A changed page changes the answer:** `uv run python scripts/demo/answer_update.py` edits a test-site page, re-crawls it and asks the same question before and after ($10, then $19, with the old chunks gone).

**Database dump.** The whole database (pages, versions, chunks with their vectors, the graph) is in the repository as `backups/onramp-scraper-20261214.dump.part01`–`04` and its `.sha256`: GitHub refuses files over 100 MB, so the dump is stored in 90 MB parts.

```
python scripts/dump_db.py dump      # a new dump of the compose database, and its parts
python scripts/dump_db.py restore   # the latest dump into an empty compose database (joins the parts)
python scripts/dump_db.py join      # only rebuild the .dump from its parts
python scripts/dump_db.py check     # restore it into a throwaway database and query a second API on it
```

`restore` needs an empty database: from a fresh volume, `docker compose up -d postgres` before anything else (or `docker compose down -v` first, which deletes the current data); `--replace` drops an existing schema instead. Then `docker compose up -d --build --scale worker=4`: the `migrate` service finds the schema up to date. The requirements: [docs/phase2/SPEC.md](docs/phase2/SPEC.md).

## Failure demos

With the stack running (`docker compose up -d --scale worker=4`), each script causes one failure on the test site, watches the system recover and ends with PASS or FAIL and the evidence:

```
uv run python scripts/demo/run_all.py      # all four, about three minutes
uv run python scripts/demo/kill_worker.py  # docker kill a worker mid-page; another finishes it
uv run python scripts/demo/timeout.py      # a 40 s page times out at 30 s; the retry succeeds
uv run python scripts/demo/rate_limited.py # 429 with Retry-After: 10 is waited out exactly
uv run python scripts/demo/always_fail.py  # 5 failed attempts -> dead-letter queue -> admin retry
```

They need only Python 3.12 and Docker (`python scripts/demo/run_all.py` works too).

One more script shows versioning, not a failure: it edits a test-site page between two crawls and checks that the incremental crawl stores a new version of that page only.

```
uv run python scripts/demo/versions.py     # 4 pages unchanged (304), the edited one gets version 2
```

Without `uv` on the PATH, run any of them with the project's own Python: `.venv\Scripts\python.exe scripts\demo\versions.py` (Windows) or `.venv/bin/python scripts/demo/versions.py`.

## Sample export

```
uv run python scripts/export.py            # writes exports/<site>.jsonl and exports/manifest.json
```

It logs in as the viewer and writes 120 cleaned documents per site (multi-version documents and the seed pages first), each with its blocks, fields, links and hash, and every older version in full when a document has several. The committed sample is in [exports/](exports/). It holds 120 cleaned documents per site from the crawls of 2026-11-29, starting with the four franchises' pages.

## Configuration

| File | What |
| --- | --- |
| [.env.example](.env.example) | every setting with its default: ports, logins, `USER_AGENT`, retries, timeouts, heartbeats, autoscaling, model keys and which model plays each role |
| [config/sites.yaml](config/sites.yaml) | per site: seeds, URL patterns, depth and page limits, rate, HTTP or browser, cleaning rules, field selectors |

Sites are validated when the containers start, so a bad pattern or selector stops the stack with a clear message instead of failing mid-crawl.

## Test site

`testsite` is a local site we control, so the demos and the benchmark never stress a real server. Workers reach it at `http://testsite:8000`, your browser at http://localhost:9050.

| Path | Behaviour |
| --- | --- |
| `/catalog?page=1..30`, `/items/1..600` | 630 linked pages with nav, footer, ads, lists and tables |
| `/js/items/{id}[?late_ms=N]` | Content appears only after JavaScript runs (a second part N ms later) |
| `/editable/{slug}` | Pages to change between crawls (versioning demo) |
| `/slow/{id}?delay=S[&times=N]` | Answers after S seconds (the first N times only) |
| `/flaky/{id}?fail=N` | 503 for the first N requests, then 200 |
| `/throttle/{id}?retry_after=S` | 429 with `Retry-After` until S seconds pass |
| `/broken/{id}` | 503 forever |
| `/private/...` | Disallowed by its `robots.txt` |

Every page sends `ETag` and `Last-Modified` and answers `304` when unchanged. Edit, delete and reset pages:

```
curl -X PUT localhost:9050/_admin/editable/pricing -H "Content-Type: application/json" \
     -d '{"title": "Pricing", "paragraphs": ["The basic plan now costs $12."]}'
curl -X DELETE localhost:9050/_admin/editable/team
curl -X POST localhost:9050/_admin/reset
```

## Development

Python needs [uv](https://docs.astral.sh/uv/), which installs Python 3.12 and every dependency from `uv.lock`. The UI needs Node 22 or newer.

```
uv sync --all-extras                  # .venv from the lockfile, Playwright included
uv run playwright install chromium    # once, for the browser tests
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest                         # unit tests; integration tests are skipped without the variables below
```

Integration tests run against a real PostgreSQL and Redis. They **empty the tables**, so point them at throwaway containers, never at the compose database:

```
docker run -d --rm --name test-pg -p 127.0.0.1:55432:5432 -e POSTGRES_USER=scraper -e POSTGRES_PASSWORD=scraper -e POSTGRES_DB=scraper pgvector/pgvector:0.8.7-pg16
docker run -d --rm --name test-redis -p 127.0.0.1:56379:6379 redis:7-alpine
DATABASE_URL=postgresql://scraper:scraper@127.0.0.1:55432/scraper REDIS_URL=redis://127.0.0.1:56379/0 uv run pytest
```

The UI:

```
cd ui
npm ci
npm run dev          # http://localhost:5173, /api goes to the API on :9060
npm run lint && npm run typecheck && npm test && npm run build
```

On Windows, run `npm test` from a path that starts with a capital drive letter (`C:\...`): Vitest loads modules twice when the drive letter is lower case. On a slow machine add `-- --pool=threads --maxWorkers=1`.

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on every push: Python lint and types; unit, integration and browser tests with real PostgreSQL, Redis and Chromium; the UI's lint, types, tests and build; then it builds every image, starts the stack with two workers and checks it end to end.

| Directory | |
| --- | --- |
| `src/onramp_scraper/crawler` | URL normalization, robots.txt, rate limiting, HTTP and browser fetching, frontier |
| `src/onramp_scraper/processing` | cleaning, tables, document schema, site fields, change detection |
| `src/onramp_scraper/storage` | models, migrations, idempotent writes, queries |
| `src/onramp_scraper/worker` | the crawl pipeline, Celery app, retries, heartbeats, crawl runs, CLI |
| `src/onramp_scraper/api` | FastAPI app, auth, routes |
| `src/onramp_scraper/autoscaler` | the optional autoscaler |
| `src/onramp_testsite` | the local test site |
| `ui/` | React app and its nginx image |
| `scripts/` | failure demos, benchmark, export, fixture fetching, evaluation, database dump, report |
| `tests/` | unit, integration (real services) and browser tests; saved HTML in `tests/fixtures` |

## Documents

- **[docs/phase1/REPORT.pdf](docs/phase1/REPORT.pdf)** — the Phase 1 report: sites, architecture and diagrams, data model, fault tolerance and benchmark, compliance ([Markdown source](docs/phase1/REPORT.md))
- **[docs/phase2/REPORT.pdf](docs/phase2/REPORT.pdf)** — the Phase 2 report: architecture and the path to a cited answer, chunking, models and cost, the knowledge graph, the evaluation, RAG against GraphRAG, the web UI ([Markdown source](docs/phase2/REPORT.md)); rebuild both with `uv run python scripts/build_report.py`
- [docs/phase2/SPEC.md](docs/phase2/SPEC.md) — the Phase 2 requirements
- [graph/ontology.md](graph/ontology.md) — the knowledge graph's node and edge types, identity rules and examples
- [eval/results/rag-vs-graph.md](eval/results/rag-vs-graph.md) — RAG against GraphRAG per category, with three failures examined
- [docs/phase2/VIDEO.md](docs/phase2/VIDEO.md) — the video's shot list
- [src/onramp_scraper/prompts/](src/onramp_scraper/prompts/) — the prompt templates (answer, graph extraction, judge)
- [docs/phase1/SPEC.md](docs/phase1/SPEC.md) — the Phase 1 requirements
- [docs/DECISIONS.md](docs/DECISIONS.md) — the stack, each choice with the alternative rejected and why
- [docs/phase1/SITES.md](docs/phase1/SITES.md) — the theme, the three sites and the candidates rejected
- [docs/phase1/COMPLIANCE.md](docs/phase1/COMPLIANCE.md) — robots.txt, terms and rate limits per site
- [docs/phase1/DATA_MODEL.md](docs/phase1/DATA_MODEL.md) — tables, versioning, removal and the full-text index
- [docs/phase1/BENCHMARK.md](docs/phase1/BENCHMARK.md) — 1, 2, 4 and 8 workers, and where scaling stops
