# Voice-over: what to record

The video `onramp-demo.mp4` has 59 narration lines. Record **one MP3 per line**, named by its number: `01.mp3`, `02.mp3` … `59.mp3`. Each line must fit in its **window**, the time its caption is on screen; the **max** column is that window in seconds. Speak at an easy pace: the windows were timed at about 160 words a minute, so most lines have a little room left.

How I will use them: each clip starts at its line's **start** time. A clip a little too long (up to about 10%) is sped up slightly without changing your pitch; a clip much too long gets a short freeze of the picture so nothing is cut off. A clip that is shorter simply ends early, and the picture keeps playing.

Tips: record in a quiet room, the same distance from the microphone each time; leave half a second of silence before and after each line (I trim it); say the *Lesson* lines as written, they name the course session. Lines 45 to 49 (scene 8b) are not in VIDEO.md: I wrote them, so check them first. Any line may be reworded, as long as it still fits its window.


## 1 · What it is

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 01 | 0:01.0 | 10.1 s | This is a distributed web crawler for three anime websites, Anime News Network, AniChart and aniSearch, that also answers questions about what it crawled, with citations. |
| 02 | 0:11.0 | 9.0 s | Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared state, PostgreSQL for every version of every page. |
| 03 | 0:20.0 | 5.6 s | Phase 2 adds retrieval and a knowledge graph on top of the same database. |

## 2 · Scaling mid-crawl

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 04 | 0:26.9 | 5.3 s | Each robot is a worker container, walking to the page it is fetching. |
| 05 | 0:35.9 | 4.9 s | I'm adding two more workers to the crawl that is already running. |
| 06 | 0:40.8 | 9.7 s | They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows. |
| 07 | 0:50.6 | 5.3 s | On this site: 396 pages a minute with one worker, 1,083 with four. |
| 08 | 0:55.8 | 13.4 s | *Lesson (Backend Engineering):* The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both read 'one token left' and both take it: the race the backend session warned about. |

## 3 · A worker killed mid-page

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 09 | 1:15.4 | 8.6 s | This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own. |
| 10 | 1:24.6 | 6.0 s | *Lesson (Auth and Queuing):* A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker; |
| 11 | 1:30.6 | 9.0 s | *Lesson (Auth and Queuing):* and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once. |

## 4 · RAG, step by step

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 12 | 1:46.5 | 7.1 s | First, a small model reads the question and chooses: plain RAG for a single fact like this one. |
| 13 | 1:54.6 | 8.6 s | RAG means the model does not answer from memory. We first retrieve the passages of our own pages that answer the question, |
| 14 | 2:03.2 | 6.4 s | and give the model only those, numbered, with the rule: use only these, and cite them. |
| 15 | 2:09.9 | 9.0 s | An embedding turns text into 384 numbers that capture its meaning, so texts that mean the same thing get numbers that are close. |
| 16 | 2:18.9 | 3.8 s | The model runs locally, on the CPU, for free. |
| 17 | 2:23.4 | 11.2 s | Every page was cut into chunks of about 200 tokens. One vector for a whole page would blur everything it says, and the embedding model reads only 512 tokens. |
| 18 | 2:34.6 | 8.2 s | Our cuts follow the page: a chunk never crosses a section, a table row or a show's card is never cut, |
| 19 | 2:42.8 | 7.5 s | and neighbouring chunks overlap by 30 tokens so a sentence on the edge is whole in one of them. |
| 20 | 2:50.6 | 6.4 s | Now two searches run: keywords find exact names, vectors find the same meaning in other words. |
| 21 | 2:57.9 | 7.5 s | Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top. |
| 22 | 3:06.2 | 7.5 s | The model answers with numbered citations, and the server removes any citation of a chunk it was not given. |
| 23 | 3:17.9 | 9.4 s | *Lesson (RAG Engineering):* Hybrid search fused with RRF, k = 60; the same embedding model for the pages and the question; chunks with overlap on natural boundaries; |
| 24 | 3:27.3 | 8.2 s | *Lesson (RAG Engineering):* and a grounding rule with a way to say 'I don't know': each is a point of the RAG session's checklist. |

## 5 · Two sites

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 25 | 3:40.7 | 7.1 s | The sites disagree and use different scales, so the answer gives each site's value with its own citation. |
| 26 | 3:48.7 | 7.5 s | Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all. |

## 6 · GraphRAG and hops

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 27 | 4:06.3 | 11.6 s | Plain RAG fails here, and the GraphRAG session explains why: the answer is on Dragon Ball Z's staff list, and that page has no word in common with the question. |
| 28 | 4:17.9 | 6.8 s | No chunk size and no bigger top-k fixes that; the link between the two pages is missing. |
| 29 | 4:29.7 | 7.1 s | A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, how they are related: |
| 30 | 4:36.8 | 7.5 s | Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of Dragon Ball Z. |
| 31 | 4:48.5 | 4.5 s | It finds the question's entity, Dragon Ball GT, by its names. |
| 32 | 4:55.9 | 13.0 s | A hop is one step along an edge. One hop from Dragon Ball GT reaches what it is directly linked to: Dragon Ball and Dragon Ball Z, and its own staff, the inner ring. |
| 33 | 5:09.0 | 7.9 s | Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues. |
| 34 | 5:16.8 | 10.5 s | Three hops would go on to his other works; each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum. |
| 35 | 5:27.3 | 7.2 s | The walk never goes through a hub like a studio or a genre, which thousands of shows share. |
| 36 | 5:36.8 | 9.7 s | The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget. |
| 37 | 5:47.5 | 10.8 s | *Lesson (GraphRAG):* The session said: keep the graph as a nodes table and an edges table in an ordinary database, and either run both retrievals or put a router first. |
| 38 | 5:59.3 | 7.1 s | *Lesson (GraphRAG):* I did both: graph facts plus hybrid search in one prompt, and a small model routing each question. |
| 39 | 6:06.4 | 4.9 s | *Lesson (GraphRAG):* On our 30 test questions, multi-hop answers went from 38% to 62%. |

## 7 · The graph view

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 40 | 6:17.8 | 8.6 s | Six node types, defined before any extraction. Most facts come for free from the fields Phase 1 already extracts by CSS selector; |
| 41 | 6:26.4 | 9.3 s | the language model only reads the chunks that list relations, and a fact is kept only if its quote is really in the chunk. |
| 42 | 6:35.8 | 9.0 s | *Lesson (GraphRAG):* Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text. |
| 43 | 6:44.8 | 12.7 s | *Lesson (GraphRAG):* And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a TV series of the same name stay two, because a wrong merge gives confident wrong answers. |

## 8 · Not in the pages

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 44 | 7:03.5 | 12.3 s | None of the crawled pages gives a birth date, so it says so instead of answering from the model's memory: a grounded answer, even if the model happens to know the date. |

## 8 · Off topic, big picture, follow-up

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 45 | 7:21.2 | 9.7 s | A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent. |
| 46 | 7:36.5 | 7.9 s | For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report, |
| 47 | 7:45.3 | 3.4 s | and the answer cites one report per group. |
| 48 | 7:58.1 | 7.5 s | And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?' |
| 49 | 8:06.7 | 6.0 s | *Lesson (RAG Engineering):* Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval. |

## 9 · A changed page changes the answer

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 50 | 8:15.2 | 9.3 s | This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after. |
| 51 | 8:34.2 | 8.6 s | Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, |
| 52 | 8:42.8 | 5.6 s | and now the answer is $19, with no chunk of the old version left. |

## 10 · Evaluation, and what was measured

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 53 | 8:49.6 | 7.9 s | Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed: |
| 54 | 8:57.5 | 9.7 s | GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG. |
| 55 | 9:07.3 | 10.1 s | I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL. |
| 56 | 9:17.6 | 3.4 s | Everything runs on free models, total cost zero. |
| 57 | 9:21.1 | 9.3 s | *Lesson (Quality Engineering):* Retrieval is tested like unit tests, with the expected page in the top five; integration tests run on a real PostgreSQL, never a mock; |
| 58 | 9:30.5 | 5.6 s | *Lesson (Quality Engineering):* and a new test is first broken on purpose, to prove it can fail. |

## 11 · Try it yourself

| # | Start | Max | Say |
| ---: | ---: | ---: | --- |
| 59 | 9:37.3 | 10.8 s | Everything is in one docker compose up. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises. |

In all: 59 lines, 1217 words, 8.0 minutes of speech in a 9.8-minute video (the rest is the picture alone).
