# Voice-over transcript

Video: `onramp-demo.mp4`, 9:50.5 long. Each line is on screen, in the strip under the picture, from **start** to **end**: say it in that window. Lines marked *Lesson* name the course session they apply.


## 1 · What it is (from 0:00.9)

| Start | End | Say |
| --- | --- | --- |
| 0:00.9 | 0:11.4 | This is a distributed web crawler with an anime theme: it crawls three sites, keeps every version of every page, and answers questions about them with citations. |
| 0:11.4 | 0:18.9 | The stack. Python 3.12 runs the crawl as Celery workers, one container each, taking jobs from a RabbitMQ queue. |
| 0:18.9 | 0:28.3 | Redis holds the shared state, like the rate limit per site; PostgreSQL 16 with pgvector stores pages, versions, chunks, vectors and the knowledge graph. |
| 0:28.3 | 0:38.4 | FastAPI serves the API with a login and two roles, this interface is React with Vite behind nginx, and one docker compose up starts it all. |
| 0:38.4 | 0:50.4 | Why this stack: RabbitMQ gives a killed worker's job to another worker at once, and Redis runs the rate limit as one atomic script, so many workers never overrun a site. |
| 0:50.4 | 1:00.8 | And PostgreSQL keeps a page, its chunks and its graph facts in one transaction: one database for both phases, and no extra service to keep in step. |
| 1:00.8 | 1:10.2 | From Phase 1, two failure cases: workers added in the middle of a crawl, and a worker killed in the middle of a page. |

## 2 · Scaling mid-crawl (from 1:11.1)

| Start | End | Say |
| --- | --- | --- |
| 1:11.1 | 1:16.4 | Each robot is a worker container, walking to the page it is fetching. |
| 1:20.2 | 1:26.4 | I'm adding two more workers to the crawl that is already running. |
| 1:26.4 | 1:36.1 | They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows. |
| 1:36.1 | 1:41.4 | On this site: 396 pages a minute with one worker, 1,083 with four. |
| 1:41.4 | 1:53.4 | *Lesson:* The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both take the last token: the race the backend session warned about. |

## 3 · A worker killed mid-page (from 1:58.2)

| Start | End | Say |
| --- | --- | --- |
| 1:58.2 | 2:06.8 | This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own. |
| 2:07.2 | 2:13.2 | *Lesson:* A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker; |
| 2:13.2 | 2:22.2 | *Lesson:* and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once. |
| 2:28.5 | 2:41.1 | These are two of the failure demos. scripts/demo has three more: a page that times out and is retried, a 429 that is waited out, and a page sent to the dead-letter queue. |
| 2:41.1 | 2:46.4 | The README's Failure demos section explains each one, and run_all.py runs them all. |

## 4 · RAG, step by step (from 2:48.7)

| Start | End | Say |
| --- | --- | --- |
| 2:48.7 | 2:57.6 | First, a small model, gpt-oss-20b on Groq's free tier, reads the question and chooses: plain RAG for a single fact like this one. |
| 2:58.1 | 3:07.1 | RAG means the model answers only from passages retrieved from our own pages, numbered, with the rule: use only these, and cite them. |
| 3:07.3 | 3:17.4 | An embedding turns text into 384 numbers that capture its meaning. Ours is BAAI's bge-small-en-v1.5, run locally with fastembed, free, for every chunk and every question. |
| 3:17.8 | 3:27.9 | Each page was cut into chunks of about 200 tokens that follow its structure, never across a section or a table row, overlapping by 30 tokens. |
| 3:28.1 | 3:34.5 | Now two searches run: keywords find exact names, vectors find the same meaning in other words. |
| 3:35.0 | 3:42.5 | Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top. |
| 3:43.0 | 3:53.5 | Then gpt-oss-120b, served free by Groq, answers in JSON at temperature zero, citing each source; the server drops any citation of a chunk it was not given. |
| 3:55.8 | 4:01.3 | *Lesson:* Hybrid search with RRF, one embedding model for pages and questions, overlapping chunks, |
| 4:01.3 | 4:08.1 | *Lesson:* and a way to say 'I don't know': each is a point of the RAG session's checklist. |

## 5 · Two sites (from 4:11.7)

| Start | End | Say |
| --- | --- | --- |
| 4:11.7 | 4:18.8 | The sites disagree and use different scales, so the answer gives each site's value with its own citation. |
| 4:19.3 | 4:26.8 | Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all. |

## 6 · GraphRAG and hops (from 4:32.9)

| Start | End | Say |
| --- | --- | --- |
| 4:32.9 | 4:42.6 | Plain RAG fails: the answer is on Dragon Ball Z's staff list, which shares no word with the question, so no chunk size fixes it. |
| 4:45.6 | 4:52.7 | A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, how they are related: |
| 4:52.7 | 5:00.2 | Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of Dragon Ball Z. |
| 5:00.2 | 5:09.2 | The graph was built at indexing: most facts come from selector fields, with no model; only lists of related works go to gpt-oss-120b, |
| 5:09.2 | 5:15.6 | which returns each fact as JSON with a quote that must really be in the chunk. |
| 5:16.5 | 5:21.4 | The same router, gpt-oss-20b, sees a chain of relations and chooses GraphRAG. |
| 5:21.8 | 5:29.7 | It finds the question's entity, Dragon Ball GT, by its names, and by the bge-small embeddings of the node names. |
| 5:31.6 | 5:41.3 | A hop is one step along an edge. One hop from Dragon Ball GT reaches Dragon Ball Z and its own staff, the inner ring. |
| 5:41.3 | 5:49.2 | Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues. |
| 5:49.2 | 5:56.3 | Each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum. |
| 5:56.3 | 6:03.4 | The walk never goes through a hub like a studio or a genre, which thousands of shows share. |
| 6:03.9 | 6:13.7 | The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget. |
| 6:14.3 | 6:21.4 | The same gpt-oss-120b then answers from those facts and their pages, with the same citation check as RAG. |
| 6:22.0 | 6:30.6 | *Lesson:* The session said: a nodes table and an edges table in an ordinary database, and either both retrievals or a router first. |
| 6:31.0 | 6:37.4 | *Lesson:* I did both, and on our 30 test questions multi-hop answers went from 38% to 62%. |

## 7 · The graph view (from 6:41.2)

| Start | End | Say |
| --- | --- | --- |
| 6:41.2 | 6:48.3 | Six node types and seven relations, written down before any extraction, so every fact has one fixed shape. |
| 6:49.1 | 6:59.2 | This edge, Dragon Ball GT is a sequel of Dragon Ball Z, was read from an AniChart page: a selector fact, so no model was needed. |
| 6:59.2 | 7:08.2 | *Lesson:* Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text. |
| 7:08.2 | 7:17.6 | *Lesson:* And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a series of the same name stay two. |

## 8 · Not in the pages (from 7:22.6)

| Start | End | Say |
| --- | --- | --- |
| 7:22.6 | 7:29.7 | No crawled page gives his birth date, so it says so instead of answering from the model's memory. |

## 8 · Off topic, big picture, follow-up (from 7:37.4)

| Start | End | Say |
| --- | --- | --- |
| 7:37.4 | 7:47.1 | A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent. |
| 7:51.7 | 8:01.1 | For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report written once by gpt-oss-20b, |
| 8:01.6 | 8:05.0 | and the answer cites one report per group. |
| 8:12.2 | 8:19.8 | And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?' |
| 8:20.8 | 8:26.9 | *Lesson:* Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval. |

## 9 · A changed page changes the answer (from 8:28.2)

| Start | End | Say |
| --- | --- | --- |
| 8:28.2 | 8:37.6 | This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after. |
| 8:41.2 | 8:49.8 | Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, |
| 8:49.8 | 8:55.4 | and now the answer is $19, with no chunk of the old version left. |

## 10 · Evaluation, and what was measured (from 8:56.1)

| Start | End | Say |
| --- | --- | --- |
| 8:56.1 | 9:04.0 | Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed: |
| 9:04.0 | 9:13.7 | GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG. |
| 9:13.8 | 9:23.9 | I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL. |
| 9:24.0 | 9:27.4 | Everything runs on free models, total cost zero. |
| 9:27.5 | 9:32.8 | *Lesson:* Retrieval is tested like unit tests, integration tests run on a real PostgreSQL, |
| 9:32.8 | 9:38.4 | *Lesson:* and every new test is first broken on purpose, to prove it can fail. |

## 11 · Try it yourself (from 9:39.1)

| Start | End | Say |
| --- | --- | --- |
| 9:39.1 | 9:49.9 | Everything is in one docker compose up. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises. |
