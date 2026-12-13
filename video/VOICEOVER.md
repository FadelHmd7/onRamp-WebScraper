# Voice-over: what to record

Five voice notes, one per part of the video. Record each on your phone in one go and name it `part1`, `part2` … `part5` (any audio format: `.m4a`, `.mp3`, …).

**Easiest way to keep in time:** play `onramp-demo.mp4` on the computer, muted, and record on the phone while it plays. Read the caption at the bottom of the video as it appears: the captions are your teleprompter, and each one is on screen exactly while you should be saying it. Start the video a second or two before the part starts, and start recording at the same moment.

If you prefer to read from this page, each sentence below has the time it starts. Where it says *(silence)*, stop talking: the video shows something on its own (a robot walking in, an answer appearing).

Do not worry about being perfectly on time. I cut each voice note at its pauses and move every sentence to the second its caption starts, so small drifts disappear; if a sentence runs long, the picture holds still for a moment. Just leave a short breath between sentences, and if you stumble, pause and say the whole sentence again: I keep the last take.

Say the *Lesson* sentences as written: they name the course session. The sentences of "Off topic, big picture, follow-up" in part 4 were written by me, not taken from VIDEO.md: change any wording you like, as long as it is about as long.


## Part 1 · 0:00 to 1:42 (1:42 long): Phase 1: what it is, scaling, a worker killed

About 1:26 of speaking. Record from 0:00; the voice note should be about 1:42 long.

**1 · What it is**

> **[0:00]** This is a distributed web crawler for three anime websites, Anime News Network, AniChart and aniSearch, that also answers questions about what it crawled, with citations.

> **[0:11]** Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared state, PostgreSQL for every version of every page.

> **[0:20]** Phase 2 adds retrieval and a knowledge graph on top of the same database.

**2 · Scaling mid-crawl**

> **[0:26]** Each robot is a worker container, walking to the page it is fetching.

> *(silence, 4 s)*

> **[0:35]** I'm adding two more workers to the crawl that is already running.

> **[0:40]** They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows.

> **[0:50]** On this site: 396 pages a minute with one worker, 1,083 with four.

> **[0:55]** *Lesson (Backend Engineering):* The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both read 'one token left' and both take it: the race the backend session warned about.

**3 · A worker killed mid-page**

> *(silence, 6 s)*

> **[1:15]** This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own.

> **[1:24]** *Lesson (Auth and Queuing):* A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker;

> **[1:30]** *Lesson (Auth and Queuing):* and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once.


## Part 2 · 1:42 to 3:56 (2:14 long): RAG step by step, and two sites

About 1:55 of speaking. Record from 1:42; the voice note should be about 2:14 long.

**4 · RAG, step by step**

> *(silence, 4 s)*

> **[1:46]** First, a small model reads the question and chooses: plain RAG for a single fact like this one.

> **[1:54]** RAG means the model does not answer from memory. We first retrieve the passages of our own pages that answer the question,

> **[2:03]** and give the model only those, numbered, with the rule: use only these, and cite them.

> **[2:09]** An embedding turns text into 384 numbers that capture its meaning, so texts that mean the same thing get numbers that are close.

> **[2:18]** The model runs locally, on the CPU, for free.

> **[2:23]** Every page was cut into chunks of about 200 tokens. One vector for a whole page would blur everything it says, and the embedding model reads only 512 tokens.

> **[2:34]** Our cuts follow the page: a chunk never crosses a section, a table row or a show's card is never cut,

> **[2:42]** and neighbouring chunks overlap by 30 tokens so a sentence on the edge is whole in one of them.

> **[2:50]** Now two searches run: keywords find exact names, vectors find the same meaning in other words.

> **[2:57]** Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top.

> **[3:06]** The model answers with numbered citations, and the server removes any citation of a chunk it was not given.

> *(silence, 4 s)*

> **[3:17]** *Lesson (RAG Engineering):* Hybrid search fused with RRF, k = 60; the same embedding model for the pages and the question; chunks with overlap on natural boundaries;

> **[3:27]** *Lesson (RAG Engineering):* and a grounding rule with a way to say 'I don't know': each is a point of the RAG session's checklist.

**5 · Two sites**

> *(silence, 5 s)*

> **[3:40]** The sites disagree and use different scales, so the answer gives each site's value with its own citation.

> **[3:48]** Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all.


## Part 3 · 3:56 to 6:57 (3:01 long): GraphRAG and hops, and the graph view

About 2:28 of speaking. Record from 3:56; the voice note should be about 3:01 long.

**6 · GraphRAG and hops**

> *(silence, 10 s)*

> **[4:06]** Plain RAG fails here, and the GraphRAG session explains why: the answer is on Dragon Ball Z's staff list, and that page has no word in common with the question.

> **[4:17]** No chunk size and no bigger top-k fixes that; the link between the two pages is missing.

> *(silence, 5 s)*

> **[4:29]** A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, how they are related:

> **[4:36]** Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of Dragon Ball Z.

> *(silence, 4 s)*

> **[4:48]** It finds the question's entity, Dragon Ball GT, by its names.

> **[4:55]** A hop is one step along an edge. One hop from Dragon Ball GT reaches what it is directly linked to: Dragon Ball and Dragon Ball Z, and its own staff, the inner ring.

> **[5:08]** Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues.

> **[5:16]** Three hops would go on to his other works; each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum.

> **[5:27]** The walk never goes through a hub like a studio or a genre, which thousands of shows share.

> **[5:36]** The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget.

> **[5:47]** *Lesson (GraphRAG):* The session said: keep the graph as a nodes table and an edges table in an ordinary database, and either run both retrievals or put a router first.

> **[5:59]** *Lesson (GraphRAG):* I did both: graph facts plus hybrid search in one prompt, and a small model routing each question.

> **[6:06]** *Lesson (GraphRAG):* On our 30 test questions, multi-hop answers went from 38% to 62%.

**7 · The graph view**

> *(silence, 6 s)*

> **[6:17]** Six node types, defined before any extraction. Most facts come for free from the fields Phase 1 already extracts by CSS selector;

> **[6:26]** the language model only reads the chunks that list relations, and a fact is kept only if its quote is really in the chunk.

> **[6:35]** *Lesson (GraphRAG):* Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text.

> **[6:44]** *Lesson (GraphRAG):* And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a TV series of the same name stay two, because a wrong merge gives confident wrong answers.


## Part 4 · 6:57 to 8:49 (1:51 long): Refusals, global search, follow-ups, a changed page

About 1:10 of speaking. Record from 6:57; the voice note should be about 1:51 long.

**8 · Not in the pages**

> *(silence, 6 s)*

> **[7:03]** None of the crawled pages gives a birth date, so it says so instead of answering from the model's memory: a grounded answer, even if the model happens to know the date.

**8 · Off topic, big picture, follow-up**

> *(silence, 5 s)*

> **[7:21]** A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent.

> *(silence, 6 s)*

> **[7:36]** For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report,

> **[7:45]** and the answer cites one report per group.

> *(silence, 9 s)*

> **[7:58]** And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?'

> **[8:06]** *Lesson (RAG Engineering):* Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval.

**9 · A changed page changes the answer**

> **[8:15]** This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after.

> *(silence, 10 s)*

> **[8:34]** Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction,

> **[8:42]** and now the answer is $19, with no chunk of the old version left.


## Part 5 · 8:49 to 9:49 (1:00 long): Evaluation, and try it yourself

About 0:56 of speaking. Record from 8:49; the voice note should be about 1:00 long.

**10 · Evaluation, and what was measured**

> **[8:49]** Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed:

> **[8:57]** GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG.

> **[9:07]** I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL.

> **[9:17]** Everything runs on free models, total cost zero.

> **[9:21]** *Lesson (Quality Engineering):* Retrieval is tested like unit tests, with the expected page in the top five; integration tests run on a real PostgreSQL, never a mock;

> **[9:30]** *Lesson (Quality Engineering):* and a new test is first broken on purpose, to prove it can fail.

**11 · Try it yourself**

> **[9:37]** Everything is in one docker compose up. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises.
