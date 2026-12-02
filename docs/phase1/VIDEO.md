# Video guide (Phase 1, at most 10 minutes)

The plan for the narrated demo, in two parts, about 9½ minutes in all. Say the narration in your own words; it is written out so nothing important is forgotten.

| The spec asks to show | Where |
| --- | --- |
| the system starting with one command | part 1, step 1 |
| crawls of all three sites | part 1, steps 2 and 4 |
| scaling workers up | part 1, step 3 |
| each failure scenario (killed worker, timeout, 429, always fails) | part 2 |
| an incremental re-crawl with a page's version history | part 2 |
| the UI | throughout |

## Before recording

- **Recorder:** OBS Studio, or Windows' `Win + Alt + R`. Use 1920×1080 with the microphone on, and do a 10-second test take. Set the terminal font to 16 pt or more and the browser zoom to 110–125%. Turn notifications off. Pick light or dark mode once (the sun/moon button) and keep it.
- **Keep the data.** Stop the app only with `docker compose down`, **never** with `-v`. `-v` deletes the crawled pages that part 1 shows.
- **Build once** so the first command is quick: `docker compose up -d --build`, then `docker compose down`.
- **Open** a terminal in the repository folder and a browser tab at http://localhost:9070. The demo scripts need Python 3.11 or newer, so use `.venv\Scripts\python.exe` as written below.
- **Dry run** part 2 once: the command there should end with five PASS lines.

## Part 1: the project, one command, a crawl, more workers (0:00–5:00)

**1. Start everything.** The terminal is full screen.

```
docker compose up -d --scale worker=4
```

**Say:** "This is a distributed, fault-tolerant web crawler. It crawls three anime websites, Anime News Network, AniChart and aniSearch, cleans each page into structured documents, keeps every version, and serves them through an API and this web UI. One command starts every container."

Then introduce the stack, pointing at the `docker compose` output:

**Say:** "The stack, and why:
- **Python**, because fetching, parsing and cleaning HTML is what its libraries do best: httpx, BeautifulSoup and Playwright for JavaScript pages.
- **Celery workers on RabbitMQ**, because RabbitMQ hands a killed worker's job to another worker at once. Each worker is a stateless container, so I can add more at any time.
- **Redis** for the state the workers share: the URLs already seen and each site's rate limit, updated in single atomic steps.
- **PostgreSQL** for pages, versions and links. Its upserts make every write safe to repeat, and its built-in full-text index powers search, with no separate search engine.
- **FastAPI** for the API, which documents itself with OpenAPI.
- **React** for this UI, which uses only that public API.
- **A local test site**, so I can cause failures without stressing anyone's real server."

**2. Start a crawl.** Go to http://localhost:9070 and sign in as `admin` / `admin-dev-password`. In the yellow bar at the top of the yard choose **Local test site**, **Full**, and click **Start crawl**. Go straight on to step 3: this crawl takes only about a minute, and new workers need about 25 seconds to start.

**Say:** "Each robot is one worker. They wait at the dock, where queued jobs are stacked as parcels, and walk to the building of the site they are fetching. Finished pages line up below. A second crawl of the same site is refused while this one runs."

**3. Add workers while it runs.** Put the terminal on the left and the yard on the right, and run this within a few seconds of starting the crawl:

```
docker compose up -d --scale worker=6 --no-deps worker
```

`--no-deps` skips re-checking the database and queue containers, which are already running, so the new workers start sooner. About 25 seconds later two more robots appear and start fetching. Speak over the wait.

**Say:** "Two more robots join the same crawl, and the Workers card goes from 4 to 6. They share one queue, and Redis keeps each site's rate limit across all of them. Measured on the test site: 396 pages a minute with one worker, 1,083 with four."

**4. The three real sites.** Scroll to **Recent crawls** and point at the finished crawls of the three sites. Then open **Search**:

- `one piece fall 1999`, site **aniSearch**: open **One Piece (1999)**. Pause on the header: the show's cover sits behind the title, with a credit line. Then show the fields: studio, season, rating.
- `fall 1999`, site **AniChart**: open the **Fall 1999** season page. It lists the same show.

Finally, open the avatar menu at the top right and point at the role.

**Say:** "These are the full crawls I ran earlier, with no failed page. They take up to 45 minutes because each site's rate limit is respected. ANN's encyclopedia is static HTML. AniChart is a JavaScript app, so it is rendered in headless Chromium. aniSearch is crawled through its 537-page index. Pages keep their structure: headings, lists and tables. The cover is not downloaded; your browser loads it from the site. A viewer account sees all of this, but not the admin actions."

## Part 2: failures and versioning, in one go (5:00–9:30)

### Where and how to run the demos

- **Where:** a terminal (PowerShell) opened in the repository folder, `onRamp-WebScraper`. The stack must be running with at least 4 workers, as in part 1. Put the terminal on the left and the dashboard (http://localhost:9070, signed in as admin) on the right.
- **What they do:** each script causes one problem on the **local test site** (port 9050), never on the real sites. It watches the system recover, prints numbered steps with `ok` checks, and ends with **PASS**. Each script resets the test site itself, so nothing needs preparing.
- **What to watch in the UI:** each demo starts a small crawl of the test site. It appears at the top of **Recent crawls**. Click it to watch it in the yard.
- **All in one go:** this runs all five, one after another, in about 5 minutes:

```
.venv\Scripts\python.exe scripts\demo\run_all.py; .venv\Scripts\python.exe scripts\demo\versions.py
```

`run_all.py` ends with a summary of four `PASS` lines (one per failure), and `versions.py` ends with its own `PASS`. If you would rather pause between demos while recording, run them one at a time with the commands below. They run in the same order.

### 1. A worker killed mid-page

```
.venv\Scripts\python.exe scripts\demo\kill_worker.py
```

- **Terminal:**
  1. A worker is fetching a slow page (`/slow/1`, 15 s).
  2. Its container is killed with `docker kill`.
  3. `worker <container id> took the job over … s after the kill` (8 s in the dry run).
  4. The crawl completes with the page stored once.
  5. The killed worker's heartbeat expires, and the script starts the container again.
- **UI:**
  - In the yard, the robot at the test-site building vanishes, and another robot walks over and finishes the page.
  - The **Workers** card drops by one, then returns when the container restarts.
  - The crawl in **Recent crawls** finishes with 1 page and 0 errors.
- **Say:** "A worker is killed mid-page. RabbitMQ never got an acknowledgement for that job, so it hands it to another worker within seconds. The page is stored once, because every write is idempotent."

### 2. A request that times out

```
.venv\Scripts\python.exe scripts\demo\timeout.py
```

- **Terminal:**
  1. The page `/slow/2` answers after 40 s the first time only.
  2. The worker's log shows the timeout at 30 s and a retry after a backoff.
  3. The crawl completes, and the retry stores the page.
- **UI:** a robot waits at the test-site building for about 30 s, then the page is retried and lands in the finished lane. The crawl ends with 1 page and 0 errors. Cut the wait in editing.
- **Say:** "This page takes 40 seconds. The fetcher gives up at 30 and retries after a backoff, and the retry succeeds."

### 3. 429 Too Many Requests

```
.venv\Scripts\python.exe scripts\demo\rate_limited.py
```

- **Terminal:**
  1. The page `/throttle/3` answers `429` with `Retry-After: 10`.
  2. The log line shows `retry in 10.0s`.
  3. The crawl completes after about 10 s.
- **UI:** the crawl stays running for about ten seconds, then finishes with 1 page.
- **Say:** "The site answers 429 with Retry-After: 10. The retry waits exactly ten seconds, and the whole site is paused for every worker meanwhile, not just this one."

### 4. A page that always fails

```
.venv\Scripts\python.exe scripts\demo\always_fail.py
```

- **Terminal:**
  1. `/broken/4` answers `503` on every attempt: 5 attempts with growing delays.
  2. The dead-letter row is printed with `status: dead`, `last_error: HTTP 503` and the attempt count.
  3. An admin retry is sent from the CLI. It fails again, and the page is back in the queue. It takes about a minute.
- **UI:**
  - Click this crawl in **Recent crawls**. In the yard, the violet **Dead-letter queue** lane shows a robot holding an envelope.
  - Scroll to the **Dead-letter queue** panel. The row shows the URL `/broken/4`, HTTP 503 and the attempt count. Click **Retry**: the row changes to running, then back to dead, because this page always fails.
- **Say:** "Five attempts with growing, randomised delays, then the page moves to the dead-letter queue with its URL, its last error and its attempt count. An admin can send it again, and the panel follows the job."

### 5. Incremental re-crawl and versions

```
.venv\Scripts\python.exe scripts\demo\versions.py
```

The test site has five editable pages. One of them is **Pricing**, a made-up page whose text is *"The basic plan costs $10 per month."* The anime sites have no prices. This page exists only so there is something to edit between two crawls.

- **Terminal:**
  1. The five pages are crawled, and the number of Pricing versions so far is printed.
  2. Pricing is edited to *"The basic plan now costs $19 per month."*
  3. An incremental crawl runs: `incremental crawl finished: …` shows 1 fetched and 4 unchanged.
  4. `Pricing: fetched, now N version(s)`, one more than before, then PASS.
- **UI:**
  - **Recent crawls:** the last crawl shows 1 stored and 4 unchanged.
  - **Search → `pricing`:** open **Pricing**. The current version shows **$19**.
  - In the **Versions** sidebar, click the version just below the current one: it shows **$10**. The first run gives 2 versions. Each later run adds 2 more, because the reset puts $10 back first.
  - To show the "Changed since" box (old sentence removed, new one added), click any older version except Version 1. Version 1 has nothing before it to compare with. A dry run before recording gives you such a version.
  - The Pricing page appears in search only after this script has run once. If you did not see it before, that is why.
- **Say:** "An incremental crawl sends each page's stored ETag back. The four unchanged pages answer 304 Not Modified and nothing is downloaded. Only the edited page is fetched, and it gets a new version. Every version is kept, and pages that disappear are marked removed, never deleted. The code, the report and a sample export are linked from the README. Thank you."

## After recording

1. Check that it is under 10:00 and the sound is clear.
2. Upload it (YouTube unlisted, or Google Drive with "anyone with the link"). Add the link to the README and the report, then commit and push.
