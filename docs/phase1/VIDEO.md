# Video guide (Phase 1, at most 10 minutes)

The plan for the narrated demo, in two parts of about 4½ minutes each. Say the narration in your own words; it is written out so nothing important is forgotten.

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

## Part 1: the project, one command, a crawl, more workers (0:00–4:30)

**1. Start everything.** The terminal is full screen.

```
docker compose up -d --scale worker=4
```

**Say:** "This is a distributed, fault-tolerant web crawler. It crawls three anime websites, Anime News Network, AniChart and aniSearch, cleans each page into structured documents, keeps every version, and serves them through an API and this web UI. One command starts the database, the cache, the job queue, the API, the UI, a local test site and four workers, each in its own container."

**2. Start a crawl.** Go to http://localhost:9070 and sign in as `admin` / `admin-dev-password`. In the yellow bar at the top of the yard choose **Local test site**, **Full**, and click **Start crawl**. Let it run for 10 seconds.

**Say:** "Each robot is one worker. They wait at the dock, where queued jobs are stacked as parcels, and walk to the building of the site they are fetching. Finished pages line up below. A second crawl of the same site is refused while this one runs."

**3. Add workers while it runs.** Put the terminal on the left and the yard on the right.

```
docker compose up -d --scale worker=6
```

**Say:** "Two more robots join the same crawl, and the Workers card goes from 4 to 6. They share one queue, and Redis keeps each site's rate limit across all of them. Measured on the test site: 396 pages a minute with one worker, 1,083 with four."

**4. The three real sites.** Scroll to **Recent crawls** and point at the finished crawls of the three sites. Then open **Search**:

- `one piece fall 1999`, site **aniSearch**: open **One Piece (1999)**. Pause on the header: the show's cover sits behind the title, with a credit line. Then show the fields: studio, season, rating.
- `fall 1999`, site **AniChart**: open the **Fall 1999** season page. It lists the same show.

Finally, open the avatar menu at the top right and point at the role.

**Say:** "These are the full crawls I ran earlier, with no failed page. They take up to 45 minutes because each site's rate limit is respected. ANN's encyclopedia is static HTML. AniChart is a JavaScript app, so it is rendered in headless Chromium. aniSearch is crawled through its 537-page index. Pages keep their structure: headings, lists and tables. The cover is not downloaded; your browser loads it from the site. A viewer account sees all of this, but not the admin actions."

## Part 2: failures and versioning, in one go (4:30–9:00)

**Screen:** the terminal on the left and the dashboard on the right. Run all five demos with one command:

```
.venv\Scripts\python.exe scripts\demo\run_all.py; .venv\Scripts\python.exe scripts\demo\versions.py
```

Each demo causes one problem on the test site, watches the system recover, and prints PASS. Say a line as each one starts, and cut the waits in editing:

1. **Killed worker:** "A worker is killed mid-page. The job was never acknowledged, so another worker picks it up. The page is stored once, because every write is idempotent."
2. **Timeout:** "This page takes 40 seconds. The fetcher gives up at 30 and retries after a backoff, and the retry succeeds."
3. **429:** "The site answers 429 with Retry-After: 10. The whole site pauses for exactly ten seconds, for every worker."
4. **Always fails:** "Five attempts with growing delays, then the page goes to the dead-letter queue with its error."
5. **Versions:** "Five pages are crawled, one is edited, and an incremental crawl runs. The four unchanged pages answer 304 Not Modified, so only the edited one is fetched and stored as a new version." Point at the `incremental crawl finished` line (1 fetched, 4 unchanged) and the PASS lines.

**Then the UI:**

- **Dashboard → Dead-letter queue:** click **Retry** on the failed page. "An admin can send it again, and the panel follows the job."
- **Search → `pricing` → Pricing → Versions → Version 1:** "Every version is kept, and the old price is shown as removed and the new one as added. Pages that disappear are marked removed, never deleted. The code, the report and a sample export are linked from the README. Thank you."

## After recording

1. Check that it is under 10:00 and the sound is clear.
2. Upload it (YouTube unlisted, or Google Drive with "anyone with the link"). Add the link to the README and the report, then commit and push.
