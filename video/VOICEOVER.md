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

Written to be spoken, as one story. The times in brackets are rough landmarks for where each paragraph starts, not word-by-word timing; *(pause)* marks where the screen does something on its own.

**[4:32]** So here plain RAG gets stuck, and this is exactly the problem the GraphRAG session talked about. The answer is on Dragon Ball Z's staff list, and that page shares no word with my question, so no chunk size can fix it.

**[4:45]** That's where the knowledge graph comes in. It's just two tables: nodes, the things like shows, people and studios, and edges, how they're connected. Dragon Ball GT is a sequel of Dragon Ball Z, and Daisuke Nishio directed Dragon Ball Z.

**[5:00]** We built the graph while indexing. Most facts come from fields we already extract with CSS selectors, with no model at all. Only the lists of related works go to gpt-oss-120b, which must return each fact with a quote that's really in the text.

**[5:16]** This time the router, gpt-oss-20b, sees a chain of relations and picks GraphRAG. It finds the question's entity, Dragon Ball GT, by its names, and also with the bge-small embeddings of the node names.

**[5:31]** Now the walk. A hop is one step along an edge. One hop from Dragon Ball GT reaches Dragon Ball Z and its staff, the inner ring. The second hop reaches their neighbours, the outer ring, and there's Daisuke Nishio. Each hop multiplies the facts, here from 9 to 59, so two is the default. And the walk never passes through a hub, like a studio, that thousands of shows share.

**[6:03]** The facts go to the model as a compact table, about a quarter fewer tokens than sentences, so more of them fit in the free budget. Then the same gpt-oss-120b answers, with the same citation check as RAG.

**[6:21]** This follows the GraphRAG session closely: a nodes table and an edges table in an ordinary database, and a router in front. And on our thirty test questions, multi-hop answers went from 38 to 62 percent.

*(pause while the graph opens)*

**[6:41]** Here's the graph view. The six node types and seven relations were defined before any extraction. If I open this edge, Dragon Ball GT is a sequel of Dragon Ball Z, you can see it was read from an AniChart page field, so no model was needed.

**[6:59]** That's the other lesson: keep the source on every edge, so every answer can be traced back to its page. And merge names carefully: DBZ and Dragon Ball Z are one node, but a film and a series with the same name stay apart.


## Part 4 · 7:21 to 8:55 (1:33 long): Refusals, global search, follow-ups, a changed page

**[7:22]** Akira Toriyama's birth date isn't on any crawled page, so the assistant says so, instead of answering from the model's memory.

*(pause)*

**[7:37]** And if I ask about something completely different, like the capital of France, it never reaches the model at all: the closest passage scores 0.58, under our threshold of 0.60, so no tokens are spent.

*(pause)*

**[7:51]** For a big-picture question, the router picks global search. The graph is grouped into communities, each with a short report written once by gpt-oss-20b, and the answer cites one report per group.

*(pause)*

**[8:12]** Follow-ups work too: "Who directed it?" is read as "Who directed Dragon Ball Z?". Both the threshold and this rewriting come from the RAG session.

**[8:28]** Finally, pages change. This script edits a page on our test site from 10 to 19 dollars a month, crawls it again, and asks the same question before and after.

*(pause)*

**[8:41]** Before, the answer was 10 dollars, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks, and now the answer is 19 dollars, with nothing left from the old version.


## Part 5 · 8:55 to 9:50 (0:55 long): Evaluation, and try it yourself

**[8:56]** All of this was measured. Thirty questions, checked against the pages and graded by a model from another family. GraphRAG wins multi-hop and loses on comparing sites, so the router sends most questions to plain RAG and still scores as well as GraphRAG.

**[9:13]** I also tried Neo4j with the whole graph: same facts, about eight times slower here, so the graph stays in PostgreSQL. And everything runs on free models: total cost, zero.

**[9:27]** Retrieval is tested like unit tests, integration tests run on a real database, and every new test is first broken on purpose, to prove it can fail.

**[9:39]** One docker compose up starts everything. Restore the dump, and ask it anything about these four franchises.
