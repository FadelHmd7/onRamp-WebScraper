# Video guide (Phases 1 and 2, at most 10 minutes)

The instructor's guidance: **a mix of both phases, skip the basic stuff, only the interesting parts**. So Phase 1 gets two minutes (scaling and a killed worker), and Phase 2 the rest. The plan is about 9½ minutes. Say the narration in your own words; it is written out so nothing important is forgotten.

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

- **Recorder:** OBS Studio or `Win + Alt + R`, 1920×1080, microphone on, a 10-second test take. Terminal font 16 pt or more, browser zoom 110–125%, notifications off. Pick light or dark mode once and keep it.
- **Keep the data.** Stop the app only with `docker compose down`, never with `-v`: `-v` deletes the crawled pages, the index and the graph.
- **Start** with 4 workers: `docker compose up -d --scale worker=4`. The Groq key must be in `.env` (README, "Phase 2").
- **Warm up** the models once, so the first answer on camera is not slow: ask any question on the Ask page (http://localhost:9070/ask).
- **Dry run** scene 9 once: `.venv\Scripts\python.exe scripts\demo\answer_update.py` ends with four `ok` lines and `PASS`.
- **Tabs:** the dashboard (signed in as `admin` / `admin-dev-password`), the Ask page, the Graph page, and `docs/phase1/REPORT.pdf` open at section 8.

## Phase 1: the interesting parts (0:00–2:00)

**1. What it is (0:00–0:30).** Show the report's architecture diagram (section 8).

**Say:** "This is a distributed web crawler for three anime websites, Anime News Network, AniChart and aniSearch, that now answers questions about what it crawled, with citations. Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared state, PostgreSQL for every version of every page. Phase 2 adds retrieval and a knowledge graph on top of the same database."

**2. Scaling mid-crawl (0:30–1:15).** On the dashboard choose **Local test site**, **Full**, **Start crawl**, then at once in the terminal:

```
docker compose up -d --scale worker=6 --no-deps worker
```

**Say:** "Each robot is a worker container. Two more join the running crawl about 25 seconds later, and they share the same queue and the same per-site rate limit in Redis: 396 pages a minute with one worker, 1,083 with four."

**3. A worker killed mid-page (1:15–2:00).**

```
.venv\Scripts\python.exe scripts\demo\kill_worker.py
```

**Say:** "This kills the container that is fetching a page. Because a job is acknowledged only after it finishes, RabbitMQ gives it to another worker within a second, and every write is idempotent, so the page is stored once." Point at the robot that vanishes and the one that takes over.

## Phase 2: questions with citations (2:00–9:30)

**4. A single fact (2:00–3:00).** Ask page, mode **RAG**, all sites:

> Who directed Dragon Ball Super: Broly?

Expected: Tatsuya Nagamine, cited. Click the citation number, then the source link (ANN's page) and **Our copy**.

**Say:** "Every page is split into chunks that follow its structure, so a table row or a show's card is never cut, and embedded locally, for free. A question is answered from keyword and vector search fused together. The model may only use the numbered sources; the server removes any citation of a chunk it was not given."

**5. Several sources (3:00–3:50).**

> Compare One Piece's rating on ANN and aniSearch.

Expected: two figures (ANN about 7.9, aniSearch about 4.18 / 5), one citation per site.

**Say:** "The sites disagree, so the answer gives each site's value with its own citation. Retrieval keeps at most half of the sources from one site, so a comparison is possible."

**6. Two hops: RAG against GraphRAG (3:50–5:30).** First in **RAG** mode, then the same question in **GraphRAG**:

> Dragon Ball GT is a sequel to which series, and who was that series' series director according to ANN?

Expected: RAG names Dragon Ball Z but not the director. GraphRAG: "Dragon Ball GT is a sequel to Dragon Ball Z, and the series director of Dragon Ball Z according to ANN is Daisuke Nishio", with citations. Open **Graph walked: … facts from Dragon Ball GT** under the answer.

**Say:** "Plain retrieval finds Dragon Ball GT's page but never Dragon Ball Z's staff list: the second page has nothing in common with the question. The knowledge graph walks from Dragon Ball GT to Dragon Ball Z through the sequel relation, then to its series director, and gives the model those facts with the pages they came from."

**7. The graph view (5:30–6:30).** In that panel click **Open Dragon Ball GT in the graph** (or search `Dragon Ball Z` on the Graph page). Set depth 2. Click an edge, for example the director's.

**Say:** "Six node types: anime, franchise, studio, person, genre and season. Most facts come for free from the fields Phase 1 already extracts; the language model only reads the chunks that list relations. Every edge carries its evidence: the page, the version and the exact text it was read from, here in the panel. A new version of a page replaces its evidence, and an edge left without evidence is deleted."

**8. Not in the sources (6:30–7:00).**

> When was Akira Toriyama born?

Expected: **Not in the sources**.

**Say:** "None of the crawled pages gives a birth date, so it refuses instead of answering from memory."

**9. A changed page changes the answer (7:00–8:15).**

```
.venv\Scripts\python.exe scripts\demo\answer_update.py
```

**Say** while it runs: "This edits a page on our local test site, from $10 to $19 a month, re-crawls it and asks the same question before and after." When it ends: "Before: $10, citing the Pricing page. The crawl stored a new version, the index job replaced that page's chunks in one transaction, and now the answer is $19, with no chunk of the old version left."

**10. The evaluation (8:15–9:30).** Report sections 13 and 14.

**Say:** "Thirty questions checked by hand against the pages, graded by a different model family, which I checked against my own grades. GraphRAG wins where it should: multi-hop questions go from 38% to 62%, and it refuses far less often. It loses on comparisons between sites, whose figures sit in page text. The first graph run also showed a real limit: the free tier refuses requests over 8,000 tokens, so graph prompts now have a budget, and one example of what that costs is in the failures here. Everything runs on free models, total cost zero, and the database dump restores into an empty PostgreSQL."

## If something goes wrong

- **An answer takes more than a minute or says the service is busy:** the free tier's per-minute limit. Wait 30 seconds and ask again; avoid asking several questions in a row in GraphRAG mode.
- **"No query worker"** on the Ask page: `docker compose up -d query-worker`.
- **The robots don't appear:** the workers are still starting; wait for the Workers card to show 4.
