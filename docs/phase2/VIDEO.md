# Video script (Phases 1 and 2, at most 10 minutes)

The instructor's first guidance was **a mix of both phases, only the interesting parts**. The video now also explains the basics of Phase 2, because the reviewers ask to see that they are understood: what RAG is, what a chunk is and why ours are cut that way, what an embedding is, and for GraphRAG what a hop is (1, 2, 3 hops). They are explained **while answers load**, over the Ask page's live steps, so they cost little extra time. Phase 1 gets about two minutes (scaling and a killed worker), Phase 2 the rest; the plan is about 9¾ minutes. Say the narration in your own words; it is written out so nothing important is forgotten.

**Lesson** lines are the "I applied this because the course taught it" moments: say them as written, they name the session. The full map of lessons to code is `docs/phase2/LESSONS.md`.

The crawler demos use our **local test site** (http://localhost:9050) as mock data: 630 pages we control, so we can scale, break and edit them on camera without touching the real sites. The questions use the real crawled data (ANN, AniChart, aniSearch). Viewers can try anything else themselves: `docker compose up`, restore the dump, open http://localhost:9070.

**Waiting cues.** Every scene says how long its waits take and what to do:

- **TALK** — the wait is short; say the narration while it runs, no cut needed.
- **PAUSE** — pause the recording (OBS: the Pause button, or `Win + Alt + R` to stop and start a new clip), resume when the result is on screen. Or cut it later in the editor.
- **FAST** — keep recording, and speed that stretch up 4–8× in the editor.

| Scene | Time in the recorded video | Longest wait |
| --- | --- | --- |
| 1. What it is | 0:00–0:26 | none |
| 2. Scaling mid-crawl | 0:26–1:12 | new workers appear after about 25 s: **TALK** |
| 3. A worker killed mid-page | 1:12–1:42 | 15–30 s: **TALK** |
| 4. RAG, step by step: one fact | 1:42–3:36 | answer in 5–35 s: **TALK** over the steps |
| 5. Two sites | 3:36–3:56 | answer in 5–30 s: **PAUSE** |
| 6. GraphRAG and hops: two hops | 3:56–6:16 | each answer 10–30 s: **TALK** over the steps |
| 7. The graph view | 6:16–6:58 | 1–5 s: **TALK** |
| 8. Not in the pages | 6:58–7:16 | 5–30 s: **PAUSE** |
| 8b. Off topic, big picture, follow-up | 7:16–8:13 | each answer 5–30 s: **PAUSE** |
| 9. A changed page changes the answer | 8:13–8:49 | about 1–2 min: **FAST** |
| 10. Evaluation, and what was measured | 8:49–9:36 | none |
| 11. Try it yourself | 9:36–9:49 | none |

| The Phase 2 spec asks to show | Where |
| --- | --- |
| a single-fact question with working citations | scene 4 |
| a multi-source question with working citations | scene 5 |
| a multi-hop question with working citations | scene 6 |
| an unanswerable question refused | scene 8 (and an off-topic one in 8b) |
| a changed page updating the answer | scene 9 |
| the graph view | scene 7 |
| the evaluation results | scene 10 |

## Before recording

- **Make it readable.** 1920×1080; browser full screen (`F11`) at zoom **125%**, bookmarks bar hidden; light mode (it reads better on video), chosen once with the moon/sun button in the navbar; terminal font 18 pt or more; notifications off (Windows Focus). A 10-second test take to check the microphone.
- **Keep the data.** Stop the app only with `docker compose down`, never with `-v`: `-v` deletes the crawled pages, the index and the graph.
- **Start** with 4 workers: `docker compose up -d --scale worker=4`, and wait until the navbar says **All systems up** and the dashboard shows 4 robots. The Groq key must be in `.env` (README, "Phase 2").
- **Warm up** about 5 minutes before recording: on the Ask page, click the **One fact** suggestion once. The first question after a start loads the embedding model and can take up to 2 minutes; the next ones take 5–30 s. Then click **New chat**.
- **Dry run** scene 9 once and time it: `.venv\Scripts\python.exe scripts\demo\answer_update.py` ends with four `ok` lines and `PASS`.
- **The free model's limit.** Groq's free tier allows about 8,000 tokens a minute, and a GraphRAG question uses about 5,000. Leave **at least a minute between two GraphRAG questions** (the script already does: the RAG questions sit in between). A 503 shows **Try again** under the question: pause, wait 30 s, click it.
- **Tabs, in order:** the dashboard (signed in as `admin` / `admin-dev-password`), the Ask page, `docs/phase2/REPORT.pdf` open at section 1, and a terminal in the project folder.

## Phase 1: the interesting parts (0:00–2:10)

**1. What it is (0:00–0:30).** The dashboard: the robots at the dock, one building per website, **All systems up**, and the Ask and Graph tabs.

**Say:** "This is a distributed web crawler with an anime theme: it crawls three sites, keeps every version of every page, and answers questions about them with citations. The stack. Python 3.12 runs the crawl as Celery workers, one container each, taking jobs from a RabbitMQ queue. Redis holds the shared state, like the rate limit per site; PostgreSQL 16 with pgvector stores pages, versions, chunks, vectors and the knowledge graph. FastAPI serves the API with a login and two roles, this interface is React with Vite behind nginx, and one docker compose up starts it all."

**Say** (why this stack): "RabbitMQ gives a killed worker's job to another worker at once, and Redis runs the rate limit as one atomic script, so many workers never overrun a site. And PostgreSQL keeps a page, its chunks and its graph facts in one transaction: one database for both phases, and no extra service to keep in step. From Phase 1, two failure cases: workers added in the middle of a crawl, and a worker killed in the middle of a page."

**2. Scaling mid-crawl (0:30–1:20).** Dashboard: choose **Local test site**, **Full**, **Start crawl**. Then at once in the terminal:

```
docker compose up -d --scale worker=6 --no-deps worker
```

**Wait: TALK.** The two new robots walk into the yard about 25 seconds later; the narration fills that time. Afterwards, set it back with `docker compose up -d --scale worker=4 --no-deps worker` (off camera).

**Say:** "Each robot is a worker container, walking to the page it is fetching. I'm adding two more workers to the crawl that is already running. They take jobs from the same queue and share one rate limit per site, so six workers together never go faster than the site allows. On this site: 396 pages a minute with one worker, 1,083 with four."

**Lesson (Backend Engineering):** "The rate limit is a token bucket in Redis, run as one Lua script, so two workers can never both take the last token: the race the backend session warned about."

**3. A worker killed mid-page (1:20–2:10).**

```
.venv\Scripts\python.exe scripts\demo\kill_worker.py
```

**Wait: TALK.** The script waits for a worker to take a page that takes 15 seconds to load, kills that container, and another worker finishes the page 5–12 seconds later. About 30 seconds in all.

**Say:** "This kills the container that is fetching a slow page, in the middle of the fetch. Docker restarts it on its own." Point at the robot that disappears and the one that takes over.

**Lesson (Auth and Queuing):** "A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker; and because a job can run twice, every write is idempotent, keyed on a natural unique key. The page is stored exactly once."

Then list the other demos: `Get-ChildItem scripts\demo -Name -Filter *.py`.

**Say:** "These are two of the failure demos. scripts/demo has three more: a page that times out and is retried, a 429 that is waited out, and a page sent to the dead-letter queue. The README's Failure demos section explains each one, and run_all.py runs them all."

## Phase 2: questions with citations (2:10–9:45)

**4. RAG, step by step: one fact (2:10–3:40).** Ask page. Show the welcome screen for a second: four starting questions, one per kind. Click **One fact** ("Who directed Dragon Ball Super: Broly?").

**Wait: TALK.** The steps appear under the question one by one while the model works (5–35 s): explain them as they come. If the answer is not back when you finish, **PAUSE**.

**Say**, pointing at each step as it lights up:
- The route card: "First, a small model, **gpt-oss-20b** on Groq's free tier, reads the question and chooses: plain RAG for a single fact like this one."
- "**RAG** means the model answers only from passages retrieved from our own pages, numbered, with the rule: use only these, and cite them."
- *Embed the question*: "An **embedding** turns text into 384 numbers that capture its meaning. Ours is BAAI's **bge-small-en-v1.5**, run locally with fastembed, free, for every chunk and every question."
- *Search two ways*: "Each page was cut into **chunks** of about 200 tokens that follow its structure, never across a section or a table row, overlapping by 30 tokens. Now two searches run: keywords find exact names, vectors find the same meaning in other words."
- *Fuse*: "Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to the top."
- *Answer, citations*: "Then **gpt-oss-120b**, served free by Groq, answers in JSON at temperature zero, citing each source; the server drops any citation of a chunk it was not given."

Expected: Tatsuya Nagamine, with a yellow **1**. Click the **1**: the page jumps to source card 1 and highlights it. Hover the card to show the whole passage, then click **Our copy** (our stored page) and come back.

**Lesson (RAG Engineering):** "Hybrid search with RRF, one embedding model for pages and questions, overlapping chunks, and a way to say 'I don't know': each is a point of the RAG session's checklist."

**5. Two sites (3:40–4:10).** Type in the box (sites: **All sites**):

> Compare One Piece's rating on ANN and aniSearch.

**Wait: PAUSE.** Expected: two figures (ANN about 7.9, aniSearch about 4.18 / 5), one citation per site, and both site badges on the cards.

**Say:** "The sites disagree and use different scales, so the answer gives each site's value with its own citation. Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all."

**6. GraphRAG and hops: two hops (4:10–6:10).** The backend chooses the mode; to show plain RAG first, set the site filter under the box to **ann** (one site always means RAG), then type:

> Who was the series director of the series Dragon Ball GT is a sequel to?

**Wait: PAUSE.** Expected: RAG finds Dragon Ball GT's page but cannot name the director, or refuses.

**Say:** "Plain RAG fails: the answer is on Dragon Ball Z's staff list, which shares no word with the question, so no chunk size fixes it."

Set the site filter back to **All sites** and send the same question again (copy it before recording: `Ctrl + V`, `Enter`).

**Wait: TALK** (10–30 s). The route card says **GraphRAG** with the router's reason. Explain over the steps:
- "A **knowledge graph** is two tables: nodes, the things (shows, people, studios), and edges, how they are related: Dragon Ball GT *is a sequel of* Dragon Ball Z; Daisuke Nishio *was series director of* Dragon Ball Z."
- While it answers: "The graph was built at indexing: most facts come from selector fields, with no model; only lists of related works go to **gpt-oss-120b**, which returns each fact as JSON with a quote that must really be in the chunk."
- The route card: "The same router, gpt-oss-20b, sees a chain of relations and chooses GraphRAG." (If the card says *Decided by a rule*: "The router's rule sees a chain of relations, 'is a sequel to', and chooses GraphRAG: the small model is not steady on chains.")
- *Find the entities*: "It finds the question's entity, Dragon Ball GT, by its names, and by the bge-small embeddings of the node names."
- *Walk the graph*, pointing at the rings: "A **hop** is one step along an edge. One hop from Dragon Ball GT reaches Dragon Ball Z and its own staff, the inner ring. Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series director of the show it continues. Each hop multiplies the facts, here 9 then 59, so two is the default and three the maximum. The walk never goes through a hub like a studio or a genre, which thousands of shows share."
- *Write the facts as TOON*: "The facts go to the model as a compact table, a quarter fewer tokens than sentences, so more facts fit in the free tier's budget."
- *The model answers*: "The same gpt-oss-120b then answers from those facts and their pages, with the same citation check as RAG."

Expected: Daisuke Nishio, citing Dragon Ball Z's ANN page. It may add that ANN lists Dragon Ball as the predecessor and AniChart lists Dragon Ball Z: both pages say so, and the answer cites each.

**Lesson (GraphRAG, session 18):** "The session said: a nodes table and an edges table in an ordinary database, and either both retrievals or a router first. I did both, and on our 30 test questions multi-hop answers went from 38% to 62%."

**7. The graph view (6:10–7:00).** Under the answer, click **Open Dragon Ball GT in the graph**.

**Wait: TALK** (1–3 s to draw). Click the line from Dragon Ball GT to **Dragon Ball Z** (the sequel edge): a card opens over the graph with the page and the exact text, "Sequel to Dragon Ball Z". Close it with **Escape**. Click the **Dragon Ball Z** node: the graph re-centres on it.

**Say:** "Six node types and seven relations, written down before any extraction, so every fact has one fixed shape. This edge, Dragon Ball GT is a sequel of Dragon Ball Z, was read from an AniChart page: a selector fact, so no model was needed."

**Lesson (GraphRAG):** "Store the source on every edge, so an answer can be traced back: here is the page, the version and the exact text. And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a series of the same name stay two."

**8. Not in the pages (7:00–7:20).** Back on the Ask page:

> When was Akira Toriyama born?

**Wait: PAUSE.** Expected: a yellow card, **Not in the sources**.

**Say:** "No crawled page gives his birth date, so it says so instead of answering from the model's memory."

**8b. Off topic, big picture, follow-up (about 50 s).** Three more questions, typed one after the other:

> What is the capital of France?

Expected: refused at once; the search step shows **closest 0.58 · threshold 0.60** and the later steps are greyed out.

**Say:** "A question about something else is stopped before the model: the closest passage scores 0.58, under the threshold of 0.60, so no tokens are spent."

> Besides the four main franchises, what other groups of anime does the collection cover?

**Wait: PAUSE.** Expected: the switch slides to **Global**, and the answer cites one community report per group.

**Say:** "For a big-picture question the router picks global search: the graph is grouped into communities, each with a short report written once by gpt-oss-20b, and the answer cites one report per group."

> When did Dragon Ball Z first air?

then

> Who directed it?

**Wait: PAUSE** for each. Expected: the route card of the second shows **Read with the conversation as: "Who directed Dragon Ball Z?"**.

**Say:** "And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who directed Dragon Ball Z?'"

**Lesson (RAG Engineering):** "Always apply a distance threshold, and rewrite a follow-up with a small model before retrieval."

**9. A changed page changes the answer (7:20–8:20).** Terminal:

```
.venv\Scripts\python.exe scripts\demo\answer_update.py
```

**Wait: FAST** for the middle (re-crawl and re-index: about 1–2 minutes; use your dry-run time). Keep the first answer and the last lines at normal speed.

**Say** while it starts: "This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after." When it ends: "Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, and now the answer is $19, with no chunk of the old version left."

**10. Evaluation, and what was measured (8:20–9:30).** The Phase 2 report: the table per category (section 9), the routing table (section 4), the Neo4j suggestion (section 13) and the cost (section 7). The only scene outside the app: the app has no page with the evaluation scores.

**Say:** "Thirty questions checked against the pages, graded by a model from another family. Every claim here was measured, not assumed: GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three questions in four to plain RAG and scores as well as GraphRAG. I also ran Neo4j in Docker with the whole graph: the same facts, about eight times slower at this size, so the graph stays in PostgreSQL. Everything runs on free models, total cost zero."

**Lesson (Quality Engineering):** "Retrieval is tested like unit tests, integration tests run on a real PostgreSQL, and every new test is first broken on purpose, to prove it can fail."

**11. Try it yourself (9:30–9:45).** The Ask page's welcome screen: the starting questions and the question box.

**Say:** "Everything is in one `docker compose up`. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises."

## Recording it automatically

The video can be shot without a person at the keyboard: `scripts/video/record.py` drives the running app in a headless Chromium (Playwright) scene by scene, exactly as written above, with a drawn pointer, a spotlight on what each line is about, and the narration as captions under the picture. `scripts/video/assemble.py` joins the takes with ffmpeg (from the `imageio-ffmpeg` package, nothing to install).

```
.venv\Scripts\python.exe scripts/video/record.py              # every scene (or name some: s04 s06)
uv run --no-project --with imageio-ffmpeg python scripts/video/assemble.py
```

Output, in `video/` (working files, not committed): `onramp-demo.mp4` (1920×1080, 30 fps, silent), `onramp-demo.srt` and `TRANSCRIPT.md`, which lists each line of the narration with the second it starts and ends, for the voice-over. Everything shown is real: the answers come from the model while recording, and the terminal panel shows the real output of the commands. Waits for the model are cut, the re-crawl of scene 9 plays 8× faster, and stretches without narration (typing, scrolling) play 1.75× faster. Captions are timed at 2.7 words a second.

### Adding the voice

The voice-over is recorded separately, as five voice notes (any audio format) in `video/voices/`, then put on the video:

```
uv run --no-project --with faster-whisper --with imageio-ffmpeg python scripts/video/transcribe.py
.venv\Scripts\python.exe scripts/video/dub.py
```

`transcribe.py` finds the time of every spoken word with Whisper, locally. `dub.py` matches each recording to its part of the video by its words, whatever its file name, and places every sentence on the picture it describes. Where the voice is longer than the picture, the picture holds its last frame; where it is shorter, the picture plays up to twice as fast. Listed stumbles are cut, long pauses are shortened, the voice plays 4% faster so the video stays under 10 minutes, and it is normalised to -16 LUFS. The subtitles come from `video/voices/spoken.md`, the words as said with names spelled right. The result is `video/onramp-demo-voiced.mp4`, 9:57.

## If something goes wrong

- **"No answer this time … try again shortly"** under a question: the free tier's per-minute limit. Pause, wait 30–60 s, click **Try again**.
- **The first answer takes almost 2 minutes:** the query worker was loading its model. Pause; the next answers are fast. Warm up before recording.
- **"No query worker"** or 503 every time: `docker compose up -d query-worker`.
- **The robots don't appear:** the workers are still starting; wait for the dashboard to show 4.
- **A mistake on camera:** click **New chat** and ask again; nothing is kept between questions.
