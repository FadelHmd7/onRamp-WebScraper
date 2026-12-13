# Voice-over transcript

Video: `onramp-demo.mp4`, 9:49.1 long. Each line is on screen, in the strip under the picture, from **start** to **end**: say it in that window. Lines marked *Lesson* name the course session they apply.


## 1 · What it is (from 0:01.0)

| Start | End | Say |
| --- | --- | --- |
| 0:01.0 | 0:11.0 | This is a distributed web crawler for three anime websites, Anime News Network, AniChart and aniSearch, that also answers questions about what it crawled, with citations. |
| 0:11.0 | 0:20.0 | Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared state, PostgreSQL for every version of every page. |
| 0:20.0 | 0:25.7 | Phase 2 adds retrieval and a knowledge graph on top of the same database. |

## 2 · Scaling mid-crawl (from 0:26.9)

| Start | End | Say |
| --- | --- | --- |
| 0:26.9 | 0:32.2 | Each robot is a worker container, walking to the page it is fetching. |
| 0:35.9 | 0:40.8 | I'm adding two more workers to the crawl that is already running. |
| 0:40.8 | 0:50.6 | They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows. |
| 0:50.6 | 0:55.8 | On this site: 396 pages a minute with one worker, 1,083 with four. |
| 0:55.8 | 1:09.2 | *Lesson:* The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both read 'one token left' and both take it: the race the backend session warned about. |

## 3 · A worker killed mid-page (from 1:15.4)

| Start | End | Say |
| --- | --- | --- |
| 1:15.4 | 1:24.0 | This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own. |
| 1:24.6 | 1:30.6 | *Lesson:* A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker; |
| 1:30.6 | 1:39.5 | *Lesson:* and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once. |

## 4 · RAG, step by step (from 1:46.5)

| Start | End | Say |
| --- | --- | --- |
| 1:46.5 | 1:53.7 | First, a small model reads the question and chooses: plain RAG for a single fact like this one. |
| 1:54.6 | 2:03.2 | RAG means the model does not answer from memory. We first retrieve the passages of our own pages that answer the question, |
| 2:03.2 | 2:09.6 | and give the model only those, numbered, with the rule: use only these, and cite them. |
| 2:09.9 | 2:18.9 | An embedding turns text into 384 numbers that capture its meaning, so texts that mean the same thing get numbers that are close. |
| 2:18.9 | 2:22.7 | The model runs locally, on the CPU, for free. |
| 2:23.4 | 2:34.6 | Every page was cut into chunks of about 200 tokens. One vector for a whole page would blur everything it says, and the embedding model reads only 512 tokens. |
| 2:34.6 | 2:42.8 | Our cuts follow the page: a chunk never crosses a section, a table row or a show's card is never cut, |
| 2:42.8 | 2:50.3 | and neighbouring chunks overlap by 30 tokens so a sentence on the edge is whole in one of them. |
| 2:50.6 | 2:57.0 | Now two searches run: keywords find exact names, vectors find the same meaning in other words. |
| 2:57.9 | 3:05.4 | Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top. |
| 3:06.2 | 3:13.7 | The model answers with numbered citations, and the server removes any citation of a chunk it was not given. |
| 3:17.9 | 3:27.3 | *Lesson:* Hybrid search fused with RRF, k = 60; the same embedding model for the pages and the question; chunks with overlap on natural boundaries; |
| 3:27.3 | 3:35.5 | *Lesson:* and a grounding rule with a way to say 'I don't know': each is a point of the RAG session's checklist. |

## 5 · Two sites (from 3:40.7)

| Start | End | Say |
| --- | --- | --- |
| 3:40.7 | 3:47.8 | The sites disagree and use different scales, so the answer gives each site's value with its own citation. |
| 3:48.7 | 3:56.2 | Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all. |

## 6 · GraphRAG and hops (from 4:06.3)

| Start | End | Say |
| --- | --- | --- |
| 4:06.3 | 4:17.9 | Plain RAG fails here, and the GraphRAG session explains why: the answer is on Dragon Ball Z's staff list, and that page has no word in common with the question. |
| 4:17.9 | 4:24.6 | No chunk size and no bigger top-k fixes that; the link between the two pages is missing. |
| 4:29.7 | 4:36.8 | A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, how they are related: |
| 4:36.8 | 4:44.3 | Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of Dragon Ball Z. |
| 4:48.5 | 4:53.0 | It finds the question's entity, Dragon Ball GT, by its names. |
| 4:55.9 | 5:09.0 | A hop is one step along an edge. One hop from Dragon Ball GT reaches what it is directly linked to: Dragon Ball and Dragon Ball Z, and its own staff, the inner ring. |
| 5:09.0 | 5:16.8 | Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues. |
| 5:16.8 | 5:27.3 | Three hops would go on to his other works; each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum. |
| 5:27.3 | 5:34.4 | The walk never goes through a hub like a studio or a genre, which thousands of shows share. |
| 5:36.8 | 5:46.6 | The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget. |
| 5:47.5 | 5:58.3 | *Lesson:* The session said: keep the graph as a nodes table and an edges table in an ordinary database, and either run both retrievals or put a router first. |
| 5:59.3 | 6:06.4 | *Lesson:* I did both: graph facts plus hybrid search in one prompt, and a small model routing each question. |
| 6:06.4 | 6:11.3 | *Lesson:* On our 30 test questions, multi-hop answers went from 38% to 62%. |

## 7 · The graph view (from 6:17.8)

| Start | End | Say |
| --- | --- | --- |
| 6:17.8 | 6:26.4 | Six node types, defined before any extraction. Most facts come for free from the fields Phase 1 already extracts by CSS selector; |
| 6:26.4 | 6:35.8 | the language model only reads the chunks that list relations, and a fact is kept only if its quote is really in the chunk. |
| 6:35.8 | 6:44.8 | *Lesson:* Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text. |
| 6:44.8 | 6:57.4 | *Lesson:* And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a TV series of the same name stay two, because a wrong merge gives confident wrong answers. |

## 8 · Not in the pages (from 7:03.5)

| Start | End | Say |
| --- | --- | --- |
| 7:03.5 | 7:15.8 | None of the crawled pages gives a birth date, so it says so instead of answering from the model's memory: a grounded answer, even if the model happens to know the date. |

## 8 · Off topic, big picture, follow-up (from 7:21.2)

| Start | End | Say |
| --- | --- | --- |
| 7:21.2 | 7:30.9 | A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent. |
| 7:36.5 | 7:44.3 | For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report, |
| 7:45.3 | 7:48.7 | and the answer cites one report per group. |
| 7:58.1 | 8:05.6 | And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?' |
| 8:06.7 | 8:12.7 | *Lesson:* Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval. |

## 9 · A changed page changes the answer (from 8:15.2)

| Start | End | Say |
| --- | --- | --- |
| 8:15.2 | 8:24.6 | This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after. |
| 8:34.2 | 8:42.8 | Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, |
| 8:42.8 | 8:48.4 | and now the answer is $19, with no chunk of the old version left. |

## 10 · Evaluation, and what was measured (from 8:49.6)

| Start | End | Say |
| --- | --- | --- |
| 8:49.6 | 8:57.5 | Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed: |
| 8:57.5 | 9:07.2 | GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG. |
| 9:07.3 | 9:17.4 | I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL. |
| 9:17.6 | 9:21.0 | Everything runs on free models, total cost zero. |
| 9:21.1 | 9:30.5 | *Lesson:* Retrieval is tested like unit tests, with the expected page in the top five; integration tests run on a real PostgreSQL, never a mock; |
| 9:30.5 | 9:36.1 | *Lesson:* and a new test is first broken on purpose, to prove it can fail. |

## 11 · Try it yourself (from 9:37.3)

| Start | End | Say |
| --- | --- | --- |
| 9:37.3 | 9:48.1 | Everything is in one docker compose up. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises. |
