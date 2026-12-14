# Phase 2 — RAG and GraphRAG

Source: *Distributed Web Scraper — Phase 2: RAG and GraphRAG* (Nov 22, 2026, @Most). This file restates the PDF; nothing here is added except the last section, "How this maps to our project".

Phase 2 turns the Phase 1 data into a system that answers natural-language questions **with citations to the exact source URLs**. It extends the existing codebase.

| Part | What you build |
| --- | --- |
| A. RAG core (everyone) | Chunking, embeddings, hybrid retrieval, cited answers |
| B. Evaluation (everyone) | A question set and metrics |
| C. Knowledge extraction (one track) | Track 1 — GraphRAG, or Track 2 — Structured extraction |

- **Track 1 — GraphRAG (up to 100).** Extract entities and relationships with an LLM, store them as a graph in PostgreSQL, and use graph traversal plus vector search to answer multi-hop questions.
- **Track 2 — Structured extraction (up to 85).** Extract the same kind of information into ordinary tables and let users filter and search it in the UI. No graph.

Declare the track in the README by the end of week 1. Switching from Track 1 to Track 2 is allowed at any time.

## Starting point and models

- Fix any Phase 1 gaps that block Phase 2 (for example text stored as one flat string) and note the fix in the report.
- **All embedding and LLM work runs as queued jobs on the workers, never inside an API request**, reusing the Phase 1 retries, backoff and dead-letter queue.
- Any LLM and embedding model, hosted or local (for example through Ollama). Justify the choice, keep model calls **behind one interface** so the model can be swapped, and **report the total cost** of indexing the data.
- **Cache by content hash** so unchanged content is never embedded or extracted twice.

## Part A — RAG core

1. **Chunking.** Structure-aware (split on the Phase 1 headings and blocks) or sentence-aware overlapping windows, not fixed-length character splits. Never split a table mid-row. Each chunk stores its document ID, version, source URL and heading path. Compare two chunking settings using the Part B questions.
2. **Vector store.** Any vector database (pgvector, Qdrant, Chroma, ...), justified against one alternative.
3. **Re-indexing.** When a page gets a new version, only that page is re-chunked and re-embedded, and its old chunks stop being retrieved.
4. **Hybrid retrieval.** Combine the Phase 1 keyword search with vector search (for example reciprocal rank fusion), with a filter by site.
5. **Cited answers.** The LLM answers only from the retrieved chunks. Each claim cites a source URL with a short snippet. Citations to chunks that were not retrieved are removed. If the sources do not contain the answer, the system says so.
6. **Multi-source answers.** Answer questions that need information from two different sites, citing both.

Bonus (4 points): a re-ranking step, with its effect on the metrics.

## Part B — Evaluation

30 questions in `eval/questions.json`, each with the expected answer and the source URL(s) that contain it. They may be drafted with an LLM, but every one is checked against the pages.

| Category | Count | Example (course catalog theme) |
| --- | --- | --- |
| Single fact | 10 | How many credits is CS 450? |
| Multi-source | 6 | How do the machine learning courses at two universities differ? |
| Multi-hop | 8 | What must I complete before CS 450, and who teaches those courses? |
| Listing | 2 | List all courses taught by Dr. Rivera. |
| Unanswerable | 4 | What is the tuition for CS 450? (when no site lists it) |

A script runs all questions against the API and reports, **per category**:

- **Recall@5:** did an expected source URL appear in the top 5 results?
- **Answer correctness**, graded by hand or by an LLM judge (with a judge, hand-check 10 answers and report how often you agreed).
- **Refusals:** share of unanswerable questions correctly refused.

## Part C, Track 1 — GraphRAG

Vector search finds passages that look like the question; it struggles when the answer is a chain of facts spread across pages. A knowledge graph stores those facts as nodes and edges so a query can follow the chain.

1. **Ontology.** Before coding, define in `graph/ontology.md` **4 to 8 node types** with their properties, **5 to 10 edge types** with allowed source and target types, and what makes two mentions the same entity. The LLM may only use these types; free-form relation names are not allowed.
2. **Extraction.** Per chunk, as queued jobs. Ask the LLM for JSON matching the ontology and validate every response; invalid output is rejected and logged. Reuse fields Phase 1 already extracted with selectors instead of asking the LLM. Every node and edge records its **provenance**: chunk, document version, source URL and the supporting text.
3. **Entity resolution.** Merge different names for the same entity by normalizing names and applying the identity rules, keeping the original names as aliases. Hand-check 20 merges and report how many were correct.
4. **Storage.** Plain PostgreSQL tables for nodes, edges, aliases and evidence; traverse with `WITH RECURSIVE` queries (layout: `kg_node`, `kg_alias`, `kg_edge`, `kg_evidence`, as in the PDF's worked example).
5. **Updates.** When a page gets a new version, remove the evidence from its old version, re-extract, and delete edges no page supports any more.
6. **Graph retrieval.** Find the entities the question mentions, traverse **at least 2 hops** along relevant edges, give the LLM the resulting facts plus the chunks behind them, and answer with cited source URLs. The API also returns the subgraph it used.
7. **Comparison.** Run Part B in two modes, hybrid RAG and GraphRAG, and compare per category. If GraphRAG does not win on multi-hop questions, explain why.

Bonus (up to 4 points): add the Phase 1 link table as extra edges and show whether it helps retrieval.

## Part C, Track 2 — Structured extraction (up to 85)

Not our track; listed for completeness. 3 to 5 typed tables with foreign keys in a migration; the same extraction rules as Track 1 (queued, validated, selector fields reused, provenance per record); deduplication with 20 hand-checked merges; records supported only by an old version removed; a UI list per entity type (filters, sorting, pagination) and a detail page with related records and source links.

## API and UI additions

Phase 1 endpoints and views stay, with the same authentication.

| Endpoint | Track | Purpose |
| --- | --- | --- |
| `GET /search/hybrid?q=` | both | Keyword plus vector results, with scores |
| `POST /ask` | both | Question in; answer with citations (URL and snippet) out. Track 1 adds `mode`: `rag` or `graph` |
| `GET /graph/nodes/:id/neighbors?depth=` | Track 1 | The subgraph around a node |
| `GET /entities/:type`, `GET /entities/:type/:id` | Track 2 | Filtered lists and single records with sources |

UI:

1. **Ask page:** question box, answer with numbered citations that open the source page. Track 1 adds a RAG / GraphRAG toggle.
2. **Track 1 — graph view:** search a node and see its neighbourhood drawn as a graph (for example Cytoscape.js); clicking an edge shows its source URLs.
3. Track 2 — entity browser.

## Report, video and deliverables

Add to the Phase 1 report:

1. The updated architecture diagram and one sequence diagram from URL to cited answer.
2. The chunking choice and the comparison of two settings.
3. The models, one alternative each, and the total cost.
4. The ontology and the merge-check results.
5. Evaluation results per category; Track 1 compares RAG and GraphRAG and examines **three failures**.

**Video** (at most 10 minutes): a single-fact, a multi-source and a multi-hop question with working citations, an unanswerable question refused, a changed page updating the answer, the graph view, and the evaluation results.

**Deliverables:** updated repository, `eval/questions.json` with results, ontology document, prompt templates in the repository, a database dump, the report and the video link.

## Grading

| Area | Points | Full marks |
| --- | --- | --- |
| Part A — RAG core | 25 | Chunking with comparison, hybrid retrieval, cited answers, refusals, multi-source answers, re-indexing |
| Part B — Evaluation | 15 | 30 checked questions, metrics per category |
| Part C — Track 1 | 30 | Fixed ontology, validated extraction with provenance, entity resolution, recursive traversal, updates, graph retrieval, comparison |
| API and UI | 10 | Endpoints and views for the track |
| Report and video | 15 | All sections, failure analysis, clear demo |
| Engineering | 5 | Model work runs as queued jobs with retries, caching, cost reported |
| Bonus | up to 8 | Re-ranking (4); Track 1 only: link-table edges (4) |

## How this maps to our project

- **Track: 1 — GraphRAG.** It is worth 15 more points, and the data fits it: ANN's related-anime lists and staff credits, and aniSearch's studios, seasons and genres, form chains across pages (a sequel's studio, a director's other works).
- **Data:** the Phase 1 crawl of Anime News Network (150 pages), AniChart (164 seasons) and aniSearch (1,234 pages), plus the local test site for the "changed page updates the answer" demo. Documents are already stored as ordered typed blocks (`document_versions.blocks`), not one flat string.
- **Models, at no cost (no paid API key available):**
  - *Embeddings run locally* in the worker on CPU (a small open model through fastembed/ONNX, for example `bge-small-en-v1.5`): free, no quota, and cached by content hash.
  - *The LLM is a free hosted tier* reached through one OpenAI-compatible client, so switching provider is a change of base URL, key and model name in `.env`. First choice Google Gemini (AI Studio key, no card); alternatives Groq and OpenRouter (`:free` models, only 50 requests a day without a purchase, so a fallback only). A local Ollama model is the offline fallback.
  - *Free tiers have request quotas*, so model calls pass through the Phase 1 shared Redis rate limiter, a 429 retries after its `Retry-After`, and a spent daily quota parks jobs in the dead-letter queue to retry the next day. LLM extraction batches several chunks per request and covers the pages that carry relations in free text (the franchises' ANN and aniSearch pages first); selector fields fill the rest of the graph without any LLM.
  - *Cost reported:* $0 spent, with tokens counted per call and what the same run would cost on a paid model.
- **Video:** a mix of both phases, skipping the basics and showing only the interesting parts (the instructor's answer, 2026-12-08); the shot list is `docs/phase2/VIDEO.md`.
- **Queued model work:** a separate Celery queue for indexing (chunk, embed, extract) so it never waits behind a crawl, and the answer path (`/ask`, the query embedding of `/search/hybrid`) also runs on a worker, with the API waiting for the result. Details in `docs/DECISIONS.md`.
- Tasks, order and "done when" checks: `trackers/phase2-TRACKER.md` (kept locally, not in the repository).
