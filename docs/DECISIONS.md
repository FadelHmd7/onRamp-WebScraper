# Technology decisions

Each choice names one rejected alternative and the reason, as the report requires (section 5). Phase 2 reuses this codebase, so choices also favour what Phase 2 is likely to need.

## Architecture at a glance

```mermaid
flowchart LR
    UI["ui<br/>React SPA on nginx"] -->|/api| API["api<br/>FastAPI"]
    API --> PG[(postgres<br/>pages, versions, links,<br/>full-text index, DLQ, users)]
    API --> MQ[[rabbitmq<br/>crawl queue]]
    API --> RD[(redis<br/>seen-set, rate limits,<br/>robots cache, heartbeats)]
    MQ --> W1["worker ×N<br/>Celery, 1 task each"]
    W1 --> PG
    W1 --> RD
    W1 -->|HTTP or headless browser| WEB((Sites A, B, C<br/>and local testsite))
    AS["autoscaler (bonus)"] -->|queue depth| MQ
    AS -->|scale worker| DOCKER[(Docker API)]
```

Every box is its own container. Workers hold no state. They share only the queue (RabbitMQ), the database (Postgres) and the cache (Redis), which is what the rubric asks for.

## Choices

| Concern | Choice | Rejected | Why |
| --- | --- | --- | --- |
| Language | **Python 3.12** | TypeScript / Node | The work is mostly fetching, parsing, cleaning and validating HTML. Python has mature tools for each step (BeautifulSoup, Pydantic, Playwright, protego), and FastAPI generates the OpenAPI spec from the same Pydantic models. Node with BullMQ would also work, but the cleaning and validation code is shorter and clearer in Python. |
| Job queue | **Celery 5 with RabbitMQ as broker** | Celery with Redis as broker | `docker kill` on a worker closes its connection to RabbitMQ, and RabbitMQ re-queues the unacknowledged job **at once**. With Redis as broker, the job only comes back after a visibility timeout (one hour by default). Settings: `acks_late=True`, `reject_on_worker_lost=True`, `prefetch_multiplier=1`, concurrency 1 per container, `broker_heartbeat=5`. The heartbeat matters: a killed container does not always get to close its connection (its network disappears first), and then RabbitMQ only learns of the death from missed heartbeats. Measured in `scripts/demo/kill_worker.py`: one kill left the job stuck about 30 s with the default; with 5 s heartbeats another worker takes over within about 15 s at worst. |
| Shared coordination | **Redis 7** | Postgres advisory locks / tables | Rate limiting runs before every request from every worker, so it must be fast and atomic. A Lua token bucket in Redis runs as one atomic step. The seen-set (`SADD`), robots cache (TTL) and worker heartbeats (keys that expire) fit Redis well. |
| Primary database | **PostgreSQL 16** | MongoDB | Versions, links and crawls are relational. `INSERT … ON CONFLICT` makes writes idempotent. `JSONB` stores content blocks without losing structure. The built-in full-text search covers search, and `pgvector` can be added in the same database for Phase 2. |
| Full-text search | **Postgres `tsvector` + GIN index, `ts_headline` snippets** | Elasticsearch / Meilisearch | A real inverted index with highlighted snippets, and no extra service to keep in sync. At a few thousand documents Postgres is fast enough. |
| ORM and migrations | **SQLAlchemy 2 + Alembic** | Hand-written SQL files | Typed models, versioned migrations that run on startup, and plain SQL is still available where it reads better (FTS, upserts). |
| Static fetching | **httpx** | requests | Strict timeouts, connection pooling, sync and async clients, and easy `ETag` / `If-Modified-Since` requests. |
| JavaScript rendering | **Playwright (Chromium)**, only for sites configured `fetch_mode: browser` | Selenium | Waits for the network to go quiet and for selectors without extra setup, and has an official Docker image. The browser starts lazily, so static sites never pay for it. |
| HTML parsing | **BeautifulSoup 4 + lxml** | selectolax | Cleaning changes the page tree (removing nav, footer, ads). BeautifulSoup does this clearly, and lxml keeps it fast. selectolax is faster but its tree-editing API is thinner. |
| robots.txt | **protego** | `urllib.robotparser` (standard library) | protego follows RFC 9309: `*` and `$` wildcards, longest-match rule and `Crawl-delay`. The standard-library parser does not handle wildcards. |
| Document schema | **Pydantic v2** | Database constraints only | Rejections come with a readable reason we can log, and the same models feed the API docs. Database constraints stay as a second check. |
| API | **FastAPI** | Django REST Framework | OpenAPI/Swagger comes straight from type hints, and dependency-based role checks are short. DRF brings its own ORM and admin, which we do not need. |
| Auth | **JWT bearer tokens (PyJWT), Argon2 password hashes, users in Postgres** | Server-side sessions | Stateless, works the same for the SPA, curl and Swagger "Authorize". Roles are a claim checked by one FastAPI dependency. |
| Web UI | **React + Vite + TypeScript, served by nginx** (nginx also proxies `/api`) | Server-rendered Jinja + HTMX | A separate UI container that uses only the public API proves the API is complete, and a React app is easier to grow for Phase 2. The nginx proxy means no CORS setup. |
| Tables (extra content type) | **HTML tables stored as header + rows** | Linked PDF text extraction | Every theme has tables, and they need no extra libraries. PDFs can be added later if a site links many. |
| Tooling | **uv, ruff, pytest, mypy** | pip + flake8 + black | One fast tool for dependencies with a lockfile (reproducible CI), and one tool for lint and format. |
| CI | **GitHub Actions** | GitLab CI | The repository is on GitHub. |
| Failure and benchmark target | **Local `testsite` container** (FastAPI) | Real sites | Delays, 429s, always-failing URLs, editable pages and 500+ paginated pages on demand, without stressing anyone's server. |
| Autoscaling (bonus) | **Small `autoscaler` container: reads queue depth from the RabbitMQ management API, scales `worker` through the Docker API** | Kubernetes + KEDA | Stays within Docker Compose, which the brief already uses. |

## Phase 2: models

The constraint: **no paid API key**. Every model is free to use, and the point is to show the system works and that the design does not depend on one vendor. All calls go through one interface (`ai/client.py: ModelClient`, with `complete`, `complete_json` and `embed`), and callers name a role (`answer`, `extract`, `judge`), never a model. Which model plays a role is a `provider:model` setting, so switching provider is a change of `.env`, never of code (`docs/phase2/SPEC.md`).

Size of the job, measured on the Phase 1 data (current versions): about 9.3 million characters (≈2.3 million tokens), most of it AniChart's 164 season pages (4.7 M characters) and aniSearch's index (4.0 M). That is far beyond any free LLM quota if every chunk went to an LLM, which shaped the choices below.

| Concern | Choice | Rejected | Why |
| --- | --- | --- | --- |
| Embeddings | **Local: `BAAI/bge-small-en-v1.5` (384 dimensions) with fastembed (ONNX on CPU), built into the worker image** | Gemini `gemini-embedding-001` through the free API | Embedding is the most frequent call (every chunk, every question). Locally it has no quota, no network and no cost, and the results never change because a provider updated a model. Measured on this laptop: about 9 short chunks per second per process, but only 0.85 small (200-token) and 0.26 large (450-token) chunks per second per worker with four workers busy, since the model's cost grows with length; the whole corpus takes over an hour on 4 workers. That is still free, offline and run once: the embedding cache means a re-crawl only embeds the text that changed. A hosted embedding model would be better at retrieval, but every chunk and every question would use free-tier quota, and the full corpus would take days at free-tier request rates. |
| Answers (`answer`) | **Groq `openai/gpt-oss-120b`, free tier** (changed in M2 from Gemini `gemini-3.5-flash`) | Gemini `gemini-3.5-flash` | Gemini's free tier turned out to allow only 20 answer requests per day per model (checked from its 429 response on 2026-12-06), less than one evaluation run of 30 questions. Groq allows 1,000 requests per day; its 8,000 tokens per minute is about three answers with eight small chunks, and the client waits out a 429. The model follows "answer only from these sources, cite `[n]`" well in the R6/R7 checks. |
| Graph extraction (`extract`) | **Gemini `gemini-3.5-flash-lite`, free tier** | Local model through Ollama | The cheapest Gemini model on quota, and fast (under a second for a small JSON answer). A local 7–8 B model would cost nothing and have no quota, but on this 4-CPU machine it generates a few tokens per second: hours for what Gemini does in minutes. Ollama stays available as a provider (`EXTRACT_MODEL=ollama:...`). |
| Evaluation judge (`judge`) | **Groq `qwen/qwen3.8-27b`, free tier** (changed in M2 with the answer model) | The answer model judging itself | A different model family from the one being graded, so the judge does not favour its own phrasing. Judging needs few calls (30 questions per run), well within Groq's 1,000 requests a day; its own token budget per minute is separate from the answer model's. Hand-checked against 10 answers in B3. |
| Model API | **One small OpenAI-compatible client over httpx** (`ai/chat.py`) | Each vendor's SDK (google-genai, groq) | Gemini, Groq, OpenRouter and Ollama all accept the same `/chat/completions` request, so a provider is a base URL and a key. No extra dependencies, and the error handling (429 → retry after `Retry-After`, 5xx → retry, 4xx → fail) is written once. |
| Free-tier quotas | **The Phase 1 Redis rate limiter, keyed per provider** (`model:gemini`) | Each worker sleeping between calls | Same reason as for websites: N workers must stay under one shared requests-per-minute limit. A 429 pauses that provider for every worker; a spent daily quota makes jobs retry with backoff and finally wait in the dead-letter queue, to be retried the next day. |
| OpenRouter | **Configured as a provider, not used by default** | — | Its `:free` models allow only 50 requests a day without a $10 credit purchase, too few for extraction. |
| Cost | **Every call recorded in `model_calls`** (provider, model, purpose, tokens, cost, time, error) | Counting from provider dashboards | The total cost of indexing is one SQL query. On free tiers it is $0. `MODEL_PRICES` can hold list prices to show what the same run would cost on a paid model. |

## Phase 2: vector store

| Concern | Choice | Rejected | Why |
| --- | --- | --- | --- |
| Vector store | **pgvector in the existing PostgreSQL** (image `pgvector/pgvector:0.8.7-pg16`, also in CI) | Qdrant as a separate service | Chunks live next to the versions they come from: a new version's chunks replace the old ones in the same transaction as any other write, and a deleted version takes its chunks with it (`ON DELETE CASCADE`). Hybrid search is two queries on one table: the generated `tsvector` (GIN) for keywords and the embedding (HNSW) for meaning. The corpus is a few tens of thousands of chunks of 384 dimensions, well within what pgvector's HNSW handles on one server. Qdrant is faster at millions of vectors and filters during the search, but it would be a fourth stateful service to run, back up and keep in step with PostgreSQL. |
| Index | **HNSW, cosine distance** (`vector_cosine_ops`) | IVFFlat | HNSW needs no training data and keeps its quality as rows are added, which suits a corpus that grows with each crawl. bge-small vectors are compared by cosine. |
| Embedding cache | **Table `embedding_cache`, keyed on `(model, content_hash)`** | Re-embedding every chunk of a new version | A page that changed in one paragraph keeps most of its chunks word for word; only the new texts are embedded. Keyed by model, so switching model never mixes vectors. |
| Chunking | **Structure-aware, two settings: `small` (200 tokens, 30 overlap) and `large` (450, 60)** (`rag/chunker.py`) | Fixed windows of N characters | A window cuts tables mid-row and mixes the end of one show with the start of the next. Following the cleaned blocks keeps a table's rows with their header, a list's items whole and an AniChart card with its show's name, and the heading path (page > section > card) gives every chunk its context. `large` stays below 512 tokens, where bge-small stops reading. Which setting retrieves better is measured in Part B. |
| Token counts | **Estimated: words and punctuation × 1.3** | The embedding model's own tokenizer | The chunker then runs anywhere (API, tests, CI) without the model files. Measured against the real tokenizer on 2,000 stored paragraphs: 1.0 to 1.22 real tokens per estimated one, so 1.3 is a safe margin. |
| Indexing | **A Celery `index` queue, consumed by the same workers as `crawl`** (`rag/indexing.py`) | A separate indexer service; indexing inside the crawl job | Every new version is indexed without slowing the crawl job that stored it, and the Phase 1 machinery comes for free: `acks_late`, the retry backoff and the dead-letter queue (now with `kind = 'index'` rows). Separate queues let the autoscaler and RabbitMQ's console show crawl and indexing backlogs apart. The same workers take both, because a worker image already has the embedding model and both kinds of job are short. |
| Hybrid fusion | **Reciprocal rank fusion (k = 60) of a keyword list and a vector list, 50 candidates each** (`rag/retrieval.py`) | A weighted sum of the two scores | `ts_rank_cd` and cosine similarity are on unrelated scales, so any weight is arbitrary and changes with the query. RRF only uses ranks: a chunk near the top of both lists wins. The response shows each side's rank and score, so the fusion can be checked. |
| Keyword side | **The question's words joined with OR** (`websearch_to_tsquery`, ANDs turned into ORs), **ranked by the number of different question words matched, then by how much of the page title is question words and by `ts_rank_cd`**; task words ("compare", "explain") and our site names are left out of this side | Phase 1's AND search; `ts_rank_cd` alone | A natural question rarely has all its words in one chunk, so AND finds almost nothing for questions. Each later rule fixes a miss found in R6 and R7's real checks, and each has a test that fails without it. Ranked by `ts_rank_cd` alone, "related anime" lists that repeat "One Piece" forty times beat the aniSearch facts chunk. Among equal matches, the TV series page ("One Piece (TV 1999)") lost to specials with longer titles. In "Compare … on ANN and aniSearch", "compare" matched ANN's "compare ratings" links. The vector side keeps the whole question. |
| Answer refusals | **The server decides what counts as an answer**: a citation number that matches no retrieved chunk is removed, an answer with no valid citation is returned as a refusal (`uncited`), and so are "nothing retrieved" (`no_sources`) and the model's own refusal (`not_in_sources`) (`rag/answer.py`) | Trusting the model's text and citations | The free models sometimes cite a number they were not given or answer from memory. Only what the sources support is shown as an answer; a partial answer is kept, with what is missing said (the prompt asks for that). |
| Sources per site | **In `/ask`, at most half the sources from one site while other sites have candidates** (`cap_per_site`, `site_quota`); places one site cannot share are filled from it anyway | The fused top-k alone; a fixed number of places per site | The fused list often fills every place from one site, so "compare ANN and aniSearch" could not be answered. A cap keeps fusion's order and never adds a weak chunk just to fill a site's places; with one matching site, nothing changes. `GET /search/hybrid` shows plain fusion unless `max_per_site` is given. |
| Query-time model work | **A `query-worker` service on its own `query` queue; the API waits for the result (Redis result backend)** | The API embedding queries itself; the same workers as indexing | The API image stays small and holds no model or key. A separate worker means a search never waits behind a several-minute indexing job (a worker runs one job at a time). |
| Image change | **Existing data kept: the database was dumped, then reindexed under the new image** | Dump and restore into a new volume | The old image was Alpine (musl) and the new one Debian (glibc); the data files are compatible, but `en_US.utf8` sorts differently, so every index on text is rebuilt once with `REINDEX DATABASE`. |

## Branching

- `main` holds released work only. It gets the planning docs and the project skeleton now, and the finished Phase 1 at the end.
- `phase-1` holds all Phase 1 work, one commit per tracker task. When Phase 1 is complete, it merges into `main` through a pull request and is tagged `v1.0-phase1`.
- `phase-2` will branch from `main` after that merge.
