# onRamp Web Scraper — Phase 2 report: RAG and GraphRAG

Phase 2 answers questions about the pages the Phase 1 crawler collected from three anime sites: Anime News Network (ANN), AniChart and aniSearch. Every crawl starts from Dragon Ball, One Piece, Naruto and Detective Conan. Every answer cites the pages it came from. Two kinds of retrieval are built and compared. Plain retrieval-augmented generation (RAG) searches the chunks of the pages. GraphRAG (Track 1) uses a knowledge graph built from the same pages: it walks the graph for questions that need two hops, and reads its community reports for questions about a whole franchise. Every model is free. Embeddings run locally and answers come from Groq's free tier. Code: https://github.com/FadelHmd7/onRamp-WebScraper (branch `phase-2`). The crawler itself is described in the Phase 1 report, [docs/phase1/REPORT.pdf](../phase1/REPORT.pdf).

**Results at a glance**

| | |
| --- | --- |
| Index | all 1,729 current pages: 22,431 small and 12,076 large chunks, 384-dimension vectors in pgvector |
| Knowledge graph | 17,982 nodes, 72,236 edges, 199,354 evidence rows (197,856 from selector fields, 1,498 from the LLM); 207 communities (12,397 nodes), the 68 largest with a report |
| Evaluation, 30 questions | answerable score: RAG 62%, GraphRAG 69%; multi-hop: 38% → 62%; all 4 unanswerable questions refused in both modes |
| Routing | a small model, with a rule as a safety net, picks the mode for each question; the pick was as good as the better mode on 93% of the questions |
| Follow-up questions | rewritten to stand alone from the last 3 exchanges: 7 of 8 follow-up cases read correctly, at no extra model call |
| Distance threshold | 0.60 cosine: all 10 off-topic questions refused without calling the answer model; none of the 30 evaluation questions refused; hybrid search's Recall@5 unchanged (88.5%) |
| TOON | graph facts written as TOON tables take 26% fewer tokens, so 19% more facts fit in a prompt |
| Cost | $0: about 4.2 hours of local embedding on 4 workers; 0.6 M Groq tokens for answers and graph extraction |
| Tests | 944 unit, 192 integration (real PostgreSQL with pgvector, and Redis), 9 browser and 77 UI tests, all in CI |

## 1. Architecture

```mermaid
flowchart LR
    UI["Web UI :9070<br/>Ask, Graph, Dashboard"] -->|"/api"| API["API<br/>FastAPI :9060"]
    API -->|"crawl jobs,<br/>rag.ask"| MQ[["RabbitMQ<br/>crawl · index · query"]]
    API -.->|"waits for<br/>the answer"| R
    MQ -->|"crawl, index"| WK["workers × 4<br/>crawl + index<br/>(fastembed inside)"]
    MQ -->|"query"| QW["query-worker<br/>embeds the question,<br/>retrieves, asks the LLM"]
    WK -->|"HTTP or Chromium"| WEB(("3 websites<br/>+ test site"))
    WK -->|"relation chunks,<br/>community facts"| LLM(("Groq free tier<br/>gpt-oss-120b / 20b"))
    QW -->|"route, numbered sources"| LLM
    WK -->|"versions, chunks,<br/>vectors, graph"| PG[("PostgreSQL 16 + pgvector<br/>chunks (HNSW + GIN), graph,<br/>communities, model_calls")]
    QW -->|"hybrid search,<br/>graph walk, reports"| PG
    QW -->|"answer, live steps"| R[("Redis<br/>results, rate limits")]
```

Phase 2 added four things to the Phase 1 stack, all started by the same `docker compose up`:

- **pgvector in the same PostgreSQL**, not a separate vector store. A page's chunks and graph evidence point at its version, so a new version replaces them in one transaction.
- **An `index` queue**, served by the crawl workers. Each new version is chunked, embedded and added to the graph, with the Phase 1 retries and dead-letter queue.
- **A `query-worker`.** The API never loads a model: `/ask` sends a job to the `query` queue and waits for the result, so a question never waits behind an indexing job.
- **One model interface** (`ai/client.py`). Every call names a role: `answer`, `extract`, `judge`, `route` or `summarize`. It goes through the shared rate limiter with that role's temperature and is written to the `model_calls` ledger.

## 2. How RAG answers a question

```mermaid
flowchart TB
    subgraph IDX["When a page is indexed (index queue)"]
        direction LR
        V["New version<br/>(clean typed blocks)"] --> C["Chunk<br/>200 tokens, overlap 30,<br/>never across a section"]
        C --> E["Embed<br/>bge-small, 384 numbers,<br/>cached by text hash"]
        E --> S[("chunks<br/>HNSW on vectors<br/>GIN on full text")]
    end
    subgraph ASK["When a question is asked (query-worker)"]
        direction LR
        Q["Question<br/>+ last 3 exchanges"] --> RW["Rewrite and route<br/>(gpt-oss-20b)"]
        RW --> QE["Embed the<br/>question"]
        QE --> KW["Keyword search<br/>top 50"]
        QE --> VS["Vector search<br/>top 50"]
        VS --> TH{"closest chunk<br/>≥ 0.60?"}
        TH -->|no| RF["Refuse:<br/>too far"]
        TH -->|yes| F["RRF fusion<br/>k = 60, top 8,<br/>≤ half per site"]
        KW --> F
        F --> P["Numbered sources<br/>+ rules"]
        P --> L["Answer model<br/>gpt-oss-120b, JSON"]
        L --> CC["Citation check<br/>drop unsent numbers"]
        CC --> A["Answer with [n]<br/>→ URL, our copy, quote"]
    end
    S -.-> KW
    S -.-> VS
```

**Indexing** (`rag/indexing.py`):

1. **Chunk** (`rag/chunker.py`). Each page is cut into chunks of about 200 tokens, and each chunk overlaps its neighbour by 30 tokens. The cuts follow the page's structure. A chunk never crosses a section, a table is split only between rows (with its header repeated), and an AniChart card is never cut. Each chunk starts with its heading path, such as "Dragon Ball Z (TV) > Staff", so it still says what it is about on its own. The selector fields (staff, genres, rating) become a "Facts" section.
2. **Embed.** Each chunk becomes a vector of 384 numbers (`BAAI/bge-small-en-v1.5`, run locally with fastembed). The embedding cache is keyed by model and text hash, so a re-crawl embeds only text that changed.
3. **Store.** The chunks replace the page's old chunks in one transaction (`storage/chunks.py`). Each search has its own index: HNSW for the vectors and GIN on a generated full-text column.

**Answering** (`rag/answer.py: ask`):

4. **Read the question in context.** The route call (section 4) returns the question rewritten to stand alone, and that rewritten question is the one searched.
5. **Search two ways**, 50 candidates each. *Keyword search* finds names and numbers exactly. It ranks a chunk by the number of distinct question words it contains, then by how much of its page title the question names. *Vector search* finds chunks that mean the same thing in other words.
6. **Apply the distance threshold.** Vector hits less similar than 0.60 are dropped. If no chunk reaches it, the question is refused without calling the answer model (section 4).
7. **Fuse the two lists** with Reciprocal Rank Fusion. Each list adds 1 / (60 + rank) to a chunk's score, so a chunk found by both lists rises. Of the top 8, at most half come from one site, so an answer can compare sites. A local cross-encoder can optionally re-rank the top 30.
8. **Answer and check.** The model gets the fixed rules, then the numbered sources, then the question (`prompts/answer_rag.md`). The rules say: use only these sources, cite each fact, give each site's value when the sites disagree, and say what is missing. The model replies in JSON. The server removes any citation number it did not send and attaches each citation's URL, our stored copy and the quoted passage. An answer left with no citation is shown as a refusal.

## 3. How GraphRAG answers a question

The graph is built once per page version, beside the chunks. It is then read in two ways: **local search** walks the graph from the entities a question names, and **global search** reads the reports of whole communities.

```mermaid
flowchart TB
    subgraph BUILD["When a page is indexed"]
        direction LR
        SF["Selector fields<br/>staff, studio, genres<br/>(no model)"] --> VAL
        RC["Relation chunks only<br/>→ extract model<br/>(cached per chunk)"] --> VAL{"fits the ontology,<br/>quote in the chunk?"}
        VAL -->|no| REJ["kg_rejections"]
        VAL -->|yes| ID["Resolve names<br/>title | first year"]
        ID --> G[("kg_node, kg_edge,<br/>kg_evidence (page,<br/>version, quote)")]
    end
    subgraph COMM["When the communities are rebuilt"]
        direction LR
        G --> LV["Louvain<br/>(networkx, no model)"]
        LV --> FA["Facts per community<br/>(SQL)"]
        FA --> RP["Report: title, summary,<br/>findings (gpt-oss-20b)"]
        RP --> KC[("kg_community<br/>+ embedding")]
    end
```

**Building the graph** (`graph/jobs.py`):

1. **Ontology first** (`graph/ontology.md`, section 7). It has six node types and seven edge types, and each edge type lists the node types it may join.
2. **Selector facts, with no model.** Phase 1 already extracts ANN's staff and genres, aniSearch's studio and season, and AniChart's cards by CSS selector. They give 197,856 of the 199,354 evidence rows, exact and free.
3. **LLM facts, only where the relations are.** Only the chunks that list related works (ANN's "Related anime", aniSearch's relations box) go to the model. It returns facts as JSON, each with the sentence it came from. A fact is kept only if it fits the ontology and its quote is in the chunk; the rest go to `kg_rejections`.
4. **Resolve names** (`graph/identity.py`, `graph/resolve.py`). Names are normalised, and an Anime's key is its title plus its first year (`dragon ball z|1989`). Looser merges are tagged with the rule that made them, and they were checked by hand.
5. **Evidence on every edge.** Each edge keeps its page, version, chunk or field, and the quote. A new version replaces its page's evidence, and an edge left with no evidence is deleted.

**Local search: walking from the question's entities** (`graph/retrieval.py: ask_graph`)

```mermaid
flowchart LR
    Q["Who was the series director of<br/>the series Dragon Ball GT is a sequel to?"] --> EN["Entities<br/>aliases, longest first<br/>+ name vectors"]
    EN --> ET["Edge types from the words<br/>sequel → RELATED_TO<br/>director → WORKED_ON"]
    ET --> W["Walk ≤ 2 hops<br/>one WITH RECURSIVE query<br/>no hubs, ≤ 40 edges a node"]
    W --> T["Facts per page<br/>as TOON tables<br/>+ their chunks + hybrid fill"]
    T --> L["Answer model<br/>+ citation check"]
```

The two-hop example, as the walk found it in the graph:

```mermaid
flowchart LR
    GT["Dragon Ball GT<br/>(Anime, 1996)"]
    Z["Dragon Ball Z<br/>(Anime, 1989)"]
    DB["Dragon Ball<br/>(Anime, 1986)"]
    N["Daisuke Nishio<br/>(Person)"]
    K["Osamu Kasai<br/>(Person)"]
    GT -->|"RELATED_TO {sequel of}<br/>hop 1"| Z
    GT -->|"RELATED_TO {sequel of}<br/>hop 1"| DB
    N -->|"WORKED_ON {Series Director}<br/>hop 2"| Z
    K -->|"WORKED_ON {Series Director}<br/>hop 1"| GT
```

The answer, Daisuke Nishio, is two hops from the entity, and no page about Dragon Ball GT names him. Each hop multiplies the facts (here 9, then 59), so the default depth is 2 and the maximum 3. The walk never passes *through* a hub: thousands of shows share "Toei Animation", so a studio, genre or season is an end point, never a way through. The facts go to the model as one TOON table per page, with the facts nearest the entities first, within a 3,000-token budget. The chunks they came from follow, then hybrid search results. Answering and the citation check are the same as in RAG.

**Global search: reading the community reports** (`graph/communities.py`)

```mermaid
flowchart LR
    Q["What does the Naruto<br/>franchise consist of?"] --> E["Embed the question"]
    E --> R["Closest community reports<br/>(cosine, threshold 0.60)"]
    R --> B["Reports as numbered<br/>sources, ≤ 4,500 tokens"]
    B --> L["Answer model<br/>+ citation check"]
    L --> A["Answer citing each report<br/>as its central work's page"]
```

Some questions are about a whole franchise, or the whole collection, and no single page or short walk holds the answer. For those the graph is grouped into communities: groups of nodes more connected to each other than to the rest. The communities are found with Louvain (networkx), run on the work and people edges. Each edge has a weight: a sequel or franchise link 3, a creator 2, a staff credit or a studio 1. Genre, season and link edges are left out, because they join everything to everything. Resolution 2 keeps the four franchises apart: at the default of 1, One Piece and Dragon Ball share Toei's staff and fall into one community. For each community, SQL lists its size, years, franchises, most connected works, studios, creators, staff with the most credits and its sequels. A small model (`summarize`, gpt-oss-20b) turns those facts into a title, a summary and up to six findings. The report is embedded, and a rebuild keeps every report whose facts did not change. Global search ranks the reports by similarity to the question and answers from them with the usual citation check. Each report is cited as the page of its community's central work.

## 4. Choosing the way to answer, follow-ups and the distance threshold

```mermaid
flowchart LR
    Q["Question"] --> H{"earlier<br/>exchanges?"}
    H -->|"yes: last 3,<br/>citations removed"| RM
    H -->|no| RM["Route model<br/>gpt-oss-20b, temperature 0"]
    RM -->|"standalone question<br/>+ mode + reason"| M{"mode"}
    RM -.->|"fails"| RULE["Rule on the<br/>question's words"]
    RULE -.-> M
    M -->|"one fact, compare sites"| RAG["RAG"]
    M -->|"chain of relations,<br/>a person's works"| GR["GraphRAG local"]
    M -->|"whole franchise,<br/>the collection"| GL["GraphRAG global"]
```

**Routing.** The user does not choose a mode. A small, fast model reads each question (`prompts/route_question.md`). It returns the question rewritten to stand alone, `rag`, `graph` or `global`, and a one-sentence reason. Routing uses a different model from answering, so it does not spend the answer model's tokens a minute. If the call fails, a rule on the question's words decides. The same rule is a safety net: the small model is not steady on the graph's questions (the same two-hop question came back "rag" on one call and "graph" on the next), so when the rule sees a chain of relations ("is a sequel to", "also directed") or a list of a person's works, the graph is used whatever the model said. Measured again on 15 December 2026 with this rule: 28 right picks out of 30, against 27 for the model alone. A site filter always means RAG. On the 30 evaluation questions, each pick was scored against the two full runs of section 9:

| | single fact | multi-source | multi-hop | listing | unanswerable | answerable | all |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| RAG | 90% | **58%** | 38% | 25% | 100% | 62% | 67% |
| GraphRAG | **100%** | 42% | **62%** | 25% | 100% | 69% | 73% |
| Auto (route model and rule) | 90% | **58%** | **62%** | 25% | 100% | **69%** | **73%** |
| Best of both, per question | 100% | 58% | 62% | 50% | 100% | 75% | 78% |

Auto mode scores as well as GraphRAG while answering two questions in three (20 of 30) on the faster RAG path (4 s against 16 s on average).

**Follow-up questions.** The Ask page is a chat. It sends the last 3 exchanges with each question, each answer cut to 500 characters and stripped of its citations. The same route call rewrites the question, so the rewrite costs no extra model call. The prompt allows only what the conversation already says. The model sees the conversation only when the question points back at it (a pronoun, "and on aniSearch?", a very short question); a question that names its own subject is searched and routed as asked. Recording the demo showed why: with the conversation in view, the model replaced "the series Dragon Ball GT is a sequel to" with a name taken from the previous answer. The rewritten question is used for retrieval and for the answer, and the page shows "Read with the conversation as …" when it differs. Eight follow-up cases were run against the real route model (`scripts/eval/rewrite_eval.py`):

| Case | Asked | Read as | |
| --- | --- | --- | --- |
| F1, a pronoun for a work | Who directed it? | Who directed Dragon Ball Z? | ✓ |
| F2, a pronoun for a person | Which One Piece film did he also direct? | Which One Piece film did Tatsuya Nagamine also direct? | ✓ |
| F3, an elliptical follow-up | And on aniSearch? | What is One Piece's rating on aniSearch? | ✓ |
| F4, a pronoun for a sequel | How many episodes does it have? | How many episodes does Naruto Shippuden have? | ✓ |
| F5, the first of two subjects | Which studio animated the first one? | Which studio animated the first One Piece? | ✗ (meant Detective Conan) |
| F6, a franchise-wide follow-up | Who are the key people behind it overall? | Who are the key people behind the Naruto franchise overall? (global) | ✓ |
| F7, stands alone after another topic | Who composed the music for Dragon Ball Z: Lord Slug? | unchanged | ✓ |
| F8, a first question | When did the Naruto TV series first air? | unchanged | ✓ |

The miss is a genuinely ambiguous reference: "the first one" after Detective Conan and then One Piece was read as One Piece's first series. The page shows how the question was read, so the user can see it and ask again.

**Distance threshold.** Hybrid search ranks by position, so it always returns 8 chunks, even for a question about bread. The threshold is set on the vector side's cosine similarity. It was chosen from measurements: the best chunk similarity of each of the 30 evaluation questions, and of 10 questions about other subjects (`scripts/eval/threshold.py`, `eval/results/threshold.json`):

| | questions | best similarity, range | refused at 0.60 | Recall@5 |
| --- | ---: | --- | ---: | ---: |
| Evaluation questions | 30 | 0.611 to 0.842 | 0 | 88.5%, the same as without it |
| Off-topic ("capital of France", "sourdough", "FIFA 2018", …) | 10 | 0.441 to 0.596 | 10 | – |

The gap is narrow, so 0.60 sits between the two groups rather than at a round number. The least similar chunk any answer cited was 0.593 (H01): it came in through the keyword side, which the threshold does not filter. A refused question costs no answer-model call, and the page shows the closest similarity next to the threshold. The threshold is a setting (`MIN_SIMILARITY`; empty turns it off), because it depends on the embedding model.

**Temperature.** Each role has its own temperature, sent with every request (`MODEL_TEMPERATURE`). It is 0 for answers, extraction, routing and judging, which all want the most likely reading, the same each time. It is 0.2 for community reports, which only word their summaries.

## 5. Data preparation and Phase 1 fixes

Indexing needs clean, complete documents, so Phase 2 began with an audit of what Phase 1 stored:

- **aniSearch show pages were missing.** Two new config rules (`follow` and `depth_limits`) and a polite re-crawl fixed it: 783 URLs in 43 minutes, none failed.
- **Structure for chunking.** AniChart cards now have their title as a heading, and ANN's "Related anime" is a list, one relation per line.
- **Noise removed.** aniSearch's 300-genre filter panel and site-wide boxes are gone; an index page went from 7,700 to 3,057 characters.
- **Re-processing without re-crawling.** `storage/reprocess.py` cleans the saved HTML again: 1,099 new versions, 0 invalid.

Running Phase 2 on a busy laptop also exposed a Phase 1 fault. Two test-site crawls never finished: a few URLs stayed `queued` with no job left in RabbitMQ. The worker logs showed why. Under load, jobs hit Celery's soft time limit in a database query, outside the fetch, which was the only step that handled it. Celery then *acknowledges* the job (`task_acks_on_failure_or_timeout`), even with `acks_late`, so it is never redelivered. Three changes close it:

- **No exception escapes a job.** Any exception in a crawl job, such as a time limit, a bug or a failed send, now counts as a failed attempt, with the usual retry and dead-letter queue.
- **Retries resend lost children.** A retried job, like a redelivered one, sends again the child pages an earlier run accepted but never recorded.
- **A once-a-minute check resends stalled URLs.** It runs on one worker, only while the crawl queue is empty, and resends the URLs queued for more than 5 minutes (`worker/reconcile.py`). This covers jobs lost any other way.

Both new tests failed before the fix. On the real stack, a crawl left stuck on purpose was resent and finished within a minute.

## 6. Chunking: two settings compared

Two settings were indexed for every page and compared on the 30 questions, with the same answer model, judge and top 8:

| | Small (200 tokens, overlap 30) | Large (450 tokens, overlap 60) |
| --- | ---: | ---: |
| Chunks | 22,431 | 12,076 |
| Recall@5, answerable | 85% | 85% |
| Single fact | 90% | **100%** |
| Multi-source | **58%** | 50% |
| Multi-hop | **38%** | 25% |
| Answerable score | 62% | 60% |

The two settings tie overall. Large chunks hold a whole facts table, so single facts are found more often. Small chunks leave room for more pages in a prompt, which comparisons and chains need. **Small is the default**, also because its prompts stay under the free tier's 8,000 tokens a request. Re-ranking with the local cross-encoder raised the answerable score from 62% to 73%. It costs 30 to 45 s a question on a laptop CPU, so it is an option per request.

## 7. Models, cost and the knowledge graph

| Role | Model | Temperature | Rejected alternative, and why |
| --- | --- | ---: | --- |
| Embeddings | `BAAI/bge-small-en-v1.5`, local (fastembed, ONNX on CPU) | – | Gemini embeddings: a quota and a network call for every chunk and question |
| Answers | Groq `openai/gpt-oss-120b` | 0 | Gemini Flash: its free tier allowed 20 answers a day, less than one evaluation run |
| Graph extraction | Groq `openai/gpt-oss-120b`, reasoning effort low | 0 | gpt-oss-20b broke JSON on long lists; a local 8B model takes minutes per request on CPU |
| Routing and rewriting | Groq `openai/gpt-oss-20b` | 0 | The answer model: routing would spend its tokens a minute |
| Community reports | Groq `openai/gpt-oss-20b`, reasoning effort low | 0.2 | The answer model: a rebuild would spend its daily tokens |
| Judge | Groq `qwen/qwen3.8-27b` | 0 | The answer model judging itself; checked by hand on 10 answers (9 agreed) |
| Re-ranking | `ms-marco-MiniLM-L-12-v2`, local | – | An LLM scoring each chunk: 30 calls a question |

**Cost: $0.** The ledger records 29,839 chunk embeddings, about 4.2 hours on 4 workers. Groq used 412,000 tokens in and 49,000 out for all the evaluation answers, and 41,000 in and 67,000 out for graph extraction. At Groq's list price for `gpt-oss-120b` ($0.33 per million input tokens, $0.71 per million output) those calls would cost about $0.23. The free tier's limits shaped the design more than money: 200,000 tokens a day per model, and about 8,000 a minute. That is why extraction reads only the chunks that carry relations, prompts have a token budget, and the community reports use a different model.

**Ontology.** Six node types, each with an identity key, and seven typed edges, each with its allowed ends:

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

- **Evidence.** An LLM fact whose quote is not in its chunk is rejected and logged: 12 of 1,510 were.
- **Identity.** An Anime is its normalised title plus its first year. A remake is a separate node, and so is a film that shares a TV series' name and year. Strict rules run while writing. Looser rules (the same title words in order with the same year; a person's name reordered or with an initial, on the same work) run as a separate pass, and each merge is tagged with its rule.
- **Merge check.** 20 merges were checked by hand against the pages, and 19 were correct. The wrong one joined *Duel Masters Zero* with *Zero Duel Masters*. That error, and three found earlier, each led to a rule fix and a test.
- **Communities.** Louvain at resolution 2 finds 1,342 communities in 1.3 s; the 207 with at least 8 members hold 12,397 nodes. The four largest are the four franchises: Detective Conan (1,145 nodes), Dragon Ball (674), Naruto (549) and One Piece (435), then groups such as Saint Seiya and Sailor Moon (379) and Gundam and City Hunter (341), joined by shared studios and staff. The 68 largest communities (down to 44 nodes) have a report; each report took about 1,700 tokens of gpt-oss-20b. With the default reasoning effort, a quarter of the replies broke Groq's JSON check, because the reasoning used up `max_tokens`; with reasoning effort low, all 40 of the second batch passed. Every report is generated from its facts only. For example, the Dragon Ball report names Akira Toriyama's 83 credits, and one of its findings repeats a source error: AniChart's card says Battle of Gods (2013) is a "Sequel to Dragon Ball DAIMA" (2024).

**Storage.** The graph lives in two PostgreSQL tables, nodes and edges, as the course's GraphRAG session recommends to start. Each fact's evidence points at a page, a version and a chunk that are already in PostgreSQL. Foreign keys keep them consistent, and a new version replaces its page's evidence in one transaction. A dedicated graph database was measured and is a suggestion for later (section 13).

## 8. Questions to try

Each of these shows one part of the system on the Ask page (http://localhost:9070/ask):

| Question | What it shows |
| --- | --- |
| Who directed Dragon Ball Super: Broly? | RAG, one fact from one page |
| Compare One Piece's rating on ANN and aniSearch. | RAG, a value from each site |
| Who was the series director of the series Dragon Ball GT is a sequel to? | GraphRAG local search: two hops |
| Besides the four main franchises, what other groups of anime does the collection cover? | GraphRAG global search: the community reports |
| When did Dragon Ball Z first air? then: Who directed it? | the follow-up is read as "Who directed Dragon Ball Z?" |
| What is the capital of France? | refused as too far, without calling the answer model |
| When was Akira Toriyama born? | on topic, but not in the pages: the model refuses |

## 9. Evaluation

The evaluation set has 30 questions (`eval/questions.json`), each checked against the stored page: 10 single fact, 6 multi-source (where the sites disagree), 8 multi-hop, 2 listing and 4 unanswerable. `scripts/eval/run.py` asks each one through `POST /ask`, and a judge model grades the answer against the reference as correct, partial (half a point) or incorrect. An answerable question that is refused counts as wrong; an unanswerable one counts as right only if it is refused. Recall@5 checks whether an expected source is among the first five the model saw.

| Category | n | RAG Recall@5 | RAG score | GraphRAG Recall@5 | GraphRAG score |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single fact | 10 | 90% | 90% | 90% | **100%** |
| Multi-source | 6 | 100% | **58%** | 100% | 42% |
| Multi-hop | 8 | 75% | 38% | 100% | **62%** |
| Listing | 2 | 50% | 25% | 100% | 25% |
| Unanswerable | 4 | - | 100% | - | 100% |
| **Answerable** | 26 | 85% | 62% | **96%** | **69%** |

- **GraphRAG wins on multi-hop questions**, 62% against 38%. The answer sits on a page that does not look like the question, which the walk reaches and the search does not (section 3).
- **RAG wins on comparisons between sites**, 58% against 42%. The figures are in each site's page text, which hybrid search finds well. The graph facts take room in the prompt that those chunks need.
- **A token budget.** The first GraphRAG run failed three questions outright: their requests reached 10,000 to 12,000 tokens, which the free tier refuses. Graph sources are now cut to a budget, the farthest facts first.
- **TOON.** Written as TOON tables, the graph facts take 26% fewer tokens, so 19% more facts fit within the budget. The full GraphRAG run with TOON scored 73% on answerable questions, with no errors. With 30 questions and a model that does not answer the same way twice, that shows TOON costs no quality, not that it raises it.
- **Link edges.** Phase 1's links between two works' pages became 1,572 optional `LINKS_TO` edges. With them, multi-hop fell to 44%: a link does not say how two works relate, so it crowds out the typed facts. They are off by default.

**Three failures, and their causes:**

1. **H06, refused.** "The director of Dragon Ball Super: Broly also directed which One Piece movie?" "Directed" selects every staff role that contains "director", and Broly has a dozen. Those first-hop facts fill the budget before the second hop is reached. Fix: rank the exact role first.
2. **H07, incorrect.** The Boruto question has the same cause: the right fact is at the second hop, behind 18 "director" credits.
3. **L02, incorrect before TOON.** "List the Dragon Ball Z movies directed by Shigeyasu Yamauchi" listed one film twice, under ANN's English title and aniSearch's Japanese title, which share no words, and missed a third. With TOON the third film fit in the prompt and the answer was right, but the two nodes remain. Fix: merge works by the other titles a page lists.

**Big-picture questions: RAG, local GraphRAG and global search.** These questions have no reference answer to grade against, so the three answers to each were read side by side (`scripts/eval/global_compare.py`, `eval/results/global-compare.json`):

| Question | RAG | GraphRAG local | GraphRAG global |
| --- | --- | --- | --- |
| B1. What does the Naruto franchise consist of? | the TV series, four OAVs, four films and the 20th-anniversary video, from the TV page (3 citations, 4.4 s) | the same plus Naruto Shippūden (3 citations, 5.8 s) | the main line only: Naruto (2002), Shippūden (2007), Boruto (2017) and a Boruto film, from the Naruto community report (1 citation, 2.5 s) |
| B2. Who are the key people behind Detective Conan overall? | 10 people with their roles, from the TV page (3 citations) | 12 people, key animators included (5 citations) | the creator, and Katsuo Ōno with 93 music credits across the community (1 citation, 1.0 s) |
| B3. Besides the four main franchises, what other groups of anime does the collection cover, and which studios made them? | 10 titles from one alphabetical index page | the same index page and one seasonal chart | four groups with their main studios: Pocket Monsters (OLM), Natsume Yuujinchou (Brain's Base), Slayers (J.C.STAFF) and, wrongly, Dragon Ball (Toei) (4 citations) |

Global search is the only mode that answers B3: no page lists the groups in the collection, and the other two modes fall back to whatever index page the words match. For one franchise (B1, B2) the franchise's own pages already list its works and staff, so RAG and the local walk give more detail; a report holds only the 15 most connected works and the 12 staff with the most credits. Two improvements follow: give global search the local results as well for a question about one named franchise, and let the report's question words filter communities (B3 asked to leave out the four franchises).

## 10. Keeping answers current

`scripts/demo/answer_update.py` edits the test site's Pricing page, re-crawls it and asks "How much does the basic plan cost per month?" before and after. Before the edit the answer is "$10 per month [1]"; after it, "$19 per month [1]", citing the same page. The incremental crawl stored version 8, the index job replaced the page's chunks in one transaction, and no chunk of version 7 is left. A new version also replaces the page's graph evidence. The whole database, with chunks, vectors and the graph, is in a dump that restores into an empty PostgreSQL: 281 MB, restored in 333 s (README, "Database dump").

## 11. The web UI

The UI is at http://localhost:9070 (logins `admin` / `admin-dev-password` and `viewer` / `viewer-dev-password`).

- **Ask** is a chat. While the worker answers, the page shows how. A switch slides to the mode chosen (RAG, GraphRAG or global), with the model's reason and, for a follow-up, how the question was read. Each step then lights up as the worker reports it, with what it found:
  - RAG: the keyword and vector searches side by side, the threshold, then their fusion.
  - GraphRAG: the entities, the walk drawn ring by ring, and the tokens TOON saved.
  - Global: the community reports chosen and their similarity.

  After the answer, the steps fold above it and can be replayed. Each `[n]` links to a source card with the URL, our stored copy and the passage. Motion uses only transform and opacity, and it is off for anyone whose system asks for reduced motion.
- **Graph** draws a node's neighbourhood, 1 to 3 hops. Clicking an edge opens its evidence: each page the fact was read from, whether a selector field or the LLM found it, and the quote.
- **Dashboard** has an Indexing panel: the index queue, chunks per site, graph size, and model calls and tokens from the ledger.

![The steps of a two-hop GraphRAG answer: the route and its reason, the entity, the walk with its two rings of hops, TOON's saving, the added passages, the prompt, the answer and the citation check](img/pipeline.png)

![A global search: the route model chose GraphRAG global, the community reports ranked against the 0.60 threshold, and an answer citing one report per group](img/global.png)

![The Graph page: Dragon Ball GT's neighbourhood with the evidence card open](img/graph.png)

## 12. Running it and course alignment

Run `docker compose up -d --build`, then restore the dump (README, "Database dump") to get every page, chunk and graph fact without re-crawling. Answers need a free Groq key in `.env`. Without one, crawling, search and the graph still work, and Ask returns 503. Rebuild the communities and their reports with `python -m onramp_scraper.graph.cli communities`.

All 16 course handbooks were checked against the code (`docs/phase2/LESSONS.md`), lesson by lesson. The RAG and GraphRAG sessions are followed closely:
- hybrid search fused by RRF over HNSW and a generated full-text column
- question rewriting, a distance threshold and a low temperature
- grounding rules with a refusal path, and retrieval tested by Recall@5
- the graph as two tables with an ontology and evidence on every edge
- communities with reports for global search, and a router between the modes

The review also found two real bugs, both fixed. The API held a database connection while it waited for an answer, and nginx timed out before the API did.

## 13. Suggestions for later

- **A graph database at scale.** Neo4j 2026.11 was measured against PostgreSQL with the whole graph copied in and the same walk written in Cypher (`scripts/eval/neo4j_compare.py`). The two stores found the same facts: 100% at 1 hop and 99.5% at 2. PostgreSQL was faster at this size, with medians of 3.8 ms against 29 ms at 2 hops. Neo4j would be worth it for path questions ("how is X connected to Y?" is one `shortestPath`) and for running community detection inside the database, once the graph reaches millions of edges. The move would happen in steps:
  1. Put the graph behind one interface: `graph/store.py` for writes, `traverse` for the walk.
  2. Mirror nodes and edges to Neo4j, keeping the evidence in PostgreSQL and linking by id.
  3. Move the walk and the community detection over, then run the comparison again.

  Path queries need a time limit: one without a hub-free path ran for 10 minutes.
- **Graph quality.** Rank a question's exact staff role first (H06, H07). Merge works by the other titles their pages list (L02). Rebuild the communities automatically after a large crawl; today it is a command.
- **Checking claims.** Check each claim against its cited source with a second model, not only the whole answer.
- **Security and operations.** Keep the login token in an HttpOnly cookie and rate-limit login and `/ask`, index two foreign keys of `kg_evidence`, and pin base images by digest (LESSONS G4, G7, G9).
