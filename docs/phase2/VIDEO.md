# Video script (Phases 1 and 2, at most 10 minutes)

The instructor's guidance: **a mix of both phases, skip the basic stuff, only the interesting parts**. Phase 1 gets about two and a half minutes (scaling and a killed worker), Phase 2 the rest. The plan is about 9½ minutes. Say the narration in your own words; it is written out so nothing important is forgotten.

The crawler demos use our **local test site** (http://localhost:9050) as mock data: 630 pages we control, so we can scale, break and edit them on camera without touching the real sites. The questions use the real crawled data (ANN, AniChart, aniSearch). Viewers can try anything else themselves: `docker compose up`, restore the dump, open http://localhost:9070.

**Waiting cues.** Every scene says how long its waits take and what to do:

- **TALK** — the wait is short; say the narration while it runs, no cut needed.
- **PAUSE** — pause the recording (OBS: the Pause button, or `Win + Alt + R` to stop and start a new clip), resume when the result is on screen. Or cut it later in the editor.
- **FAST** — keep recording, and speed that stretch up 4–8× in the editor.

| Scene | Time | Longest wait |
| --- | --- | --- |
| 1. What it is | 0:00–0:30 | none |
| 2. Scaling mid-crawl | 0:30–1:30 | new workers appear after about 25 s: **TALK** |
| 3. A worker killed mid-page | 1:30–2:30 | 15–30 s: **TALK** |
| 4. One fact | 2:30–3:20 | answer in 5–35 s: **PAUSE** if over 10 s |
| 5. Two sites | 3:20–4:00 | answer in 5–30 s: **PAUSE** |
| 6. Two hops: the backend picks GraphRAG | 4:00–5:30 | each answer 10–30 s: **PAUSE** |
| 7. The graph view | 5:30–6:45 | 1–5 s: **TALK** |
| 8. Not in the pages | 6:45–7:15 | 5–30 s: **PAUSE** |
| 9. A changed page changes the answer | 7:15–8:30 | about 1–2 min: **FAST** |
| 10. Evaluation | 8:30–9:30 | none |
| 11. Try it yourself | 9:30–9:50 | none |

| The Phase 2 spec asks to show | Where |
| --- | --- |
| a single-fact question with working citations | scene 4 |
| a multi-source question with working citations | scene 5 |
| a multi-hop question with working citations | scene 6 |
| an unanswerable question refused | scene 8 |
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

## Phase 1: the interesting parts (0:00–2:30)

**1. What it is (0:00–0:30).** The Phase 2 report, section 1: the architecture diagram.

**Say:** "This is a distributed web crawler for three anime websites, Anime News Network, AniChart and aniSearch, that also answers questions about what it crawled, with citations. Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared state, PostgreSQL for every version of every page. Phase 2 adds retrieval and a knowledge graph on top of the same database."

**2. Scaling mid-crawl (0:30–1:30).** Dashboard: choose **Local test site**, **Full**, **Start crawl**. Then at once in the terminal:

```
docker compose up -d --scale worker=6 --no-deps worker
```

**Wait: TALK.** The two new robots walk into the yard about 25 seconds later; the narration fills that time. Afterwards, set it back with `docker compose up -d --scale worker=4 --no-deps worker` (off camera).

**Say:** "This is our own test site, so we can push it as hard as we like. Each robot is a worker container, and each one is walking to the page it is fetching. I'm adding two more workers to the crawl that is already running. They take jobs from the same queue and share the same per-site rate limit in Redis, so six workers together never go faster than the site allows. On this site: 396 pages a minute with one worker, 1,083 with four."

**3. A worker killed mid-page (1:30–2:30).**

```
.venv\Scripts\python.exe scripts\demo\kill_worker.py
```

**Wait: TALK.** The script waits for a worker to take a page that takes 15 seconds to load, kills that container, and another worker finishes the page 5–12 seconds later. About 30 seconds in all.

**Say:** "This kills the container that is fetching a slow page, in the middle of the fetch. A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker, and every write is idempotent, so the page is stored exactly once. Docker restarts the killed worker on its own." Point at the robot that disappears and the one that takes over.

## Phase 2: questions with citations (2:30–9:30)

**4. One fact (2:30–3:20).** Ask page. Show the welcome screen for a second: four starting questions, one per kind. Click **One fact** ("Who directed Dragon Ball Super: Broly?").

**Wait: PAUSE** once the steps of the answer start to appear under the question, if the seconds counter passes 10 s. Resume when the answer is there.

Expected: Tatsuya Nagamine, with a yellow **1**. Click the **1**: the page jumps to source card 1 and highlights it. Hover the card to show the whole passage, then click **Our copy** (our stored page) and come back.

**Say:** "Every page is split into chunks that follow its structure, so a table row or a show's card is never cut, and embedded on the CPU, for free. A question is answered from keyword search and vector search fused together. The model may only use the numbered sources, and the server removes any citation of a chunk it was not given. Each card links to the original page and to our stored copy."

**5. Two sites (3:20–4:00).** Type in the box (sites: **All sites**):

> Compare One Piece's rating on ANN and aniSearch.

**Wait: PAUSE.** Expected: two figures (ANN about 7.9, aniSearch about 4.18 / 5), one citation per site, and both site badges on the cards.

**Say:** "The sites disagree and use different scales, so the answer gives each site's value with its own citation. Retrieval keeps at most half of the sources from one site, so that a comparison is possible at all."

**6. Two hops: RAG against GraphRAG (4:00–5:30).** There is no mode switch: the backend chooses. To show plain RAG first, set the site filter under the box to **ann** (one site always means RAG), then type:

> Who was the series director of the series Dragon Ball GT is a sequel to?

**Wait: PAUSE.** Expected: RAG finds Dragon Ball GT's page but cannot name the director, or refuses.

Now set the site filter back to **All sites** and send the same question again: the route card shows that the backend chose **GraphRAG**, and the steps show the walk, hop by hop. Tip: copy the question before recording, so both times are a quick paste (`Ctrl + V`, `Enter`).

**Wait: PAUSE** (10–30 s). Expected: Daisuke Nishio, citing Dragon Ball Z's ANN page. It may add that ANN lists Dragon Ball as the predecessor and AniChart lists Dragon Ball Z: both pages say so, and the answer cites each. Open **Graph walked: … facts from Dragon Ball GT** under the answer.

**Say:** "Plain retrieval finds Dragon Ball GT's page, but never Dragon Ball Z's staff list: that page has nothing in common with the question's words. The knowledge graph walks from Dragon Ball GT to Dragon Ball Z through the sequel edge, then to its series director, and gives the model those facts with the pages they came from. On our 30 test questions, multi-hop answers went from 38% to 62%."

**7. The graph view (5:30–6:45).** Under the answer, click **Open Dragon Ball GT in the graph**.

**Wait: TALK** (1–3 s to draw). Show the one-line hint above the graph, then click the line from Dragon Ball GT to **Dragon Ball Z** (the sequel edge): a card opens over the graph with the page and the exact text, "Sequel to Dragon Ball Z". Close it with **Escape**. Click the **Dragon Ball Z** node: the graph re-centres on it. Optionally set **Depth** to 2 (2–5 s).

**Say:** "Six node types: anime, franchise, studio, person, genre and season. Most facts come for free from the fields Phase 1 already extracts by CSS selector; the language model only reads the chunks that list relations. Every edge carries its evidence: the page, the version and the exact text it was read from, here in the card. A new version of a page replaces its evidence, and an edge left without evidence is deleted."

**8. Not in the pages (6:45–7:15).** Back on the Ask page:

> When was Akira Toriyama born?

**Wait: PAUSE.** Expected: a yellow card, **Not in the sources**.

**Say:** "None of the crawled pages gives a birth date, so it says so instead of answering from the model's memory."

**9. A changed page changes the answer (7:15–8:30).** Terminal:

```
.venv\Scripts\python.exe scripts\demo\answer_update.py
```

**Wait: FAST** for the middle (re-crawl and re-index: about 1–2 minutes; use your dry-run time). Keep the first answer and the last lines at normal speed.

**Say** while it starts: "This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the same question before and after." When it ends: "Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, and now the answer is $19, with no chunk of the old version left."

**10. The evaluation (8:30–9:30).** The Phase 2 report, sections 6 and 7 (the table per category, then RAG vs GraphRAG).

**Say:** "Thirty questions checked against the pages, graded by a model from another family, which I checked against my own grades. GraphRAG wins where it should: multi-hop questions go from 38% to 62%, and it refuses far less often. It loses on comparisons between sites, whose figures sit in page text. The free tier also set a real limit: it refuses requests over 8,000 tokens, so graph prompts have a budget, and the report shows what that costs. Everything runs on free models, total cost zero; on a paid tier the same calls would cost about 23 cents."

**11. Try it yourself (9:30–9:50).** The README's Phase 2 section.

**Say:** "Everything is in one `docker compose up`. Restore the database dump and you have every page, chunk and graph fact; then ask it anything about these four franchises."

## If something goes wrong

- **"No answer this time … try again shortly"** under a question: the free tier's per-minute limit. Pause, wait 30–60 s, click **Try again**.
- **The first answer takes almost 2 minutes:** the query worker was loading its model. Pause; the next answers are fast. Warm up before recording.
- **"No query worker"** or 503 every time: `docker compose up -d query-worker`.
- **The robots don't appear:** the workers are still starting; wait for the dashboard to show 4.
- **A mistake on camera:** click **New chat** and ask again; nothing is kept between questions.
