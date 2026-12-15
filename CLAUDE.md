# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

A distributed, fault-tolerant web crawler (onRamp bootcamp, Phase 1) with RAG question answering over its data (Phase 2, Track 1: RAG and GraphRAG). The graded requirements are in `docs/phase1/SPEC.md` and `docs/phase2/SPEC.md`; `trackers/phase1-TRACKER.md` and `trackers/phase2-TRACKER.md` (git-ignored, local only) list every task with its "done when" check. The stack choices and the alternatives rejected are in `docs/DECISIONS.md`.

## Commands

Python uses [uv](https://docs.astral.sh/uv/) (Python 3.12, lockfile `uv.lock`). If `uv` is not on PATH, the same tools are in `.venv/Scripts/` (Windows) or `.venv/bin/`.

```
docker compose up -d --build              # whole stack; no .env needed for local use
docker compose up -d --scale worker=4     # more workers, even mid-crawl
docker compose --profile autoscale up -d  # optional queue-based autoscaler
docker compose down                       # stop (add -v to DELETE all data volumes)

uv sync --all-extras                      # venv, Playwright included
uv run playwright install chromium        # once, for browser tests
uv run ruff check . && uv run ruff format --check . && uv run mypy   # mypy is strict, src/ only
uv run pytest                             # unit tests; integration tests skip without the env vars below
uv run pytest tests/unit/test_urls.py::test_name   # one test
```

Integration tests run against a real PostgreSQL and Redis and **empty the tables**, so point them at throwaway containers, never at the compose database:

```
docker run -d --rm --name test-pg -p 127.0.0.1:55432:5432 -e POSTGRES_USER=scraper -e POSTGRES_PASSWORD=scraper -e POSTGRES_DB=scraper pgvector/pgvector:0.8.7-pg16
docker run -d --rm --name test-redis -p 127.0.0.1:56379:6379 redis:7-alpine
DATABASE_URL=postgresql://scraper:scraper@127.0.0.1:55432/scraper REDIS_URL=redis://127.0.0.1:56379/0 uv run pytest
```

Markers: `integration` (needs Postgres/Redis), `browser` (needs Chromium).

UI (`ui/`, React 19 + Vite, Node 22+):

```
cd ui && npm ci
npm run dev            # http://localhost:5173, proxies /api to the API on :9060
npm run lint && npm run typecheck && npm test && npm run build
npx vitest run src/pages/Dashboard.test.tsx   # one file
```

On Windows, run `npm test` from a path with a capital drive letter (`C:\...`); Vitest loads modules twice otherwise. On a slow machine add `-- --pool=threads --maxWorkers=1`.

Other entry points: the indexing CLI `docker compose exec worker python -m onramp_scraper.rag.cli index [--site ann] [--wait]|status` (backfills versions not yet chunked and embedded), the crawl CLI `docker compose exec worker python -m onramp_scraper.worker.cli start|wait|workers|dead|retry ...`, migrations `python -m onramp_scraper.storage.migrate [downgrade base]`, failure demos `uv run python scripts/demo/run_all.py` (stack running with 4 workers), sample export `uv run python scripts/export.py`, report PDF `uv run python scripts/build_report.py`.

Ports: UI 9070, API 9060 (Swagger at `/docs`), local test site 9050, RabbitMQ console 15672. Dev logins: `admin`/`admin-dev-password`, `viewer`/`viewer-dev-password`.

## Architecture

Compose services: `postgres` (with pgvector), `redis`, `rabbitmq`, a one-shot `migrate` (schema, syncs `config/sites.yaml` into the `sites` table, seeds the two users; API and workers wait for it), `api` (FastAPI), `worker` (Celery, scaled; queues `crawl` and `index`), `query-worker` (Celery, queue `query`: model work the API waits for), `ui` (nginx serving the React build, proxying `/api`), `testsite` (a local site we control), and the opt-in `autoscaler`.

**A URL's life.** `POST /crawls` or the CLI calls `worker/runs.py:start_crawl`. It creates the crawl row, passes the seeds through the frontier and sends one Celery job per URL to RabbitMQ. A worker runs `worker/pipeline.py:process(job)`:

1. Skip the job if its crawl was cancelled (status `failed`) or the URL already has a final status (a duplicate delivery).
2. `PoliteFetcher` (`crawler/fetch.py`) checks robots.txt, waits for a slot from the shared rate limiter, then fetches over HTTP or headless Chromium (`crawler/browser.py`). The site config picks the mode per site. Redirects are not followed in the client: the target re-enters the pipeline as a new URL, so robots and scope are checked again.
3. `processing/` cleans the HTML into ordered typed blocks (`clean.py`), extracts tables and site-specific fields by CSS selectors (`fields.py`), validates the document (`document.py`) and hashes it to detect changes (`changes.py`).
4. `storage/writes.py` stores the page, fetch, version (only when the hash changed) and links in one transaction.
5. New links go through the frontier and are enqueued as child jobs.
6. Retryable failures are re-sent with backoff; after the last attempt the job goes to the dead-letter queue (`_retry_or_bury`).

**Shared state in Redis, all of it atomic Lua or locks:**
- the per-crawl frontier: "seen" set plus page budget (`crawler/frontier.py`)
- the per-host rate limiter (GCRA), so N workers together never exceed a site's rate (`crawler/ratelimit.py`)
- the robots.txt cache (`crawler/robots.py`, parsed with protego)
- worker heartbeats (`worker/heartbeat.py`), which `/health` and the dashboard read

**Fault tolerance** comes from the Celery settings in `worker/app.py`: `acks_late`, `reject_on_worker_lost`, prefetch 1 and a 5 s broker heartbeat. A killed worker's job is redelivered, so **every write must be idempotent**. `storage/writes.py` keys each row on a natural unique key, and `crawl_urls` (one row per URL per crawl, PK `(crawl_id, url)`) is the crawl's ledger. Progress is a count by status. A crawl finishes when nothing is `queued`; only a full-depth crawl from the configured seeds may mark unreached pages `removed`. Celery acknowledges a job that raises or times out even with `acks_late`, so `pipeline.process` turns any exception into its own retry (never let one escape), and `worker/reconcile.py` resends jobs lost anyway: once a minute, while the crawl queue is empty, URLs `queued` for over `STALLED_JOB_AFTER` seconds are sent again.

**Sites** are entirely config-driven: `config/sites.yaml` holds seeds, include/exclude patterns, depth and page limits, rate, `http` or `browser` fetch, cleaning rules and field selectors. It is validated at startup (`src/onramp_scraper/sites.py`), so a bad selector stops the stack. The theme is anime, and every site starts from Dragon Ball, One Piece, Naruto and Detective Conan:

| Key | Site | Role | Notes |
| --- | --- | --- | --- |
| `ann` | Anime News Network encyclopedia | static | `Crawl-delay: 2`. The huge `#credits` table is removed from content and kept as the `staff` field. |
| `anichart` | AniChart | javascript | 164 seeded season pages, depth 0 (seasons do not link to each other). `browser_hosts` allows only the app and `graphql.anilist.co`; `browser_scroll` renders lazy cards. |
| `anisearch` | aniSearch | paginated | 537-page index plus show pages. |
| `testsite` | local test site | test | Ours; failure modes for demos and the benchmark. |

Why these sites, and the evidence for each rule, are in `docs/phase1/SITES.md` and `COMPLIANCE.md`. Saved HTML for the unit tests is in `tests/fixtures/<site key>/`. `scripts/fetch_fixtures.py` re-fetches it and renders JavaScript pages through the crawler's own `BrowserFetcher`, so a fixture is exactly what a worker sees. `tests/unit/test_site_selectors.py` fails if any field, remove or title selector in `sites.yaml` matches nothing on a saved page.

**Phase 2 (RAG)** (`rag/`, `ai/`, `prompts/`). Models are free only: chat through Gemini or Groq (keys in the git-ignored `.env`), embeddings local with fastembed (`BAAI/bge-small-en-v1.5`, 384 dimensions). Every model call goes through `ai/client.py: ModelClient`, which rate-limits and records calls in a ledger; tests use `ai/fake.py`.
- **Indexing:** a crawl that stores a new version sends an `index.version` job to the `index` queue. `rag/indexing.py` chunks the version (`rag/chunker.py`, settings `small` and `large`, `CHUNK_SETTINGS`), embeds the chunks (with an `embedding_cache` keyed by text hash) and replaces that page's chunks in one transaction (`storage/chunks.py`). Failed jobs go to the same dead-letter table with `kind = 'index'`. Embedding is slow on CPU (about 1 small chunk a second per worker).
- **Query path:** the API never loads a model. `/search/hybrid` and `/ask` send a job to the `query` queue, served by the separate `query-worker` service, and wait for the result through the Redis result backend (`rag/service.py: CeleryQueryRunner`); 503 when no worker answers. Tests swap in `LocalQueryRunner`.
- **Retrieval** (`rag/retrieval.py`): a keyword side (OR of the question's words, ranked by distinct words matched, then title share and `ts_rank_cd`, ignoring task words and site names) and an HNSW vector side, fused by RRF. `/ask` caps each site at half the sources so that answers can compare sites.
- **Answers** (`rag/answer.py`, prompt `prompts/answer_rag.md`): the model answers in JSON from numbered chunks; the server drops citations of chunks it did not retrieve and returns `refused: true` when nothing supports an answer.

**Knowledge graph (Part C)** (`graph/`, ontology in `graph/ontology.md`). Tables `kg_node` (unique `(type, key)`), `kg_alias`, `kg_edge`, `kg_evidence` (each fact's page, version, chunk or field and the quoted span), `kg_rejections`, `kg_extraction_cache`.
- **Building:** after an index job, `graph/jobs.py: graph_version` writes the version's selector facts (`selectors.py`, no LLM), then sends only the chunks that carry relations (`wanted`) to the `extract` model (`extract.py`, prompt `prompts/extract_graph.md`, cached per chunk hash). `store.py: write_facts` resolves mentions to nodes by the identity keys (`identity.py`), replaces the page's evidence and deletes edges and nodes left without evidence, all under one advisory lock. `resolve.py` applies the looser merge rules; every merge is tagged in `kg_alias.rule`.
- **CLI:** `python -m onramp_scraper.graph.cli build|resolve|merges|status|extract --url ...|embed|walk "question" [--links]|links [--drop]`. `embed` fills `kg_node.embedding` (node names), which entity finding uses. `links` turns Phase 1 links between two works' pages into `LINKS_TO` edges (`graph/links.py`), which the walk takes only with `links: true`.
- **Answering:** `/ask` with `"mode": "graph"` (`graph/retrieval.py: ask_graph`) finds the question's entities (alias n-grams, plus name embeddings), walks up to `depth` hops with one `WITH RECURSIVE` query, and gives the model the facts as one "graph facts" source per page, then their chunks and hybrid results. `/graph/nodes?q=`, `/graph/nodes/{id}/neighbors?depth=` and `/graph/edges/{id}` (the edge's evidence) serve the UI; `/stats/index` gives the dashboard's indexing figures (index queue, chunks, graph size, model use).

**API** (`api/`): JWT auth with two roles, `admin` and `viewer`. Only `/health` and the login are public. The role is read from the database on every request, not from the token. Ten wrong passwords for one username within 15 minutes lock it (429 with `Retry-After`, counted in Redis). Path ids are bounded by their column type (`api/schemas.py: RowId`), so an oversized id is a 422, not a database error. `tests/integration/test_api_roles.py` holds a matrix of every route and its role and fails when a route is missing, so add new routes there. Search uses a PostgreSQL GIN full-text index with `ts_headline` snippets.

**UI** (`ui/src/`): every request goes through `api.ts`. Live data uses `usePolling` (3 s; pauses while the tab is hidden; reloads at once when its loader changes). `<AdminOnly>` hides admin actions from viewers, and the API enforces the roles anyway. UI tests replace `fetch` with `fakeApi` from `test-utils.tsx`.

- **Look:** an anime-style robot city, all in SVG and CSS with no image assets. `components/Robot.tsx` is the one mascot in six moods (`idle`, `working`, `done`, `waiting`, `retrying`, `dead`); `components/Scenery.tsx` is the skyline, trees and petals; `components/Icon.tsx` holds the line icons.
- **Styling:** one stylesheet, `styles.css`: design tokens first (light on `:root`, dark on `:root[data-theme="dark"]`), then a section per page. `theme.tsx` sets `data-theme` on `<html>` (system default, plus a remembered toggle in the navbar). Use the tokens; do not hard-code colours in components.
- **Dashboard:** `pages/Dashboard.tsx` only wires the panels in `pages/dashboard/` (stats, start a crawl, crawls, workers, dead-letter queue, indexing). The admin's start-a-crawl bar is passed into the yard through `RobotYard`'s `controls` slot. Sign out lives in the navbar's avatar menu (`components/UserMenu.tsx`).
- **Ask and Graph:** `pages/Ask.tsx` asks `/ask` in RAG or GraphRAG mode and links each `[n]` to its citation. `pages/Graph.tsx` (lazy-loaded, URL `?node=&depth=`) draws a node's neighbourhood with Cytoscape (`components/GraphCanvas.tsx`, node colours in `graphTypes.ts`) and lists the same facts as buttons; picking one shows its evidence. Tests mock `GraphCanvas`: Cytoscape needs a real canvas.
- **The yard:** `components/yard/`. `RobotYard.tsx` places each worker from `/health` at the dock or at the building of the site it is fetching. `hooks.ts` has the watched crawl's feed (`GET /crawls/{id}/urls`) and the walk animation. `Lanes.tsx` shows finished, dead-letter and failed pages. Workers are nicknamed `Robo-N` by sorted container id (`helpers.ts`).
- **Tooltips:** robots carry `data-tip` (a CSS tooltip) plus visually hidden text for screen readers; tests read those, not `title`.

## Gotchas

- `crawls.seeds` is JSONB: Python `None` is stored as JSON `null`, not SQL `NULL`. Test with `jsonb_typeof(seeds) = 'null'` (see `storage/crawls.py:active_whole_site_crawl`).
- A crawl with status `failed` means it was cancelled by hand. Workers drop its jobs, and dead-letter retries for it are refused with 409.
- `POST /crawls` refuses (409) a second whole-site crawl of a site while one is queued or running, using a per-site advisory lock. Crawls with custom seeds (demos, CLI) are exempt.
- Schema changes need an Alembic migration in `storage/migrations/versions/`. `test_migrations.py` checks that the migrations match the models.
- The HNSW index is used only while the vector search orders by distance alone on `chunks` (the materialised CTE in `rag/retrieval.py: _VECTOR`). Adding a tie-breaker or joining `pages` inside it makes PostgreSQL sort every chunk instead.
- Model keys live only in `.env`: never commit, log or echo them.
- Every Anime key holds its first year (`one piece|1999`); a year-less mention gets `title|?` and joins the one dated node of that title and a compatible format. A film and a TV series of the same name and year are different nodes: ANN gives some films the series' name as another title.
- Never bypass a site's bot protection or robots.txt: the assignment forbids it. Every request sends `USER_AGENT`, which must identify the project.
- Probe a candidate site with the real `USER_AGENT`, not a browser one. Some sites serve different HTML to crawler-looking agents: AniList sends pre-rendered pages to any agent that names a contact, which is why it is not the JavaScript site.
- `http_fetch_robots()` takes the robots.txt URL itself: pass it through `robots_url()` first, or it parses the home page as rules and allows everything.
- A site's `cover` rule fills `pages.cover_url`, which is outside the hashed content on purpose: a field there would give every page a new version. Backfill old pages with `python -m onramp_scraper.storage.covers`.
- The document schema rejects pages over 2,000,000 characters of text (`processing/document.py`). Long-running series on ANN exceed it unless `#credits` is removed.
- A rendered page passes through every `browser_hosts` route, the page's own URL included, so a site's own host must be listed.

## Workflow

- Work on the phase's branch (`phase-2` now), with one commit per finished tracker task, after lint, types and tests pass and the task's row is marked done.
- Do not push; the user pushes.
- `main` gets only the final merge.
