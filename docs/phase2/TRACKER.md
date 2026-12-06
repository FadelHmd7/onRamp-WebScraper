# Phase 2 tracker

Rules (same as Phase 1):

- One task = one commit on branch `phase-2`, after lint, types and tests pass. Tick the box in the same commit.
- A task is finished only when its "done when" check passes. Work one task at a time; the next starts after you confirm.
- Each feature task brings its own tests. Unit tests never call a real model: model calls go through one interface with a fake for tests.
- Never push; the user pushes. `main` gets only the final merge.

Spec: `docs/phase2/SPEC.md`. Track: **1 — GraphRAG**.

**Now:** M1 — R7 (multi-source answers).

---

## M0 — Foundation and decisions

- [x] **Q1 — Planning docs.** `docs/phase2/SPEC.md`, this tracker, branch `phase-2`, the track declared in the README (the PDF asks for it by the end of week 1).
  *Done when:* approved and committed.
- [x] **Q2 — Models and the model interface.** Free only (see SPEC, "How this maps"). Measure the corpus first (chunks and tokens per site) to size the free quotas. Local embeddings with fastembed in the worker image; LLM through one OpenAI-compatible client (Gemini free tier first, Groq / OpenRouter / Ollama by configuration), each with one rejected alternative in `docs/DECISIONS.md`. One `ModelClient` interface (`embed`, `complete_json`, `complete`) with a fake for tests; model calls go through the shared Redis rate limiter and turn 429 / spent quota into retryable errors; keys in `.env.example` (never in git); a `model_calls` ledger table (provider, model, purpose, tokens in/out, cost) so the total cost is a query.
  *Done when:* a smoke script embeds a sentence locally and gets validated JSON from the free LLM through the interface; unit tests use the fake; the ledger records both calls; switching to a second provider is only an `.env` change.
  *Result:* `python -m onramp_scraper.ai.smoke` in the worker: local `bge-small-en-v1.5` (384 dimensions, built into the image), valid JSON from `gemini-3.5-flash` (answer), `gemini-3.5-flash-lite` (extract) and Groq `gpt-oss-120b` (judge); 4 rows in `model_calls`, $0. `EXTRACT_MODEL=groq:qwen/qwen3.8-27b` switched provider with no code change. Corpus: 9.3 M characters (≈2.3 M tokens), AniChart 4.7 M, aniSearch 4.1 M, ANN 0.55 M. Found on the way: Lite wrapped its object in a list until the schema went into the prompt; Gemini answers 503 "high demand" now and then (retryable); Gemini 2.5 models are closed to new keys.
- [x] **Q3 — Phase 1 gap audit and fixes.** **First: the database holds only 4 of aniSearch's ~697 show pages** (537 index pages + the four franchises); re-crawl them politely. Then check the stored blocks of each site for what chunking and extraction need: AniChart season pages (is each show card its own block?), ANN's long "Related anime" paragraph (should be a list), aniSearch show pages. Fix the cleaner where needed and re-process saved HTML (no re-crawl if the raw HTML is enough). Check that franchise chains close (sequels and adaptations reachable as pages); plan a small polite re-crawl only if they do not.
  *Done when:* findings and fixes written down for the report; re-processed documents are new versions; `test_site_selectors.py` still passes.
  *Result:* Findings, each with its fix:
  - **aniSearch show pages missing (4 stored).** The Nov 30 rebuild followed the index-only scope. New config rules: `follow` (crawl only links inside the show's `#relations` box and the index's `rel=next`; other links are stored with `links.followable = false`, migration 0007) and `depth_limits` (show pages at most 2 links from a seed). Re-crawl on 4 workers: 783 URLs in 43 min, 0 failed: all 537 index pages and 246 show pages. 532 of the 872 followed relation links land on stored pages; the rest are deeper than 2 by design.
  - **AniChart cards flattened into loose paragraphs.** New `headings` rule: each card's title becomes a level-3 heading, so its facts sit under the show's name.
  - **ANN "Related anime" was one paragraph; the vote breakdown was noise.** New `line_lists` rule (one item per `<br>` line); `#ratingbox` removed.
  - **aniSearch noise.** List-item words ran together (a space now separates block-level children). Non-English synopses, the site-wide boxes and the search-filter panel (about 300 genre names, most of each index page's text) removed: index page 1 went from about 7,700 to 3,057 characters.
  - **Re-processing.** `python -m onramp_scraper.storage.reprocess [--site X]` cleans the saved HTML again with no download: 1,099 new versions (every AniChart, aniSearch and ANN page), 637 test-site pages unchanged, 0 invalid; a second run gives 0 new versions. Text now: AniChart 4.66 M characters, aniSearch 2.16 M (783 pages), ANN 0.42 M.

## M1 — Part A: RAG core (25 pts)

- [x] **R1 — Vector store.** pgvector in the existing PostgreSQL (image `pgvector/pgvector:pg16`, also in CI), justified against Qdrant. Migration: `chunks` (page, version id, version number, source URL, site, heading path, position, text, token count, content hash, chunking setting, `embedding vector(N)`, generated `tsvector` with GIN index) and `embedding_cache` keyed on `(model, content_hash)`. HNSW index on the embeddings.
  *Done when:* migrations apply in compose and CI; `test_migrations.py` passes; a nearest-neighbour query uses the HNSW index (`EXPLAIN`).
  *Result:* migration 0008 (`chunks` with `vector(384)` + HNSW cosine index + generated `tsvector` + GIN index, `embedding_cache` on `(model, content_hash)`), image `pgvector/pgvector:0.8.7-pg16` in compose, CI and the test commands. `test_migrations.py`: 10 passed, including the HNSW plan, keyword search on chunks and chunks deleted with their version; all 129 integration tests pass on the new image. The compose database moved from Alpine to Debian with its data: dumped first (`backups/`, git-ignored), `REINDEX DATABASE` (22 s) because glibc sorts `en_US.utf8` differently from musl, every table's row count unchanged.
- [x] **R2 — Chunker.** Structure-aware: splits on headings and blocks, carries the heading path, merges small blocks up to a token budget, splits long text on sentence boundaries with overlap, and splits tables only between rows with the header repeated. Two settings (for example ~250 and ~600 tokens).
  *Done when:* unit tests on fixtures from every site: no table split mid-row, every chunk has document ID, version, URL and heading path, chunks never cross a top-level heading, both settings produce valid chunks.
  *Result:* `rag/chunker.py`, settings `small` (200 tokens, 30 overlap) and `large` (450, 60). Sections at the shallowest heading below the title; deeper headings stay as text, and the packer breaks before a sub-heading so an AniChart card is never cut and keeps its show's name. Selector fields become a "Facts" section (ANN's staff and rating, aniSearch's genres and rating); a site's `index_fields` leaves out fields that repeat the text (AniChart's show lists). Token estimate checked against bge's tokenizer (1.0–1.22 real per estimated, factor 1.3). On the fixtures, ANN One Piece is 75 small / 32 large chunks, AniChart Fall 1999 49 / 16; none over budget. `tests/unit/test_chunker.py`: 47 tests (rules on built documents, then every fixture in both settings: valid chunks, rows whole, no text lost).
- [x] **R3 — Indexing jobs.** A Celery `index` queue (separate from crawling): `index_version(version_id)` chunks, embeds and stores. Sent automatically when a worker stores a new version, plus a CLI backfill for existing data. Embeddings come from `embedding_cache` when the chunk text was seen before. Model errors retry with the Phase 1 backoff and land in the dead-letter queue after the last attempt.
  *Done when:* backfill indexes the test site on 4 workers; running it twice makes no model calls the second time (ledger shows 0); a forced model failure ends in the dead-letter queue and retries from it.
  *Result:* `index.version` jobs on a new `index` queue (workers take `crawl,index`), sent by the pipeline after each new version and by `python -m onramp_scraper.rag.cli index [--site X] [--wait]`. In compose on 4 workers: all 637 test-site pages indexed in 4 min (3,653 small + 3,652 large chunks, 634 embedding calls; jobs split 314/314/336/310 across the workers). Run again: 0 jobs sent. All chunks deleted and re-indexed: 30 s and 0 new embedding calls, every text came from `embedding_cache`. A failing embedder: retry with backoff, then a dead letter with `kind = 'index'` (migration 0009), listed by `GET /dlq` and the dashboard ("indexing" badge); the admin retry sends the job again and the row becomes resolved (`tests/integration/test_indexing.py`).
  *Fix after the commit:* indexing the full corpus showed two problems. Each worker's ONNX model started a thread per core (16 spinning threads on 4 cores) and big AniChart pages hit the 120 s crawl time limit. Now `EMBEDDING_THREADS=1` per worker, `INDEX_TIME_LIMIT=900` for index jobs, texts are batched shortest first (less padding), and a dead index letter is resolved when any later job indexes its version. Measured on this 4-core laptop under load: about 0.85 small and 0.26 large chunks per second per worker, so the corpus (≈10,000 small chunks, half of them AniChart) takes over an hour; `small` (the retrieval setting) is indexed first and `large` later for the Part B comparison.
- [x] **R4 — Re-indexing.** A new version re-chunks only that page; its old chunks are no longer retrieved (removed or marked not current, in the same transaction as the new ones).
  *Done when:* integration test: edit a test-site page, re-crawl, only that page's chunks change and a search returns only the new text; other pages' chunks are untouched (same ids).
  *Result:* built into R3's write (`storage/chunks.py: replace_chunks`): the page row is locked, the version is checked to still be current, the page's older chunks are deleted and the new ones inserted, all in one transaction. `tests/integration/test_indexing.py`: after editing the pricing page and an incremental re-crawl, only that page has a new version and new chunks (version 2), the other pages' chunk rows are identical (same ids and text), the new text is found and the old price no longer is; an indexing job for the old version that arrives late is skipped as stale and changes nothing.
- [x] **R5 — Hybrid retrieval and `GET /search/hybrid`.** Keyword search on chunks (Phase 1 style `tsvector` and `websearch_to_tsquery`) plus vector search, combined with reciprocal rank fusion; `site` filter; returns each result's keyword, vector and fused scores. The query embedding is computed by a worker job the API waits for.
  *Done when:* integration tests for fusion order and the site filter; route added to the role matrix; a keyword-only miss (synonym) is found by the vector side and an exact name by the keyword side.
  *Result:* `rag/retrieval.py: hybrid_search`. The keyword side is an OR of the query's stemmed words, ranked by `ts_rank_cd`; with AND, a question like "Who directed One Piece?" matched almost nothing. The vector side is an HNSW cosine search, run in a materialised CTE on `chunks` alone so the planner keeps the index; it is checked on the compose database at about 30 ms over 10,500 chunks, 4 ms filtered to one site. The two lists, of 50 each, are fused by RRF (k = 60). Removed pages and old versions are never returned. The query is embedded by a new `query-worker` service (queue `query`, Redis result backend) that the API waits for, with a 503 when no worker answers. `tests/integration/test_retrieval.py`: a chunk found by both sides ranks first, a synonym ("buccaneers") is found only by the vector side, an exact name ("Roronoa") by the keyword side, the site filter, removed pages, the HNSW plan, and the route with every score; a blank `site=` means every site (found on the real API). Real queries return ANN, AniChart and aniSearch chunks in under 1 s once the model is loaded.
- [x] **R6 — Cited answers and `POST /ask` (mode `rag`).** Runs as a worker job. Prompt templates in `prompts/`. The LLM answers only from numbered chunks and cites `[n]`; the server maps each `[n]` to its URL and a short snippet and removes citations to chunks that were not retrieved; when the chunks do not contain the answer the response says so (`refused: true`).
  *Done when:* unit tests with the fake model: invented citation numbers dropped, a refusal returned as a refusal, every citation has URL and snippet; role matrix updated; a real question about One Piece answers with ANN and aniSearch URLs.
  *Result:* `rag/answer.py` and `POST /ask` (mode `rag`), run by the `query-worker` (task `rag.ask`). The prompt is `prompts/answer_rag.md`. The model returns JSON (`answer`, `refused`). The server keeps only citations of chunks it retrieved, renumbers them by first use and attaches each one's URL and a 300-character snippet. It answers with a refusal when nothing was retrieved (`no_sources`), when the model refuses (`not_in_sources`), or when no valid citation is left (`uncited`). A model failure or timeout returns 503. Tests: `tests/unit/test_answer.py` covers renumbering, invented numbers dropped, refusals and every citation having a URL and snippet; `tests/integration/test_retrieval.py` covers the route with a fake model: a cited answer, a dropped `[42]`, a refusal, and 503 when the model is down. The route is in the role matrix (viewer). The real check found two problems, both fixed: keyword ranking put pages repeating "One Piece" above the facts chunk, so chunks are now ranked by the number of different question words matched first (with a test that fails on the old ranking), and the model flagged partial answers as refusals (prompt rule 4). "Who is the director of the One Piece TV series, and which studio animated it?" answers with ANN (`anime.php?id=836`, Aya Komaki, one of the credited directors) and aniSearch (`anime/2227`, Toei Animation) citations in 18 s with Gemini.
- [ ] **R7 — Multi-source answers.** Retrieval keeps results from more than one site when several match (per-site quota inside the fused list), and the prompt asks to compare sources.
  *Done when:* "Compare One Piece's rating on ANN and aniSearch" cites both sites; test for the per-site quota.
- [ ] **R8 — Bonus: re-ranking.** A re-ranking step on the fused top-N (cross-encoder or LLM scoring) behind the model interface, switchable per request.
  *Done when:* Part B run with and without it; Recall@5 and correctness compared in the report.

## M2 — Part B: Evaluation (15 pts)

- [ ] **B1 — Question set.** `eval/questions.json`: 30 questions (10 single fact, 6 multi-source, 8 multi-hop, 2 listing, 4 unanswerable), each with the expected answer and the source URL(s), all about our crawled pages.
  *Done when:* every question checked by hand against the stored page (a `checked` note per question); a test validates the file (counts per category, URLs exist in `pages`).
- [ ] **B2 — Evaluation runner.** `scripts/eval/run.py` calls the API for every question in a given mode and settings, and reports per category: Recall@5, answer correctness (LLM judge, prompt in `prompts/`), refusal rate. Results saved under `eval/results/` as JSON and a Markdown table.
  *Done when:* one full run on the real data produces the table; re-running uses cached answers unless asked not to.
- [ ] **B3 — Judge check.** Hand-grade 10 answers and compare with the judge.
  *Done when:* agreement rate and the disagreements recorded in `eval/results/`.
- [ ] **B4 — Chunking comparison.** Index with both R2 settings and run Part B on each.
  *Done when:* per-category comparison table and the chosen setting, with the reason, ready for the report.

## M3 — Part C, Track 1: GraphRAG (30 pts)

- [ ] **G1 — Ontology (before any graph code).** `graph/ontology.md`: 4–8 node types with properties (likely Anime, Franchise, Studio, Person, Genre, Season), 5–10 edge types with allowed source and target (likely `PART_OF`, `RELATED_TO` with kind sequel/prequel/adaptation/spin-off, `PRODUCED_BY`, `WORKED_ON` with role, `HAS_GENRE`, `AIRED_IN`), and the identity rule for each node type.
  *Done when:* approved, with three example multi-hop questions the graph can answer and one worked chunk.
- [ ] **G2 — Graph tables.** Migration: `kg_node`, `kg_alias`, `kg_edge`, `kg_evidence` as in the PDF (unique `(type, key)`, unique edges, evidence pointing to chunk, version, URL and span; exactly one of node or edge), plus `kg_rejections` for invalid LLM output.
  *Done when:* migration and model test pass; constraint tests (an evidence row with both or neither target is refused).
- [ ] **G3 — Facts from Phase 1 selectors.** Nodes and edges straight from `fields` with no LLM: ANN staff (person, role), aniSearch type, studio, season, genres, AniChart shows and studios per season. Provenance points at the version and the field.
  *Done when:* building it twice gives the same rows; One Piece has its studio, season and director edges with evidence.
- [ ] **G4 — LLM extraction jobs.** Per chunk, on the `index` queue: the prompt (in `prompts/`) lists only the ontology types; the response is validated with Pydantic (types, allowed source/target, span present in the chunk text); invalid output is rejected and logged in `kg_rejections`; results cached by `(model, prompt version, chunk hash)`.
  *Done when:* unit tests with the fake model for each rejection reason (unknown type, wrong direction, span not in text, bad JSON); a real run on the four franchises' pages; second run makes no model calls.
- [ ] **G5 — Entity resolution.** Normalization (case, accents, punctuation, "(TV)"/"(movie)" suffixes, romanization like ō/ou) and the identity rules from G1, plus one looser rule (for example same title core and same year, or same surname and compatible initial on the same work); original names kept in `kg_alias`.
  *Done when:* unit tests per rule; 20 merges hand-checked (looser-rule merges included) and the correct count recorded for the report.
- [ ] **G6 — Graph updates.** A new version deletes the evidence of its old versions, re-extracts, then deletes edges (and nodes) no evidence supports.
  *Done when:* integration test: a page edited to drop a relation loses that edge; an edge also supported by another page stays.
- [ ] **G7 — Graph retrieval, `POST /ask` mode `graph`, `GET /graph/nodes/{id}/neighbors?depth=`.** Find the question's entities (alias match plus node-name embeddings), traverse at least 2 hops with `WITH RECURSIVE` along edges relevant to the question, give the LLM the facts plus their evidence chunks, answer with cited URLs, and return the subgraph used. A node search route for the UI.
  *Done when:* integration tests for the recursive query (depth limit, no cycles); a real multi-hop question answered with the subgraph in the response; routes in the role matrix.
- [ ] **G8 — RAG vs GraphRAG comparison.** Part B in both modes, per category; if GraphRAG does not win on multi-hop, explain why; three failures examined.
  *Done when:* comparison table and the three failure write-ups ready for the report.
- [ ] **G9 — Bonus: link-table edges.** Phase 1 `links` between stored pages become extra edges between the nodes of those pages, usable in traversal.
  *Done when:* Part B multi-hop run with and without them, result in the report.

## M4 — API and UI (10 pts)

- [ ] **U1 — Ask page.** Question box, RAG / GraphRAG toggle, site filter, answer with numbered citations that open the source page (and our document page), a clear "not in the sources" state, waiting state while the worker answers.
  *Done when:* Vitest tests with `fakeApi` (citations, refusal, toggle); checked in Chromium on desktop and phone width, light and dark.
- [ ] **U2 — Graph view.** Search a node, draw its neighbourhood (Cytoscape.js), depth control, click a node to re-centre, click an edge to see its source URLs and supporting text.
  *Done when:* Vitest tests for search and the edge panel; checked in Chromium.
- [ ] **U3 — Indexing on the dashboard.** Index-queue length, chunks and graph size, and the running model cost.
  *Done when:* numbers move during a backfill.

## M5 — Real indexing and deliverables (15 pts + engineering 5)

- [ ] **H1 — Index all data.** Backfill chunks, embeddings and graph for the three sites on 4 workers.
  *Done when:* every current version indexed; total cost and time from the ledger recorded.
- [ ] **H2 — Changed page updates the answer.** A script edits a test-site page, re-crawls it and asks the same question before and after (also a video scene).
  *Done when:* the answer and its citation change, and the old chunks and edges are gone.
- [ ] **H3 — Database dump.** `scripts/dump_db.py` (pg_dump of the compose database) and instructions to restore it.
  *Done when:* the dump restores into an empty container and the API answers from it.
- [ ] **H4 — Report.** Phase 2 sections in `docs/phase1/REPORT.md` (or a Phase 2 report built the same way): updated architecture diagram, sequence diagram URL → cited answer, chunking comparison, models with alternatives and cost, ontology and merge check, evaluation per category, RAG vs GraphRAG, three failures, the Phase 1 fixes from Q3.
  *Done when:* every section present and the PDF rebuilt by `scripts/build_report.py`.
- [ ] **H5 — README and video script.** README: Phase 2 setup (model keys), indexing, Ask and graph pages. A shot list for the video (at most 10 minutes) covering every required scene.
  *Done when:* a clean clone follows the README; the shot list covers every scene in the spec.
- [ ] **H6 — Final check and merge.** Rubric checked against `SPEC.md`, pull request `phase-2` → `main`, tag `v2.0-phase2`.
  *Done when:* merged with green CI.
