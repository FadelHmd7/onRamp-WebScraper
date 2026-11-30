# Video guide (Phase 1, at most 10 minutes)

A shot-by-shot plan for the narrated demo: what to have on screen, what to do, and what to say. Every item the spec asks to show is covered. The times add up to about 9½ minutes. Say the narration in your own words; it is written out so nothing important is forgotten.

| The spec asks to show | Scene |
| --- | --- |
| the system starting with one command | 1 |
| crawls of all three sites | 3 |
| scaling workers up | 4 |
| each failure scenario (killed worker, timeout, 429, always fails) | 5 |
| an incremental re-crawl with a page's version history | 6 |
| the UI | 2, 3, 5, 6 (throughout) |

## How to record

- **Tool:** OBS Studio, or Windows' own recorder (`Win + Alt + R` records the active window; `Win + G` opens it). Record at 1920×1080 with your microphone on. Do a 10-second test first and play it back to check the sound.
- **Layout:** two windows side by side for scenes 4 and 5 (terminal on the left, the dashboard on the right); otherwise one window, full screen.
- **Readable:** terminal font at 16 pt or more; browser zoom at 110–125%. Close other tabs and turn notifications off.
- **Theme:** pick light or dark with the sun/moon button in the navbar and keep it for the whole video.
- **Takes:** record scene by scene and join them. In scene 5, cut or speed up the waits (the timeout demo waits 30 seconds on purpose). Keep the total under 10:00.

## Before recording

1. **Keep the data.** Stop the app with `docker compose down` and **never** with `-v`: `-v` deletes every crawled page, and scene 3 needs them.
2. **Build once** so scene 1 is quick: `docker compose up -d --build`, then `docker compose down`.
3. **Commands use the project's Python.** The demo scripts need Python 3.11 or newer. If `python --version` shows less, use `.venv\Scripts\python.exe` as written below (after `uv sync`), not `python`.
4. **Terminal** opened in the repository folder. **Browser tabs:** http://localhost:9070 (the UI) and http://localhost:9060/docs (the API).
5. **Real sites take 10 to 45 minutes each**, too long for a video. Show their finished crawls and start one for a few seconds; say that in the narration.
6. **Dry run** scenes 5 and 6 once before recording: `.venv\Scripts\python.exe scripts\demo\run_all.py` should end with four PASS lines.
7. **Reset the test site** right before recording, so scene 6 starts clean: `curl.exe -X POST localhost:9050/_admin/reset`.

## 1. One command (0:00–0:50)

**Screen:** the terminal, full screen.

```
docker compose up -d --scale worker=4
docker compose ps
```

**Say:** "This is a distributed web crawler. Everything starts with one command: PostgreSQL, Redis, RabbitMQ, a migration step that creates the schema and the two users, the API, four workers, the web UI and a local test site. Each is its own container. The workers are stateless: they share only the queue, the database and the cache." Point at the `docker compose ps` list and the four `worker` lines.

## 2. The UI, and a first crawl (0:50–2:20)

**Screen:** http://localhost:9070.

1. **The login page.** Pause two seconds on it. Sign in as `admin` / `admin-dev-password`.
2. **The dashboard, top row.** Point at the four cards: queue length, workers, running crawls, and the three services.
3. **Start a crawl.** In the yellow bar at the top of the yard choose **Local test site**, **Full**, and click **Start crawl**. A confirmation appears, and the note "already being crawled" replaces the button's availability.
4. **The yard.** Let it run 15 seconds.

**Say:** "This is the dashboard, refreshed every three seconds from the API. I start a crawl of our local test site, 630 pages. Each yellow robot is one worker container. They wait at the dock, where the queued jobs are stacked as parcels, and walk to the building of the site they are reading. Below, the crawl's pages line up as they finish. Hovering a robot shows which worker it is and the page it is fetching. Notice the start button: while a site is being crawled, a second crawl of it is refused, by the page and by the API."

5. **A viewer.** Click the avatar at the top right: it shows the role and what it may do. Sign out there, sign in as `viewer` / `viewer-dev-password`. Point out that the start bar and the dead-letter queue are gone. Sign back in as admin.

**Say:** "A viewer sees the same live dashboard but none of the admin actions. The API enforces that too, as I will show at the end."

## 3. The three real sites (2:20–3:50)

**Screen:** the dashboard, scrolled to **Recent crawls**; then Search; then three documents.

1. Point at the finished crawls of **Anime News Network**, **AniChart** and **aniSearch** in the list: pages, errors, time.
2. Start a crawl of **Anime News Network** (incremental) and show a robot standing in the ANN doorway for a few seconds.
3. **Search** → type `one piece tv`, choose site **Anime News Network** → open the first result, **One Piece (TV 1999)**: the Fields (genres, themes, episodes, rating, staff) and, further down, the **releases table**. (Plain `one piece` lists the movies first.) Its header is plain: ANN's own page for this series has no picture.
4. Back to Search → `one piece fall 1999`, site **aniSearch** → the first result, **One Piece (1999)**. Pause on the header: the show's **cover** is blurred behind the title, with the poster and its credit line, *Cover from anisearch.com*. Then the fields: studio, season *Fall 1999*, rating.
5. Back to Search → `fall 1999`, site **AniChart** → the first result, the **Fall 1999** season page: the same show, studio and season.

**Say:** "The theme is anime. Every crawl starts from the same four franchises: Dragon Ball, One Piece, Naruto and Detective Conan. Site A, Anime News Network's encyclopedia, is static HTML. Site B, AniChart, is a JavaScript application: its raw page is an empty shell, so it is rendered in headless Chromium, scrolled to the end to load every card, and allowed to contact only its own data API, not the ad networks. Site C, aniSearch, has an index of 537 pages that the crawler walks page by page. Each site has its own rate limit shared by all workers: one request every two seconds, as ANN's robots.txt asks, one AniChart page every ten seconds, and one aniSearch page a second. So the full crawls take up to 45 minutes: these are the ones I ran earlier, with no failed page. The same show appears on all three sites with matching facts, which is what Phase 2 will combine. Pages keep their structure: headings, lists and tables, not one blob of text. The cover is not downloaded: the crawler only records the image's address from the page it already read, and your browser loads it from the site, with credit. It is kept outside the page's content, so adding it never made a new version."

## 4. Scaling workers (3:50–4:40)

**Screen:** terminal on the left, the dashboard's yard on the right. Start a **Local test site** crawl first (Full), so the robots are busy.

```
docker compose up -d --scale worker=6
```

**Say:** "Workers can be added while a crawl runs." Point at the yard: two more robots appear, and the Workers card goes from 4 to 6. "They share one queue. Redis hands each URL to exactly one worker and keeps each site's rate limit across all of them, so six workers never send a site more requests than one would. Measured on the test site: 396 pages a minute with one worker, 1,083 with four and 1,273 with eight. The speedup flattens because parsing is CPU work and this machine has four CPUs." Optionally show the chart in `docs/phase1/BENCHMARK.md`.

## 5. The four failure scenarios (4:40–7:30)

**Screen:** terminal on the left, dashboard on the right. Each script causes one failure on the test site, watches the system recover, and prints PASS with the evidence.

```
.venv\Scripts\python.exe scripts\demo\kill_worker.py
```

**Say:** "First, I kill a worker container in the middle of a page with docker kill. RabbitMQ never got an acknowledgement for that job, so it hands it to another worker, here within seconds. The page is stored once, not lost and not duplicated, because every write is idempotent." Read out the PASS line.

```
.venv\Scripts\python.exe scripts\demo\timeout.py
```

**Say:** "Second, a page that takes 40 seconds to answer. The fetcher gives up at 30 and retries after a backoff; the second attempt succeeds." (Cut the 30-second wait.)

```
.venv\Scripts\python.exe scripts\demo\rate_limited.py
```

**Say:** "Third, the site answers 429 with Retry-After: 10. The retry waits exactly ten seconds, and the whole site is paused for every worker meanwhile, not just this one."

```
.venv\Scripts\python.exe scripts\demo\always_fail.py
```

**Say:** "Fourth, a page that always fails: five attempts with growing, randomised delays, then it moves to the dead-letter queue with its URL, its last error and its attempt count."

**Screen:** the dashboard → select that crawl under **Watching** → the violet **Dead-letter queue** lane shows a robot holding an envelope. Scroll to the **Dead-letter queue** panel → click **Retry**.

**Say:** "An admin can send it again. The button cannot be pressed twice, and the panel follows the job: running again, then recovered, or back in the queue if it fails again."

## 6. Incremental re-crawl and version history (7:30–8:50)

**Screen:** the terminal, then the UI.

```
.venv\Scripts\python.exe scripts\demo\versions.py
```

The script crawls the test site's five editable pages, changes the price on the Pricing page, runs an incremental crawl, and prints what happened to each page.

**Say:** "Now versioning. This script crawls a few test-site pages, changes one of them, and runs an incremental crawl. An incremental crawl sends each page's stored ETag back: the four unchanged pages answer 304 Not Modified and nothing is downloaded. Only the edited page is fetched, and it gets a new version." Read out the line `incremental crawl finished: fetched 1, unchanged 4` and the PASS.

**Screen:** dashboard → **Recent crawls**: the last crawl shows 1 stored, 4 unchanged. Then Search → `pricing` → open **Pricing** → the **Versions** sidebar → click **Version 1**.

**Say:** "Every version is kept. Here is the older one, and what changed since: the old price removed, the new one added. On the real sites the same thing happened by itself: AniChart's current seasons got a second version an hour later, because their episode countdowns had moved. Pages that disappear are marked removed, never deleted."

## 7. The API, and close (8:50–9:40)

**Screen:** http://localhost:9060/docs.

1. Scroll the list of endpoints.
2. **Authorize** as `viewer` → `GET /search` with `q=naruto` → **Execute**: results with highlighted snippets.
3. `POST /crawls` as the viewer → **403**.
4. `GET /health` without logging in → queue length and active workers.

**Say:** "Everything the UI does goes through this API, documented with OpenAPI. Every route needs a login except the health check, and roles are enforced: a viewer can search, but cannot start a crawl. Search uses a PostgreSQL full-text index, not a LIKE query. The code, the report with the architecture and the benchmark, and a sample export of 120 documents per site are linked from the README. Thank you."

## After recording

1. Check the length (under 10:00) and that the sound is clear on every scene.
2. Upload it (YouTube unlisted, or Google Drive with "anyone with the link") and add the link to the README's Documents section and to the report, then commit and push.
