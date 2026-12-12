# onRamp Web Scraper — Phase 2 report: RAG and GraphRAG

Phase 2 answers questions about the pages the Phase 1 crawler collected from three anime sites (Anime News Network, AniChart and aniSearch, every crawl starting from Dragon Ball, One Piece, Naruto and Detective Conan). It answers with citations in two ways: plain retrieval-augmented generation over chunks (RAG), and Track 1, a knowledge graph built from the same pages and walked to answer questions that need two hops (GraphRAG). Every model is free: embeddings run locally, and answers come from free hosted tiers. Code: https://github.com/FadelHmd7/onRamp-WebScraper (branch `phase-2`). The crawler itself (sites, fault tolerance, scaling, compliance) is described in the Phase 1 report, [docs/phase1/REPORT.pdf](../phase1/REPORT.pdf).


**Results in one table**

| | |
| --- | --- |
| Indexed | every current version (1,729 pages): 22,431 small and 12,076 large chunks, 384-dimension embeddings in pgvector |
| Knowledge graph | 17,982 nodes, 72,236 edges (1,572 of them optional link edges), 199,354 evidence rows: 197,856 from selector fields, 1,498 from the LLM |
| Evaluation (30 questions) | answerable score 62% with RAG, 69% with GraphRAG; multi-hop 38% → 62%; all 4 unanswerable questions refused in both modes |
| Cost | $0: about 4.2 hours of local embedding on 4 workers, 0.6 M Groq tokens for answers and graph extraction |
| Routing | the backend chooses RAG or GraphRAG per question (a small model, `gpt-oss-20b`): its choice was as good as the better mode on 93% of the 30 questions; answerable score 69% with 73% of questions on the faster RAG path |
| TOON | GraphRAG's facts written as TOON tables: 26% fewer tokens over the 30 questions, 19% more facts within the same prompt budget |
| Tests | 915 unit, 181 integration (real PostgreSQL with pgvector, and Redis) and 9 browser tests, 73 UI tests, all in CI |

## 1. Architecture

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
- **One model interface** (`ai/client.py`): every call names a role (`answer`, `extract`, `judge`, `route`), goes through the shared rate limiter and is written to the `model_calls` ledger, so the cost is one SQL query.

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
    Q->>L: route: RAG or GraphRAG? (gpt-oss-20b)
    Q->>PG: keyword + vector search, RRF (graph mode: entities, walk, TOON facts)
    Q->>L: numbered sources + question
    L-->>Q: {"answer": "... [1] ... [2]", "refused": false}
    Q->>Q: drop citations of chunks not retrieved, attach URLs
    Q-->>A: answer, citations (URL, our copy, snippet), subgraph, route, steps
```

Each step is also written to Redis as it happens (`GET /ask/progress/{id}`), so the page shows it while the model is still answering (section 8).

### How RAG and GraphRAG are built, step by step

**The idea.** A language model answers from what it learned in training, and it can invent a confident answer when it does not know. Retrieval-augmented generation (RAG) changes the question: before the model answers, the system finds the passages of our own pages that answer it and gives the model only those, numbered, with the rule "use only these, and cite them". The answer then comes from the crawled pages, can be checked against them, and changes when they change (section 9). GraphRAG adds a second index, a graph of the things the pages talk about (shows, people, studios) and how they are related, because some answers are spread over pages that do not look like the question at all (section 7).

**RAG, when a page is indexed** (an `index.version` job, `rag/indexing.py`):

1. **Clean.** Phase 1 already turned the HTML into ordered, typed blocks (headings, paragraphs, lists, tables) without menus and footers (`processing/clean.py`). The site rules removed what is not content, such as aniSearch's 300-genre filter panel (section 2).
2. **Chunk** (`rag/chunker.py`). A page is too long to give the model whole, and one vector for a whole page blurs everything it says. So each page is cut into chunks of about **200 tokens**, with **30 tokens of overlap** between neighbours, so that a sentence cut at a boundary is still whole in one of them. The cut follows the page's structure: a chunk never crosses a section, a table is split only between rows with its header repeated, an AniChart card is never cut, and every chunk starts with its heading path ("Dragon Ball Z (TV) > Staff") so it still says what it is about on its own. The page's selector fields (staff, genres, rating) become a "Facts" section. Why 200: the embedding model reads at most 512 tokens and ignores the rest, and small chunks leave room for more pages in a prompt; a 450-token setting was indexed too and compared (section 3).
3. **Embed.** Each chunk becomes a vector of **384 numbers** that captures its meaning (`BAAI/bge-small-en-v1.5`, run locally on the CPU with fastembed: free, no quota). Chunks that mean similar things get vectors that are close together. A cache keyed by the model and the text's hash means a re-crawl only embeds text that changed.
4. **Store.** The chunks, their vectors and their text go into PostgreSQL in one transaction that replaces the page's old chunks (`storage/chunks.py`). Two indexes serve the two searches: **HNSW** on the vectors (an approximate nearest-neighbour index, so a search does not compare the question with all 22,431 chunks) and **GIN** on a generated full-text column.

**RAG, when a question is asked** (`rag/answer.py: ask`, on the query worker):

5. **Embed the question** with the same model, so the question and the chunks live in the same space.
6. **Search two ways**, 50 candidates each. *Keyword search* (PostgreSQL full text) finds the question's exact words, names and numbers; it ranks a chunk by how many different question words it contains, then by how much of its page title is in the question. *Vector search* finds chunks that mean the same thing in other words. Each catches what the other misses: keywords find "Tatsuya Nagamine" exactly, meaning finds "who made the film" when the page says "Director".
7. **Fuse the two rankings** with Reciprocal Rank Fusion: a chunk scores 1 / (60 + its rank) in each list, so one found by both rises to the top, and the two incompatible scores (text rank and cosine similarity) never need to be compared. At most half the places go to one site, so an answer can compare sites. Optionally, a local cross-encoder re-orders the top 30 (section 3).
8. **Build the prompt.** The fixed rules come first, then the top 8 chunks, numbered [1] to [8], each with its page and section, then the question (`prompts/answer_rag.md`). The rules: use only these sources, cite each fact, give each site's value when sites disagree, and say what is missing instead of guessing.
9. **Answer and check.** The model (Groq `gpt-oss-120b`) answers in JSON. The server removes any citation of a number it did not send, attaches each citation's URL, our stored copy and the quoted passage, and shows an answer with no citation left as "not in the sources".

**GraphRAG, when a page is indexed** (`graph/jobs.py`, after the page's chunks):

1. **An ontology first** (`graph/ontology.md`, section 5): six node types (Anime, Person, Studio, Franchise, Season, Genre) and seven edge types (`RELATED_TO {sequel, side story…}`, `WORKED_ON {role}`, `PRODUCED_BY`, `AIRED_IN`, `HAS_GENRE`, `PART_OF`, `CREATED`), each with its allowed ends. Naming the types is what keeps the extraction consistent.
2. **Facts from the selector fields, with no model**: Phase 1 already extracts ANN's staff and genres, aniSearch's studio and season and AniChart's cards by CSS selector. That gives 197,856 of the 199,354 pieces of evidence, exact and free.
3. **Facts from text, with the model, only where the relations are**: the chunks that list related works (ANN's "Related anime", aniSearch's relations box). The model returns facts as JSON, each with the exact sentence it came from (`prompts/extract_graph.md`). A fact is kept only if it fits the ontology and its quote is really in the chunk; the rest are logged in `kg_rejections`.
4. **Resolve names** (`graph/identity.py`, `graph/resolve.py`): "Dragon Ball Z", "DBZ" and "Bola de Dragón Z" must be one node (it has 8 names in the graph), or the path breaks. Names are normalised (case, accents, punctuation), an Anime's key is its title and first year (`dragon ball z|1989`), so a remake or a film of the same name stays a separate node, and looser merges are tagged with the rule that made them and were checked by hand (section 5).
5. **Store with evidence**: every edge keeps the page, version, chunk or field and the quoted text it came from (`kg_evidence`). A new version replaces its page's evidence, and an edge left with none is deleted, so the graph follows the pages. Node names are embedded too, to find nodes by meaning.

**GraphRAG, when a question is asked** (`graph/retrieval.py: ask_graph`):

6. **Find the question's entities**: its word groups (longest first) against every node name and alias, plus node names whose vector is very close to the question's. "Who was the series director of the series Dragon Ball GT is a sequel to?" finds the node *Dragon Ball GT*.
7. **Choose the edge types** the question points at: "sequel" means `RELATED_TO`, "director" means `WORKED_ON` with a director role. Other edges are not walked.
8. **Walk the graph, hop by hop**, in one recursive SQL query. A **hop** is one step along an edge:
   - *1 hop* from Dragon Ball GT reaches what it is directly related to: Dragon Ball and Dragon Ball Z (it is their sequel) and its own staff.
   - *2 hops* reach their neighbours: the staff of Dragon Ball and Dragon Ball Z, among them **Daisuke Nishio**, their series director. That is the answer, and no page about Dragon Ball GT mentions him.
   - *3 hops* would go on to Daisuke Nishio's other works. Each hop multiplies the facts (here 9, then 59), so the default is 2 and the maximum 3.
   
   The walk never visits a node twice on one path, never walks *through* a hub (a studio, a genre, a season: thousands of shows share "Toei Animation"), expands at most 40 edges per node, the most useful kinds first, and keeps at most 400 edges, nearest first.
9. **Write the facts** for the model as one TOON table per page (subject, relation, object, and the part of the quote the row does not already say), within a token budget, followed by the chunks the facts came from, then hybrid search results to fill the rest (section 8).
10. **Answer and check** exactly as in RAG: numbered sources, the same rules, the same citation check, so every graph fact the answer uses is cited back to the page it was read from.

**Which one answers?** Since section 8, a small fast model (`gpt-oss-20b`) reads each question first and chooses: chains of relations ("the director of the series X is a sequel to") go to GraphRAG, single facts and comparisons between sites to RAG, with a rule on the question's words as a fallback.

## 2. Phase 1 fixes before indexing

Indexing needs clean, complete documents, so Phase 2 began with an audit of what Phase 1 stored (tracker Q3):

- **aniSearch show pages were missing**: the database held 4 of them. New config rules, `follow` (follow only the links inside a show's relations box and the index's next-page link) and `depth_limits`, and a polite re-crawl: 783 URLs in 43 minutes, none failed.
- **AniChart cards were loose paragraphs**: each card's title is now a heading, so a show's facts stay under its name in a chunk.
- **ANN's "Related anime" was one long paragraph**: now a list, one relation per line, which the graph extraction needs.
- **aniSearch noise**: a 300-genre filter panel and site-wide boxes removed (an index page went from 7,700 to 3,057 characters).
- **Re-processing without re-crawling**: `storage/reprocess.py` cleans the saved HTML again: 1,099 new versions, 0 invalid.

Two Phase 1 bugs were also found and fixed while running Phase 2: a retry race in which a URL that went dead on one worker was set back to "queued" by the previous attempt's late write (CI caught it; the retry write now leaves a later attempt's row alone), and an indexing job slower than the crawl time limit (index jobs have their own limit).

## 3. Chunking: two settings compared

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

## 4. Models, alternatives and cost

| Role | Model | Rejected alternative | Why |
| --- | --- | --- | --- |
| Embeddings | `BAAI/bge-small-en-v1.5`, local (fastembed, ONNX on CPU) | Gemini embeddings (free API) | Every chunk and every question is embedded: locally there is no quota, no network and no cost, and vectors never change under us. A cache by text hash means a re-crawl embeds only changed text. |
| Answers | Groq `openai/gpt-oss-120b`, free tier | Gemini 3.5 Flash | Gemini's free tier allowed 20 answer requests a day, less than one evaluation run. |
| Graph extraction | Groq `openai/gpt-oss-120b`, reasoning effort low | gpt-oss-20b, Qwen 3.8, a local model | Measured on the relation lists: gpt-oss-20b broke JSON on long lists, Qwen's output limit made one list take minutes, a local 8B model on this CPU takes minutes per request. |
| Judge | Groq `qwen/qwen3.8-27b` | The answer model judging itself | Another model family, so it does not favour its own wording; checked by hand on 10 answers (9 of 10 agreed). |
| Re-ranking | `ms-marco-MiniLM-L-12-v2`, local | An LLM scoring each chunk | 30 LLM calls per question would use the free answer quota. |

**Total cost: $0.** From the ledger: 29,839 chunk embeddings in about 4.2 hours of wall-clock time on 4 workers (14.7 CPU-hours), 28,425 distinct texts in the cache; Groq answers 412,000 tokens in and 49,000 out over all evaluation runs, graph extraction 41,000 in and 67,000 out in 57 calls. The free tiers' limits shaped the design more than money did: Groq allows 200,000 tokens a day per model, which one GraphRAG evaluation run nearly uses, so the extraction sends only the chunks that carry relations, answers are cached, and graph prompts have a token budget (section 7).

**On a paid tier** the same Groq calls would cost about **$0.23**, at Groq's list price for `gpt-oss-120b` of $0.33 per million input tokens and $0.71 per million output tokens ([console.groq.com/docs/models](https://console.groq.com/docs/models), read on 8 December 2026): answers $0.17 (412,093 in, 49,141 out), extraction $0.06 (41,369 in, 66,624 out). The judge's calls are not in the ledger and are not included; embeddings and re-ranking run locally, so a paid tier would not change them.

## 5. Knowledge graph: ontology and merge check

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

**PostgreSQL or Neo4j?** The graph lives in PostgreSQL tables because each fact's evidence points at a page, a version and a chunk that are already there: a foreign key keeps them consistent, and a new version replaces its page's evidence in one transaction. Since a graph database is the obvious question, Neo4j was measured rather than assumed (`scripts/eval/neo4j_compare.py`, `eval/results/neo4j-compare.json`). Neo4j 2026.11 Community ran in Docker beside the stack (1 GB heap, about 1.5 GB of memory), the whole graph was copied in (17,982 nodes and 72,236 relationships, 23 s), and the walk of section 7 was written in Cypher with the same rules (edge types from the question, hubs not walked through, at most 40 edges a node, the best first). Each of the 30 questions was walked at 1, 2 and 3 hops in both stores, timed from a worker container (median of four runs after a warm-up):

| Hops | Same facts (questions identical) | Facts per walk, PostgreSQL / Neo4j | Median time, PostgreSQL / Neo4j | Slowest, PostgreSQL / Neo4j |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 100% (30 of 30) | 22 / 22 | 1.3 / 9.2 ms | 8 / 42 ms |
| 2 | 99.5% (23 of 30) | 134 / 135 | 3.8 / 29 ms | 19 / 146 ms |
| 3 | 97.3% (16 of 30) | 188 / 190 | 8.6 / 76 ms | 239 / 469 ms |

The facts are the same, so the answers would be: the model sees the facts, not the store. The few extra edges Neo4j finds at 2 and 3 hops come from a rule of the SQL walk the Cypher port does not copy (a node is never visited twice on one path), and they are far from the question, mostly past the prompt's token budget. Neo4j was slower here: the port runs one query per hop over the network, and at 72,000 edges PostgreSQL's indexes already make each hop a few lookups. What Neo4j adds is the queries the walk cannot ask. "How is Dragon Ball GT connected to Daisuke Nishio?" is one `shortestPath` (15 ms: Dragon Ball GT, sequel of Dragon Ball, worked on by Daisuke Nishio), and its Graph Data Science library has community detection, the basis of summarising a graph's clusters in Microsoft-style GraphRAG. It also showed a risk: the same shortest-path query between two names with no path that avoids the hubs searched for nearly 10 minutes at full CPU until it was stopped, so such queries need a time limit.

So the graph stays in PostgreSQL for now, as the course's GraphRAG session also advises (start with a nodes table and an edges table in a relational database; consider a graph database once the pipeline is understood), and the move is prepared rather than made. At a much larger scale (millions of edges, deeper walks, path and cluster questions) the steps would be: (1) put the graph behind one interface, whose writes are `graph/store.py` and whose walk is `traverse`; (2) copy nodes and edges to Neo4j as they change, keeping the evidence in PostgreSQL and linking by id; (3) move the walk, path questions and community summaries to Neo4j and run this same comparison again. Neo4j Community has no clustering or failover; at that scale it means the Enterprise edition or the hosted service.

## 6. Evaluation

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

## 7. RAG vs GraphRAG, and three failures

**GraphRAG wins on multi-hop questions** (62% against 38%). "Who was the series director of the series Dragon Ball GT is a sequel to?" needs two pages: RAG retrieves Dragon Ball GT's page but never Dragon Ball Z's staff list, so it refuses or answers half. The graph walk goes Dragon Ball GT → sequel of → Dragon Ball Z ← worked on (Series Director) ← Daisuke Nishio, and gives the model those facts with the pages they came from, which it cites. Recall@5 on multi-hop rises from 75% to 100%.

**GraphRAG loses on multi-source comparisons** (42% against 58%). Their answer is a figure in each site's page text, which hybrid search finds well; graph mode gives much of the prompt to facts about the work's staff and genres, leaving less room for those chunks, and answers from one or two sites instead of three.

**A token budget.** The first GraphRAG run failed three questions outright: the walk found hundreds of facts and the request reached 10,000 to 12,000 tokens, which the free tier refuses. Graph sources are now cut to about 4,500 tokens, the farthest facts first. This fixed the three errors and cost one correct answer, the first failure below.

Three failures, examined against the graph and the stored pages:

1. **H06, refused.** "The director of Dragon Ball Super: Broly also directed which One Piece movie?" Both facts are in the graph (Tatsuya Nagamine directed Broly and One Piece Film Z). But "directed" selects every staff role containing "director", and Broly has a dozen (Art, CGI, Animation, Trailer Director...). Those first-hop facts fill the budget before the second hop, so the model never sees One Piece Film Z and rightly refuses. Fix: rank the exact role first.
2. **H07, incorrect.** "Who directed the series that Boruto: Naruto Next Generations is a sequel to, according to ANN?" The graph knows Boruto is a sequel of Naruto Shippūden and that Chiaki Kon directed it, but at the second hop, behind Boruto's own 18 "director" credits; the model answered from the other relation it saw (Boruto is also a sequel of a film). Same cause as H06.
3. **L02, incorrect.** "List the Dragon Ball Z movies directed by Shigeyasu Yamauchi." The graph facts were right, but the answer listed one film twice, under ANN's English title and aniSearch's Japanese one (*Moetsukiro!! Nessen, Ressen, Chōgekisen*), and dropped a third. The two titles share no words, so the identity rules keep two nodes. Fix: merge works by the other titles aniSearch lists on the page.

**Bonus: link edges.** Phase 1's links between two works' pages became 1,572 `LINKS_TO` edges. With them, multi-hop dropped from 62% to 44%: a show page links to every related work, and a link does not say how two works relate, so these edges crowd out the typed facts. They stay off by default (`links: true` turns them on).

## 8. The backend chooses, TOON saves tokens, the page shows each step

**Routing.** The user no longer picks RAG or GraphRAG: section 7 showed each wins on different questions, and a user cannot be expected to know which. `POST /ask` now defaults to `mode: auto`. A small, fast model (Groq `openai/gpt-oss-20b`, role `route`, prompt `prompts/route_question.md`) reads the question and returns `rag` or `graph` with a one-sentence reason. The prompt states what the evaluation measured: chains of relations go to the graph, single facts and comparisons across sites to RAG. It is a different model from the one that answers, so routing does not spend the answer model's 8,000 tokens a minute. When it fails, a rule on the question's words decides instead (`rag/router.py`), and a site filter always means RAG, because the walk covers every site. On the 30 questions (`eval/results/route-auto.md`), each choice was scored against the two full runs of section 7:

| | single fact | multi-source | multi-hop | listing | unanswerable | answerable | all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RAG | 90% | **58%** | 38% | 25% | 100% | 62% | 67% |
| GraphRAG | **100%** | 42% | **62%** | 25% | 100% | 69% | 73% |
| Auto (the route model) | 90% | **58%** | **62%** | 25% | 100% | **69%** | **73%** |
| Best of both, per question | 100% | 58% | 62% | 50% | 100% | 75% | 78% |

The model sent seven of the eight multi-hop questions to the graph (the eighth, H04, both modes answer), and every comparison to RAG (one of them by the fallback rule, after a failed call). Its choice was as good as the better mode on 28 of 30 questions (93%). Auto mode scores as well as GraphRAG overall while answering 73% of the questions on the faster, cheaper RAG path (4 s against 16 s on average). The two misses: S07, a single fact that GraphRAG got right and RAG refused, went to RAG; and L01, the films one person directed, went to RAG, which refused, where the graph had half the answer. Lists of a person's works are what the prompt says the graph is for, so this is a miss of the model, not of the rule (which chose the graph). The fallback rule alone would have scored 67%. The score is computed from the two full runs, not from new answers, so these numbers cost 30 routing calls.

**TOON for the graph facts.** TOON (Token-Oriented Object Notation, the official `toon-format` package) writes a list of objects as a table: the field names once, then one line per object. Most of a prompt is page text, which TOON cannot shorten. The one structured part is GraphRAG's facts, so each page's facts are now one table:

```
Dragon Ball GT (TV) > Graph facts
facts[3]{subject,relation,object,evidence}:
  Dragon Ball GT,sequel of,Dragon Ball Z,""
  Osamu Kasai,Series Director of,Dragon Ball GT,""
  Dragon Ball Z,sequel of,Dragon Ball,"(TV) (1989-04-19 to 1996-01-31, sequel)"
```

The first measurement was honest bad news. On the 30 questions, as a table with the same quotes, the facts took only 4% fewer tokens than the sentences they replaced (86,967 → 83,387, gpt-oss's tokenizer). TOON saves most against JSON, and our facts were already short sentences; most of their tokens were the quoted evidence. That quote mostly repeats the fact: a field fact quotes "Series Director: Osamu Kasai". So the `evidence` column now keeps only what the row does not already say, and is empty when the fact says it all (`rag/toon.py: rest_of`). The page and the exact quote stay in the database and in the UI. With that, the facts take **26% fewer tokens** (64,690), and since a graph prompt is limited by its token budget, not by the facts available, **19% more facts fit** in the same budget (1,349 → 1,604; `scripts/eval/toon_tokens.py`). The answer prompt explains the table in one sentence, only when a table is in it. The answers did not get worse: the full GraphRAG run again with TOON (`eval/results/graph-small-k8-toon.md`, fresh answers, same judge) scored 73% on answerable questions against 69%, with no errors and Recall@5 100%. Four verdicts changed. Three got better. L02 now lists all three films: Second Coming was among the facts that now fit. M04 gives each site its own episode count. H07 refuses instead of answering wrongly. H02 went from partial to incorrect for the same answer, the right predecessor with the episode count said to be missing: that is the judge grading it differently, and by its own prompt it is partial. Multi-hop therefore reads 56% instead of 62%. With 30 questions and a model that does not answer the same way twice, this shows that TOON costs no quality, not that it raises it.

**Every step, live.** The worker records each step of an answer with its figures (`rag/trace.py`): the route and its reason, the question's embedding, the keyword and vector searches and their fusion, or for GraphRAG the entities found, the walk hop by hop, the facts and the tokens TOON saved, then the prompt, the model's answer and the citation check. Each step goes to a Redis list as it happens, which `GET /ask/progress/{id}` serves while the API still waits for the answer, and the whole trace comes with the answer. Section 10 shows how the page draws it.

![The steps of a two-hop GraphRAG answer: the route and its reason, the entity, the walk with its two rings of hops, TOON's saving, the added passages, the prompt, the answer and the citation check](img/pipeline.png)

## 9. A changed page changes the answer

`scripts/demo/answer_update.py` edits the test site's Pricing page, re-crawls it and asks "How much does the basic plan cost per month?" before and after. Before: "The basic plan costs $10 per month [1]", citing the Pricing page. After the edit, the incremental crawl stores version 8, the index job replaces the page's chunks in one transaction, and the answer is "$19 per month [1]", citing the same page; no chunk of version 7 is left. A new version also replaces the page's graph evidence and deletes the edges no other page supports (integration test). The whole database, chunks, vectors and graph included, is in a dump that restores into an empty PostgreSQL (`scripts/dump_db.py`, section in the README): the 281 MB dump restored in 333 s into a new pgvector container with 1,736 pages, 3,840 versions, 34,509 chunks, 17,982 nodes, 72,236 edges and 199,354 evidence rows, and a second API started on it answered a search, a document and a graph query.

## 10. The web UI

Everything above can be used from the browser at http://localhost:9070 (logins `admin` / `admin-dev-password` and `viewer` / `viewer-dev-password`; both roles can ask and browse the graph).

- **Ask** is a chat. The empty page offers four starting questions, one per kind: a single fact, a comparison of two sites, a two-hop question and a question the pages cannot answer. There is no RAG / GraphRAG switch: the backend chooses (section 8). While the worker answers, the page shows how: a switch slides to the mode chosen, with the model's reason, then each step lights up as the worker reports it, with what it found. RAG shows its keyword and vector searches side by side and their fusion. GraphRAG shows the entities found, then draws the walk: the entities in the middle, each hop a ring further out, lines drawing outwards hop by hop. It also shows two bars for the tokens TOON saved. The steps stay folded above the answer and can be replayed. Motion uses only transform and opacity, and is switched off for people who ask their system for reduced motion. Each question is a turn: the robot's answer carries `[n]` links to source cards (the source URL, our stored copy, the site and the passage), a refusal is shown as "Not in the sources", and a GraphRAG answer lists the graph facts it walked, with a link to the graph. The conversation stays while the tab is open, but there is no memory: each question is answered on its own, which the page says. A 503 from the free model's per-minute limit shows "Try again" instead of an error page.
- **Graph** draws a node's neighbourhood (1 to 3 hops) across the full width of the page. Clicking a node re-centres the graph; clicking an edge, or a fact in the list below, opens a card over the graph with each page the fact was read from, whether it came from a selector field or the LLM, and the quoted text. The node and depth are in the URL, so a view can be shared.
- **Dashboard** gained an **Indexing** panel: the index queue, chunks per site, graph size and the model calls and tokens from the ledger.

![The Ask page: a GraphRAG answer with its sources](img/ask.png)

![The Graph page: Dragon Ball GT's neighbourhood with the evidence card open](img/graph.png)

## 11. Trying it

`docker compose up -d --build`, then restore the dump (README, "Database dump") to get every page, chunk and graph fact without re-crawling or re-embedding. Answers need a free Groq key in `.env`; without one, crawling, search and the graph still work and Ask returns 503. The free tier allows about 8,000 tokens a minute, and a GraphRAG question uses about 5,000, so leave a minute between two graph questions. Anything in the four franchises can be asked: staff, studios, seasons, sequels, ratings on each site, and questions the pages do not cover, which should be refused.

## 12. What the course taught, and where it is applied

All 16 course handbooks were checked against the code (`docs/phase2/LESSONS.md`: each lesson, where the project applies it, or why not). The RAG and GraphRAG sessions are followed closely: hybrid search fused by RRF, a generated full-text column, HNSW, one embedding model, grounding rules with a refusal path, retrieval tested by Recall@5, the graph as two tables in PostgreSQL, an ontology before extraction, evidence on every edge, names cleaned and matched with their type, and either both retrievals together or a router. Where the project differs, it was measured: 200-token chunks because the embedding model reads only 512, extraction requests of up to 600 tokens, Neo4j not needed at this size.

The check found two real bugs, both fixed: the API held a database connection while waiting for an answer (up to 180 s), and nginx gave up after 60 s, before the API did. Open points, each with its reason, are listed at the end of LESSONS: follow-up questions are not rewritten with the conversation, the login token is in `sessionStorage` and login is not rate-limited, no temperature is set, there is no distance threshold, and there are no graph communities for big-picture questions.
