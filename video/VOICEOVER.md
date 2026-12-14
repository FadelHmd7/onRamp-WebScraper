# Voice-over: what to record

Five voice notes, one per part of the video. Record each on your phone in one go and name it `part1`, `part2` … `part5` (any audio format: `.m4a`, `.mp3`, …).

**Easiest way to keep in time:** play `onramp-demo.mp4` on the computer, muted, and record on the phone while it plays. Read the caption at the bottom of the video as it appears: the captions are your teleprompter, and each one is on screen exactly while you should be saying it. Start the video a second or two before the part starts, and start recording at the same moment.

If you prefer to read from this page, each sentence below has the time it starts. Where it says *(silence)*, stop talking: the video shows something on its own.

You do not need to be exact. I cut each voice note at its pauses and move every sentence to the second its caption starts, so small drifts disappear; if a sentence runs long, the picture holds still for a moment. Leave a short breath between sentences, and if you stumble, pause and say the whole sentence again: I keep the last take. Say the *Lesson* sentences as written: they name the course session.


## Part 1 · 0:00 to 2:47 (2:47 long): Introduction, scaling, a worker killed

About 2:29 of speaking.

**1 · What it is**

> **[0:00]** This is a distributed web crawler with an anime theme: it crawls three sites, keeps every version of every page, and answers questions about them with citations.

> **[0:11]** The stack. Python 3.12 runs the crawl as Celery workers, one container each, taking jobs from a RabbitMQ queue.

> **[0:18]** Redis holds the shared state, like the rate limit per site; PostgreSQL 16 with pgvector stores pages, versions, chunks, vectors and the knowledge graph.

> **[0:28]** FastAPI serves the API with a login and two roles, this interface is React with Vite behind nginx, and one docker compose up starts it all.

> **[0:38]** Why this stack: RabbitMQ gives a killed worker's job to another worker at once, and Redis runs the rate limit as one atomic script, so many workers never overrun a site.

> **[0:50]** And PostgreSQL keeps a page, its chunks and its graph facts in one transaction: one database for both phases, and no extra service to keep in step.

> **[1:00]** From Phase 1, two failure cases: workers added in the middle of a crawl, and a worker killed in the middle of a page.

**2 · Scaling mid-crawl**

> **[1:11]** Each robot is a worker container, walking to the page it is fetching.

> *(silence, 4 s)*

> **[1:20]** I'm adding two more workers to the crawl that is already running.

> **[1:26]** They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows.

> **[1:36]** On this site: 396 pages a minute with one worker, 1,083 with four.

> **[1:41]** *Lesson (Backend Engineering):* The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both take the last token: the race the backend session warned about.

**3 · A worker killed mid-page**

> *(silence, 5 s)*

> **[1:58]** This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own.

> **[2:07]** *Lesson (Auth and Queuing):* A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker;

> **[2:13]** *Lesson (Auth and Queuing):* and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once.

> *(silence, 6 s)*

> **[2:28]** These are two of the failure demos. scripts/demo has three more: a page that times out and is retried, a 429 that is waited out, and a page sent to the dead-letter queue.

> **[2:41]** The README's Failure demos section explains each one, and run_all.py runs them all.


## Part 2 · 2:47 to 4:31 (1:44 long): RAG step by step, and two sites

About 1:29 of speaking.

**4 · RAG, step by step**

> **[2:48]** First, a small model, gpt-oss-20b on Groq's free tier, reads the question and chooses: plain RAG for a single fact like this one.

> **[2:58]** RAG means the model answers only from passages retrieved from our own pages, numbered, with the rule: use only these, and cite them.

> **[3:07]** An embedding turns text into 384 numbers that capture its meaning. Ours is BAAI's bge-small-en-v1.5, run locally with fastembed, free, for every chunk and every question.

> **[3:17]** Each page was cut into chunks of about 200 tokens that follow its structure, never across a section or a table row, overlapping by 30 tokens.

> **[3:28]** Now two searches run: keywords find exact names, vectors find the same meaning in other words.

> **[3:35]** Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top.

> **[3:43]** Then gpt-oss-120b, served free by Groq, answers in JSON at temperature zero, citing each source; the server drops any citation of a chunk it was not given.

> **[3:55]** *Lesson (RAG Engineering):* Hybrid search with RRF, one embedding model for pages and questions, overlapping chunks,

> **[4:01]** *Lesson (RAG Engineering):* and a way to say 'I don't know': each is a point of the RAG session's checklist.

**5 · Two sites**

> *(silence, 4 s)*

> **[4:11]** The sites disagree and use different scales, so the answer gives each site's value with its own citation.

> **[4:19]** Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all.

> *(silence until 4:31)*


## Part 3 · 4:31 to 7:21 (2:49 long): GraphRAG and hops, and the graph view

About 2:31 of speaking.

**6 · GraphRAG and hops**

> **[4:32]** Plain RAG fails: the answer is on Dragon Ball Z's staff list, which shares no word with the question, so no chunk size fixes it.

> **[4:45]** A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, how they are related:

> **[4:52]** Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of Dragon Ball Z.

> **[5:00]** The graph was built at indexing: most facts come from selector fields, with no model; only lists of related works go to gpt-oss-120b,

> **[5:09]** which returns each fact as JSON with a quote that must really be in the chunk.

> **[5:16]** The same router, gpt-oss-20b, sees a chain of relations and chooses GraphRAG.

> **[5:21]** It finds the question's entity, Dragon Ball GT, by its names, and by the bge-small embeddings of the node names.

> **[5:31]** A hop is one step along an edge. One hop from Dragon Ball GT reaches Dragon Ball Z and its own staff, the inner ring.

> **[5:41]** Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues.

> **[5:49]** Each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum.

> **[5:56]** The walk never goes through a hub like a studio or a genre, which thousands of shows share.

> **[6:03]** The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget.

> **[6:14]** The same gpt-oss-120b then answers from those facts and their pages, with the same citation check as RAG.

> **[6:21]** *Lesson (GraphRAG):* The session said: a nodes table and an edges table in an ordinary database, and either both retrievals or a router first.

> **[6:31]** *Lesson (GraphRAG):* I did both, and on our 30 test questions multi-hop answers went from 38% to 62%.

**7 · The graph view**

> *(silence, 4 s)*

> **[6:41]** Six node types and seven relations, written down before any extraction, so every fact has one fixed shape.

> **[6:49]** This edge, Dragon Ball GT is a sequel of Dragon Ball Z, was read from an AniChart page: a selector fact, so no model was needed.

> **[6:59]** *Lesson (GraphRAG):* Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text.

> **[7:08]** *Lesson (GraphRAG):* And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a series of the same name stay two.

> *(silence until 7:21)*


## Part 4 · 7:21 to 8:55 (1:33 long): Refusals, global search, follow-ups, a changed page

About 1:06 of speaking.

**8 · Not in the pages**

> **[7:22]** No crawled page gives his birth date, so it says so instead of answering from the model's memory.

**8 · Off topic, big picture, follow-up**

> *(silence, 8 s)*

> **[7:37]** A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent.

> *(silence, 5 s)*

> **[7:51]** For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report written once by gpt-oss-20b,

> **[8:01]** and the answer cites one report per group.

> *(silence, 7 s)*

> **[8:12]** And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?'

> **[8:20]** *Lesson (RAG Engineering):* Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval.

**9 · A changed page changes the answer**

> **[8:28]** This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after.

> *(silence, 4 s)*

> **[8:41]** Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction,

> **[8:49]** and now the answer is $19, with no chunk of the old version left.


## Part 5 · 8:55 to 9:50 (0:55 long): Evaluation, and try it yourself

About 0:52 of speaking.

**10 · Evaluation, and what was measured**

> **[8:56]** Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed:

> **[9:04]** GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG.

> **[9:13]** I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL.

> **[9:23]** Everything runs on free models, total cost zero.

> **[9:27]** *Lesson (Quality Engineering):* Retrieval is tested like unit tests, integration tests run on a real PostgreSQL,

> **[9:32]** *Lesson (Quality Engineering):* and every new test is first broken on purpose, to prove it can fail.

**11 · Try it yourself**

> **[9:39]** Everything is in one docker compose up. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises.


In all: 63 sentences, 1294 words, in a 9:49 video.
