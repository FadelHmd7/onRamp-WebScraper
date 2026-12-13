# The course's lessons, and where this project applies them

Each of the course's 16 handbooks was read in full and checked against the code on 12 December 2026 (tracker L1 and L2). For each lesson: where the project applies it, or why it does not. **Applied** means the code was read, not assumed. The gaps at the end are ranked; the two real bugs were fixed at once (G1, G2), and four more gaps on 13 December (G3, G5, G6, G8, tracker M7).

## The AI sessions

### RAG Engineering

| Lesson | In this project | |
| --- | --- | --- |
| Build in order: model, token budget, prompt, output rules; then clean, chunk, embed, cache | Free models chosen by measurement (report section 4); prompts sized to Groq's 8,000 tokens a request; `prompts/answer_rag.md` | Applied |
| Chunk with overlap or on semantic boundaries | Structure-aware chunks with 30 tokens of overlap; never across a section, tables split between rows (`rag/chunker.py`) | Applied |
| Cache what is expensive to recompute | `embedding_cache` by model and text hash; `kg_extraction_cache` by model, prompt and chunk hash; answers cached in evaluation | Applied |
| Hybrid search: keyword and vector, fused by Reciprocal Rank Fusion, k = 60 | `rag/retrieval.py`: GIN full text and HNSW vectors, RRF with k = 60 | Applied |
| Full-text column generated, with `coalesce`, and a GIN index | Generated `tsvector` on `chunks` and `document_versions` | Applied |
| HNSW (or IVFFlat) instead of brute force | HNSW on `chunks.embedding`; a test fails if the plan stops using it | Applied |
| Same embedding model for documents and questions | One model (`bge-small-en-v1.5`); the cache key includes the model | Applied |
| Apply tenant filters in the query, never in the model | No tenants; the site filter is in the SQL of both searches | Applied (as site filter) |
| Retrieve 10 to 20 candidates, then rerank to a few | 50 per side, RRF, top 8; optional cross-encoder on the fused 30 (62% → 73% answerable, but 30–45 s on CPU, so per request) | Applied |
| Retrieval unit tests: expected document in the top k | Recall@5 for every evaluation question (85% RAG, 100% GraphRAG) | Applied |
| Grounding rules with an explicit "I don't know" | `refused: true` path; the server drops citations of unsent sources; all 4 unanswerable questions refused | Applied |
| Fact-check claims with a second model | A judge from another family (`qwen3.8-27b`) grades each answer against the expected answer and sources | Partly: answer-level, not claim by claim |
| Static prompt content first, variable last (prompt caching) | Rules first, sources and question last | Applied |
| Model size matched to the task | `gpt-oss-20b` routes, `gpt-oss-120b` answers and extracts | Applied |
| Rewrite follow-up questions using the conversation | The page sends the last 3 exchanges; the route call rewrites the question to stand alone before the search (`rag/router.py`) | Applied (G3, **fixed**) |
| A distance threshold, so weak context is not sent | `MIN_SIMILARITY` 0.60 on the vector side: a question no chunk comes near is refused without calling the model; tuned on 30 + 10 questions (`scripts/eval/threshold.py`) | Applied (G6, **fixed**) |
| Default to RAG; GraphRAG only where it demonstrably fails | Measured: GraphRAG wins multi-hop (38% → 62%), loses comparisons; the router sends 73% of questions to RAG | Applied |

### GraphRAG (session 18)

| Lesson | In this project | |
| --- | --- | --- |
| A graph is two tables; start in a relational database, not Neo4j | `kg_node`, `kg_edge` in PostgreSQL; Neo4j measured and not needed now (report section 5) | Applied |
| Decide the entity types first; they drive the prompt | `graph/ontology.md` written before the code; types and allowed ends in `prompts/extract_graph.md` | Applied |
| Store the source chunk on every edge | `kg_evidence`: page, version, chunk or field, and the quoted text | Applied, stricter: the quote must be in the chunk |
| Clean names (lowercase, drop titles, punctuation) and match on name **and** type | `graph/identity.py`; Anime keyed by title and year; looser merges tagged and checked by hand (19 of 20 right) | Applied |
| Over-merging is worse than under-merging | Every wrong merge found led to a narrower rule and a test (report section 5) | Applied |
| About 600-token chunks for extraction | Extraction requests carry up to 600 tokens (`BATCH_TOKENS`) | Applied |
| One chunk per extraction call | Up to 3 small chunks per call (600 tokens in all); measured: 3 *long* lists in one call lost half the relations, so long chunks go alone | Partly, measured |
| A strength score per relationship, shown to the user | No score: each fact carries its quoted evidence, shown in the graph view | Replaced by evidence |
| Node summaries, embedded, to find start nodes | Node *names* are embedded (`graph/cli.py embed`); no LLM summaries | Partly |
| Communities and community reports, global search for big-picture questions | Louvain communities over the work and people edges, one report per large community by a small model, and a `global` mode that answers from the closest reports (`graph/communities.py`) | Applied (G8, **fixed**) |
| Local search: start nodes, then their neighbours, then their chunks | Start nodes by aliases and name vectors; walk 1–3 hops (2 by default); the facts' chunks added | Applied, deeper than one hop |
| Run vector search and graph lookup together; or an LLM router | Graph facts plus hybrid search in one prompt; a router model chooses the mode (report section 8) | Applied |
| Show which graph data was used | The answer's walk, its facts and each edge's evidence in the UI | Applied |

### LLM Engineering and LLM Fundamentals

| Lesson | In this project | |
| --- | --- | --- |
| Structured output: a schema, validated, invalid output handled | `ModelClient.complete_json`: JSON mode, the Pydantic schema in the prompt, validation, `InvalidModelOutput` with the raw text | Applied |
| Set an output limit | `max_tokens` on every call (answer, extract 3,000, route 600) | Applied |
| Low temperature for extraction, classification and factual answers | A temperature per role (`MODEL_TEMPERATURE`): 0 for answers, extraction, routing and judging, 0.2 for community reports | Applied (G5, **fixed**) |
| Estimate tokens; send only relevant context | `count_tokens`; graph prompts capped at 3,000 tokens of facts, 4,500 of sources; TOON saves 26% on facts | Applied |
| Output tokens cost more; check current prices | Ledger of every call (`model_calls`); paid-tier price checked and dated (report section 4) | Applied |
| Embeddings: meaning as vectors, close = related | The base of the vector search and of entity finding | Applied |
| Streaming makes waiting feel shorter | No token streaming (answers are validated JSON); the steps are streamed instead (`/ask/progress`) | Partly, deliberately |
| Function calling and its loop guards | No tool calling; model calls have bounded retries with backoff and a rate limiter | Not used |
| Prepare to explain: crawler, workers, queues, failures, chunking, models, retrieval, UI | The video script follows this list (`docs/phase2/VIDEO.md`) | Applied |

### Quality Engineering (session 17)

| Lesson | In this project | |
| --- | --- | --- |
| Static checks, unit, integration and E2E tests, each where it is cheapest | ruff and strict mypy; 915 unit tests; 182 integration tests on real PostgreSQL and Redis; 9 browser tests; 73 UI tests | Applied |
| Integration tests with a real database for queries, constraints and migrations | Throwaway PostgreSQL (with pgvector) and Redis; migrations checked against the models, down and up again | Applied |
| Wait for the condition, never a fixed sleep | Playwright web-first waits; integration tests poll until the condition holds (the test server's health, the harness's queue drained) | Applied |
| Smoke-test every deployment | CI builds the whole compose stack with 2 workers and checks they consume the queue | Applied |
| Resilience tests: break it on purpose | `scripts/demo/`: kill a worker mid-page, time-outs, 429s, a failing URL to the dead-letter queue | Applied |
| Security tests: can a user do what they should not? | A role matrix of every route (`test_api_roles.py`) fails when a route is added without a role | Applied |
| Prove a test can fail | Done for the new connection test (G1): with the fix removed it fails | Applied |
| Watch AI-written tests for over-mocking | Fakes only at the model boundary (`ai/fake.py`); queries always run on a real database | Applied |

## The engineering sessions

| Handbook | Lessons applied (where) | Not applied, and why |
| --- | --- | --- |
| **Introduction and ways of working** (session 1) | Review AI output, above all database and infrastructure changes; comments that explain why; API documentation in Swagger (`/docs`) | — |
| **Node.js, REST and Agile** (session 2) | Nouns in URLs, GET for reads (`GET /search/hybrid`), correct status codes (401, 403, 409, 422, 503), auth on every route but login and health; a backlog of tasks with "done when" checks (the trackers) | Node.js: the project is Python, chosen in `docs/DECISIONS.md` |
| **Auth and queuing** | 401 vs 403; verified JWT with pinned algorithm, role re-read from the database; Argon2id with a dummy hash; secrets only in `.env`; retries with backoff and jitter (`worker/retry.py`), dead-letter table, idempotent writes; separate `crawl`, `index` and `query` queues | Refresh tokens and token revocation (60-minute tokens instead); rate limits on login and `/ask` (G4); multi-tenancy (no tenants) |
| **Backend engineering** | CI on every push (lint, types, tests with real services, compose build); reversible migrations, tested down and up; request validation at the boundary; a distributed token bucket (GCRA in Lua, `crawler/ratelimit.py`) | URL versioning (no outside consumers); Conventional Commits and release automation (tracker IDs instead) |
| **Backend reliability** | Cache headers (hashed assets a year, HTML `no-cache`, `ui/nginx.conf`); a Redis lock so one worker fetches robots.txt (`crawler/robots.py`); no model or HTTP call inside a database transaction in the workers; duplicate delivery returns the first result; a reconciliation command (`rag.cli index`) | Timeouts had the outer layer shorter than the inner one, and the API held a connection while waiting (G1, G2: **fixed**) |
| **Data and databases** | Indexes for filter and sort columns, composite where it helps; unique constraints as integrity; deliberate denormalisation (`chunks` copies URL and site); no N+1 (`storage/crawls.py`); deterministic pagination | Two foreign keys without an index (G7) |
| **Database performance** | EXPLAIN checked by tests (GIN, HNSW); every schema change a migration, drift tested; `FOR UPDATE` and advisory locks against races | `lock_timeout` on migrations (they run before anything else starts) |
| **Databases and data architecture** | PostgreSQL first and every extra store earns its place: Redis for counters and TTL state, full text, pgvector and the graph all in PostgreSQL; Qdrant and Neo4j rejected with reasons, Neo4j measured | `pg_stat_statements` (not needed at this size) |
| **Docker** | Built in stages (static site, queue, many workers); dependency files copied before the source; `.dockerignore`; locked installs; slim multi-stage images; non-root Python images; named volumes; `--scale worker=N` | Base images pinned by tag, not digest; the UI's nginx runs as root (G9) |
| **Engineering workflow** | CI; feature flags (`GRAPH_ENABLED`, the reranker); secrets in settings | Conventional Commits, small pull requests, a CHANGELOG (a solo project with one commit per milestone) |
| **React** | Strict Mode kept and every effect cleaned up; updater functions; `useRef` for values that must not re-render; context with a hook for auth and toasts; no raw HTML rendering (`Snippet.tsx` keeps only text and `<mark>`) | TanStack Query (one polling hook instead); the token in `sessionStorage` (G4) |

## Gaps, ranked

| | Gap | Lesson | Status |
| --- | --- | --- | --- |
| G1 | The API kept a database connection, idle in a transaction, while `/ask` waited up to 180 s for a worker; about 15 waiting questions would empty the pool and stall the dashboard | Reliability: no network wait inside a transaction | **Fixed**: `api/deps.py: current_user` gives the connection back; a test proves it (and fails without the fix) |
| G2 | nginx gave up after its default 60 s while the API waits up to 180 s: a slow first answer through the UI on :9070 was a 504 | Reliability: outer timeouts longer than inner ones | **Fixed**: `proxy_read_timeout 200s` in `ui/nginx.conf` |
| G3 | Follow-up questions ("and who directed it?") are not rewritten with the conversation | RAG: question rewriting | **Fixed**: the route call returns a standalone question too, at no extra call; checked on 8 follow-ups (`scripts/eval/rewrite_eval.py`) |
| G4 | The login token is kept in `sessionStorage`, and login and `/ask` have no rate limit | React and Auth: HttpOnly cookies; rate-limit sensitive endpoints | To decide: medium effort; mitigated by no raw-HTML rendering |
| G5 | No temperature set for extraction, routing and judging | LLM Fundamentals: low temperature for extraction and factual answers | **Fixed**: a temperature per role, sent with every request (`ai/factory.py: role_options`) |
| G6 | No vector distance threshold | RAG: distance threshold | **Fixed**: 0.60, between the lowest answerable question (0.611) and the highest off-topic one (0.596); Recall@5 unchanged |
| G7 | `kg_evidence.version_id` and `kg_evidence.chunk_id` have no index | Data: index foreign keys yourself | To decide: small migration, to confirm with EXPLAIN |
| G8 | No communities or global search | GraphRAG: big-picture questions | **Fixed**: `graph/communities.py`, `/ask` mode `global` |
| G9 | Base images not pinned by digest; the UI's nginx master runs as root | Docker: pin digests, non-root | To decide: small |
