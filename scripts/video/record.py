"""Record the demo video's scenes, as written in docs/phase2/VIDEO.md.

    .venv\\Scripts\\python.exe scripts/video/record.py            # every segment
    .venv\\Scripts\\python.exe scripts/video/record.py s04 s05    # some of them again
    uv run --no-project --with imageio-ffmpeg python scripts/video/assemble.py

Needs the stack running (``docker compose up -d``), a Groq key in ``.env`` and
Playwright's Chromium. Everything on screen is real: the pages are the running
app, the answers come from the model while recording, and the terminal panel
shows the output of the commands as they run. The narration is shown as
captions, timed for a voice-over (``lib.WORDS_PER_SECOND``); waits for the
model are cut, and the re-crawl in scene 9 is played eight times faster.

Each segment is one browser tab and can be recorded again on its own.
"""

import asyncio
import json
import re
import sys
from pathlib import Path

import lib
from lib import PYTHON, ROOT, UI, Segment, log, quiet, run_command
from playwright.async_api import BrowserContext, Locator, Page, async_playwright

DOCS = ROOT / "docs" / "phase2"
MARKED = "https://cdn.jsdelivr.net/npm/marked@15.0.12/marked.min.js"
MERMAID = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"
ANSWER_TIMEOUT = 240_000

VIEWER = """<!doctype html><html><head><meta charset="utf-8"><base href="{base}">
<style>
html {{ background: #e9edf3; scroll-behavior: smooth; }}
body {{ margin: 0; font: 16.5px/1.55 "Segoe UI", system-ui, sans-serif; color: #1c2430; }}
article {{ max-width: 1180px; margin: 26px auto; background: #fff; padding: 34px 58px 60px;
  border-radius: 14px; box-shadow: 0 10px 40px -18px rgba(24,32,60,.35); }}
h1 {{ font-size: 30px; margin: 0 0 10px; }}
h2 {{ font-size: 23px; margin: 34px 0 10px; border-bottom: 1px solid #d6dbe2; padding-bottom: 6px; }}
h3 {{ font-size: 18px; margin: 22px 0 6px; }}
table {{ border-collapse: collapse; width: 100%; margin: 12px 0; font-size: 15px; }}
th, td {{ border: 1px solid #d6dbe2; padding: 6px 10px; text-align: left; vertical-align: top; }}
th {{ background: #f1f3f6; }}
code {{ font: 14px Consolas, monospace; background: #f1f3f6; padding: 1px 4px; border-radius: 4px; }}
pre {{ background: #10162e; color: #e6ebff; padding: 14px 18px; border-radius: 10px; overflow: hidden; }}
pre code {{ background: none; color: inherit; font-size: 14.5px; white-space: pre-wrap; }}
a {{ color: #2457c5; text-decoration: none; }}
img {{ max-width: 70%; display: block; margin: 10px auto; }}
.mermaid {{ text-align: center; margin: 14px 0; }}
.mermaid svg {{ max-width: 100%; max-height: 600px; height: auto; }}
</style></head><body><article id="doc"></article>
<script src="{marked}"></script><script src="{mermaid}"></script>
<script>
  document.getElementById("doc").innerHTML = marked.parse({markdown});
  for (const code of document.querySelectorAll("code.language-mermaid")) {{
    const div = document.createElement("div");
    div.className = "mermaid";
    div.textContent = code.textContent;
    code.parentElement.replaceWith(div);
  }}
  mermaid.initialize({{ startOnLoad: false, theme: "neutral" }});
  mermaid.run().then(() => {{ document.body.dataset.ready = "yes"; }},
                     () => {{ document.body.dataset.ready = "error"; }});
</script></body></html>"""


def viewer(name: str, markdown: str, base: Path) -> str:
    """Write a page that shows ``markdown`` (our own document) and return its URL."""
    lib.OUT.mkdir(exist_ok=True)
    path = lib.OUT / f"_view_{name}.html"
    path.write_text(
        VIEWER.format(base=base.as_uri() + "/", marked=MARKED, mermaid=MERMAID,
                      markdown=json.dumps(markdown)),
        encoding="utf-8",
    )  # fmt: skip
    return path.as_uri()


async def open_viewer(page: Page, url: str) -> None:
    await page.goto(url)
    await page.wait_for_function("document.body.dataset.ready", timeout=120_000)
    await page.wait_for_timeout(500)


async def new_segment(context: BrowserContext, name: str) -> Segment:
    page = await context.new_page()
    return Segment(name, context, page)


async def worker_count() -> int:
    out = await quiet(["docker", "compose", "ps", "-q", "worker"])
    return len([line for line in out.splitlines() if line.strip()])


async def scale_workers(n: int) -> None:
    if await worker_count() != n:
        log(f"scaling workers to {n} (off camera)")
        await quiet(["docker", "compose", "up", "-d", "--scale", f"worker={n}", "--no-deps",
                     "worker"])  # fmt: skip


async def no_crawl_running(timeout: float = 600) -> None:
    """Wait, off camera, until no crawl is queued or running."""
    query = "SELECT count(*) FROM crawls WHERE status IN ('queued', 'running')"
    for _ in range(int(timeout / 3)):
        out = await quiet(["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "scraper",
                           "-tA", "-c", query])  # fmt: skip
        if out.strip().splitlines()[-1].strip() == "0":
            return
        await asyncio.sleep(3)
    raise RuntimeError("a crawl is still running")


async def wait_bots(page: Page, n: int, timeout: float = 120_000) -> None:
    await page.wait_for_function(
        "(n) => document.querySelectorAll('.bot.worker').length >= n", arg=n, timeout=timeout
    )


async def ask(seg: Segment, question: str, *, delay: int = 24) -> None:
    """Type a question in the Ask box and send it."""
    box = seg.page.get_by_label("Question")
    await seg.type(box, question, delay=delay)
    await seg.hold(0.35)
    await seg.click(seg.page.get_by_role("button", name="Ask", exact=True), scroll=False)


async def wait_answer(seg: Segment, turn: Locator, *, cut: bool = True, keep: float = 1.4) -> None:
    """Wait for the turn's answer; the wait is cut from the video after ``keep`` seconds."""
    done = turn.locator(".bot-answer, .bot-error")
    try:
        await done.first.wait_for(timeout=keep * 1000)
    except Exception:  # not there yet: cut the rest of the wait
        if cut:
            seg.speed(0)
        await done.first.wait_for(timeout=ANSWER_TIMEOUT)
        if cut:
            await seg.hold(0.3)
            seg.speed(1)
    if await turn.locator(".bot-error").count():
        raise RuntimeError(
            "the model did not answer: " + await turn.locator(".bot-error").inner_text()
        )
    await seg.hold(0.9)  # the answer's own entrance


def step(turn: Locator, title: str) -> Locator:
    return turn.locator(".pipeline-replay .pipe-step", has_text=title)


# ---------------------------------------------------------------- scenes 1 to 3


async def s01(context: BrowserContext) -> None:
    await scale_workers(4)
    seg = await new_segment(context, "s01")
    page = seg.page
    await lib.login(page)
    await wait_bots(page, 4)
    await page.wait_for_timeout(2500)
    yard = page.locator(".yard-scene")

    await seg.start("1 · What it is")
    await seg.hold(0.8)

    async def sites() -> None:
        await seg.hold(2.0)
        await seg.highlight(yard.locator(".buildings"), "one building per website", ring=True)

    await seg.say(
        "This is a distributed web crawler for three anime websites, Anime News Network, "
        "AniChart and aniSearch, that also answers questions about what it crawled, with citations.",
        during=sites(),
    )

    async def phase1() -> None:
        await seg.highlight(yard.locator(".bot.worker"), "stateless workers", ring=True,
                            scroll=False)  # fmt: skip
        await seg.hold(3.2)
        await seg.highlight(page.get_by_text("All systems up"), "queue, Redis and PostgreSQL: up",
                            ring=True, scroll=False)  # fmt: skip

    await seg.say(
        "Phase 1 is the crawler: stateless workers on a RabbitMQ queue, Redis for the shared "
        "state, PostgreSQL for every version of every page.",
        during=phase1(),
    )

    async def phase2() -> None:
        nav = page.get_by_role("navigation").first
        await seg.highlight(
            [nav.get_by_role("link", name="Ask"), nav.get_by_role("link", name="Graph")],
            "Phase 2: questions and the knowledge graph", ring=True, scroll=False,
        )  # fmt: skip

    await seg.say(
        "Phase 2 adds retrieval and a knowledge graph on top of the same database.",
        during=phase2(),
    )
    await seg.clear()
    await seg.stop()
    await page.close()


async def s02(context: BrowserContext) -> None:
    await scale_workers(4)
    seg = await new_segment(context, "s02")
    page = seg.page
    await lib.login(page)
    await wait_bots(page, 4)
    await page.wait_for_timeout(2500)
    yard = page.locator(".yard-scene")
    start = page.locator(".yard-start")

    await seg.start("2 · Scaling mid-crawl")
    await seg.hold(0.6)
    bots = await page.locator(".bot.worker").count()
    await seg.say(
        "Each robot is a worker container, walking to the page it is fetching.",
        during=seg.highlight(yard, f"{bots} workers", ring=True),
    )
    await seg.highlight(start, "start a crawl of our local test site", ring=True)
    site = start.locator("select").first
    await seg.point(site)
    await site.select_option("testsite")
    await seg.hold(0.6)
    await seg.click(start.get_by_role("button", name="Start crawl"), scroll=False)
    await seg.hold(0.5)
    await seg.clear()
    await seg.scroll_top(yard)
    await seg.highlight(yard, "the crawl is running", ring=True, scroll=False)

    command = "docker compose up -d --scale worker=6 --no-deps worker"
    scaling: asyncio.Task[int] | None = None

    async def add_workers() -> None:
        nonlocal scaling
        await seg.term_open("Windows PowerShell")
        await seg.term_type(command)
        scaling = asyncio.create_task(run_command(seg, command.split()))

    await seg.say(
        "I'm adding two more workers to the crawl that is already running.", during=add_workers()
    )
    await seg.say(
        "They take jobs from the same queue and share one rate limit per site, so six workers "
        "together never go faster than the site allows."
    )
    await seg.say("On this site: 396 pages a minute with one worker, 1,083 with four.")
    await seg.say(
        "The rate limit is a token bucket in Redis, run as one Lua script, so two workers can "
        "never both read 'one token left' and both take it: the race the backend session warned about.",
        tag="LESSON · BACKEND ENGINEERING",
    )
    # The new robots walk in about 25 s after the command: any wait left is cut.
    seg.speed(0)
    assert scaling is not None
    await scaling
    await wait_bots(page, bots + 2)
    seg.speed(1)
    await seg.term_close()
    await seg.highlight(yard, f"{bots + 2} workers on the same queue", ring=True, scroll=False)
    await seg.hold(4.0)
    await seg.clear()
    await seg.stop()
    await page.close()
    # Let the crawl finish before the next scene, and go back to 4 workers.
    await no_crawl_running()
    await scale_workers(4)


async def s03(context: BrowserContext) -> None:
    await scale_workers(4)
    seg = await new_segment(context, "s03")
    page = seg.page
    await lib.login(page)
    await wait_bots(page, 4)
    await page.wait_for_timeout(2500)
    yard = page.locator(".yard-scene")
    killed, taken = asyncio.Event(), asyncio.Event()

    async def on_line(text: str) -> str:
        if "killed its container" in text:
            killed.set()
            return "hot"
        if "took" in text or "finished" in text or "stored" in text:
            taken.set()
            return "hot"
        return ""

    await seg.start("3 · A worker killed mid-page")
    await seg.hold(0.5)
    bots = await page.locator(".bot.worker").count()
    await seg.scroll_top(yard)
    await seg.highlight(yard, f"{bots} workers", ring=True, scroll=False)
    await seg.term_open("Windows PowerShell")
    await seg.term_type(r".venv\Scripts\python.exe scripts\demo\kill_worker.py")
    demo = asyncio.create_task(
        run_command(seg, [PYTHON, "-u", "scripts/demo/kill_worker.py"], on_line=on_line)
    )
    await seg.say(
        "This kills the container that is fetching a slow page, in the middle of the fetch. "
        "Docker restarts it on its own."
    )
    seg.speed(0)  # the script waits for a worker to take the 15-second page
    await killed.wait()
    seg.speed(1)
    await seg.hold(0.4)
    await seg.highlight(yard, "one worker was killed mid-fetch", ring=True, scroll=False)
    await seg.say(
        "A job is acknowledged only after it finishes, so RabbitMQ gives it to another worker;",
        tag="LESSON · AUTH AND QUEUING",
    )
    await seg.say(
        "and because a job can run twice, every write is idempotent, keyed on a natural unique "
        "key. The page is stored exactly once.",
        tag="LESSON · AUTH AND QUEUING",
    )
    seg.speed(0)  # another worker finishes the page 5 to 12 s later
    code = await demo
    seg.speed(1)
    await seg.clear()
    await seg.hold(4.5)  # the script's own verdict: ok lines and PASS
    await seg.stop()
    await page.close()
    if code != 0:
        raise RuntimeError("kill_worker.py did not pass")
    await scale_workers(4)


# ---------------------------------------------------------------- scenes 4 to 8


async def open_ask(context: BrowserContext, name: str) -> Segment:
    seg = await new_segment(context, name)
    await lib.login(seg.page)
    await seg.page.goto(UI + "/ask")
    await seg.page.get_by_role("heading", name="What would you like to know?").wait_for()
    await seg.page.wait_for_timeout(1200)
    return seg


async def s04(context: BrowserContext) -> None:
    seg = await open_ask(context, "s04")
    page = seg.page
    await seg.start("4 · RAG, step by step")
    await seg.hold(0.8)
    await seg.highlight(page.locator(".suggestions"), "starting questions, one per kind", ring=True)
    await seg.hold(2.0)
    await seg.clear()
    await seg.click(page.get_by_role("button", name="One fact"))
    turn = page.locator(".turn").first

    async def route() -> None:
        await wait_answer(seg, turn, cut=False, keep=ANSWER_TIMEOUT / 1000)
        await seg.highlight(turn.locator(".pipeline-replay .route-card"),
                            "the backend chooses the way")  # fmt: skip

    await seg.say(
        "First, a small model reads the question and chooses: plain RAG for a single fact like "
        "this one.",
        during=route(),
    )
    await seg.highlight(turn.locator(".pipeline-replay .pipeline"), "every step, as the worker ran it",
                        ring=True, block="start")  # fmt: skip
    await seg.say(
        "RAG means the model does not answer from memory. We first retrieve the passages of our "
        "own pages that answer the question,"
    )
    await seg.say(
        "and give the model only those, numbered, with the rule: use only these, and cite them."
    )

    await seg.highlight(step(turn, "Embed the question"), "1 · embed")
    await seg.say(
        "An embedding turns text into 384 numbers that capture its meaning, so texts that mean "
        "the same thing get numbers that are close."
    )
    await seg.say("The model runs locally, on the CPU, for free.")
    await seg.highlight(step(turn, "Search two ways"), "2 · search")
    await seg.say(
        "Every page was cut into chunks of about 200 tokens. One vector for a whole page would "
        "blur everything it says, and the embedding model reads only 512 tokens."
    )
    await seg.say(
        "Our cuts follow the page: a chunk never crosses a section, a table row or a show's "
        "card is never cut,"
    )
    await seg.say(
        "and neighbouring chunks overlap by 30 tokens so a sentence on the edge is whole in one "
        "of them."
    )
    await seg.highlight(turn.locator(".pipeline-replay .fig-lanes"), "keywords · meaning")
    await seg.say(
        "Now two searches run: keywords find exact names, vectors find the same meaning in "
        "other words."
    )
    await seg.highlight(step(turn, "Fuse the two rankings"), "3 · fuse")
    await seg.say(
        "Reciprocal Rank Fusion merges the two lists by rank, so a chunk found by both rises to "
        "the top."
    )
    await seg.highlight(
        [step(turn, "The model answers"), step(turn, "Check every citation")],
        "4 · answer and check",
    )
    await seg.say(
        "The model answers with numbered citations, and the server removes any citation of a "
        "chunk it was not given."
    )
    answer = turn.locator(".bot-answer")
    await seg.highlight(answer, "the answer, with its citation")
    await seg.hold(2.2)
    await seg.clear()
    await seg.click(turn.locator("a.cite").first)
    await seg.hold(0.7)
    card = turn.locator(".source-card").first
    await seg.highlight(card, "source 1: the page, our copy, the passage", ring=True)
    await seg.point(card.locator(".snippet"))

    async def our_copy() -> None:
        await seg.hold(2.4)
        await seg.clear()
        await seg.click(card.get_by_role("link", name="Our copy"))
        await page.wait_for_url(re.compile(r"/documents/\d+"))
        await seg.hold(1.2)
        await seg.highlight(page.locator("h1").first, "our stored copy of the page", ring=True)

    await seg.say(
        "Hybrid search fused with RRF, k = 60; the same embedding model for the pages and the "
        "question; chunks with overlap on natural boundaries;",
        tag="LESSON · RAG ENGINEERING",
        during=our_copy(),
    )

    async def back() -> None:
        await seg.hold(2.0)
        await seg.clear()
        await page.go_back()
        await seg.hold(1.0)

    await seg.say(
        "and a grounding rule with a way to say 'I don't know': each is a point of the RAG "
        "session's checklist.",
        tag="LESSON · RAG ENGINEERING",
        during=back(),
    )
    await seg.stop()
    await page.close()


async def s05(context: BrowserContext) -> None:
    seg = await open_ask(context, "s05")
    page = seg.page
    await seg.start("5 · Two sites")
    await seg.hold(0.5)
    await ask(seg, "Compare One Piece's rating on ANN and aniSearch.")
    turn = page.locator(".turn").first
    await wait_answer(seg, turn)
    await seg.highlight(turn.locator(".bot-answer"), "each site's value, each with its citation")
    await seg.say(
        "The sites disagree and use different scales, so the answer gives each site's value "
        "with its own citation."
    )
    await seg.highlight(turn.locator(".citations"), "one source per site", block="end")
    await seg.say(
        "Retrieval keeps at most half of the sources from one site, so that a comparison is "
        "possible at all."
    )
    await seg.clear()
    await seg.stop()
    await page.close()


QUESTION_HOPS = "Who was the series director of the series Dragon Ball GT is a sequel to?"


async def hop_counts(page: Page) -> list[int]:
    """Facts found at each hop of the last answer's walk, from the page's own thread."""
    return await page.evaluate(
        """() => {
          const turns = JSON.parse(sessionStorage.getItem("onramp.ask.thread") || "[]");
          const trace = turns.at(-1)?.answer?.trace ?? [];
          const walk = trace.find((s) => s.step === "walk");
          return (walk?.detail?.hops ?? []).map((h) => h.edges);
        }"""
    )


async def s06(context: BrowserContext) -> None:
    seg = await open_ask(context, "s06")
    page = seg.page
    site = page.get_by_label("Site")
    await seg.start("6 · GraphRAG and hops")
    await seg.hold(0.5)
    await seg.point(site)
    await site.select_option("ann")
    await seg.highlight([site, page.locator("#mode-note")], "one site: always plain RAG", ring=True)
    await seg.hold(1.8)
    await seg.clear()
    await ask(seg, QUESTION_HOPS)
    first = page.locator(".turn").nth(0)
    await wait_answer(seg, first)
    await seg.highlight(first.locator(".bot-answer"), "plain RAG cannot name the director")
    await seg.say(
        "Plain RAG fails here, and the GraphRAG session explains why: the answer is on Dragon "
        "Ball Z's staff list, and that page has no word in common with the question."
    )
    await seg.say(
        "No chunk size and no bigger top-k fixes that; the link between the two pages is missing."
    )
    await seg.clear()
    await seg.point(site)
    await site.select_option("")
    await seg.highlight(site, "every site: the backend chooses", ring=True)
    await seg.hold(1.2)
    await seg.clear()
    await ask(seg, QUESTION_HOPS, delay=12)
    second = page.locator(".turn").nth(1)
    await seg.say(
        "A knowledge graph is two tables: nodes, the things (shows, people, studios), and edges, "
        "how they are related:"
    )
    await seg.say(
        "Dragon Ball GT is a sequel of Dragon Ball Z; Daisuke Nishio was series director of "
        "Dragon Ball Z."
    )
    await wait_answer(seg, second, keep=0.2)
    await seg.highlight(second.locator(".pipeline-replay .route-card"),
                        "the router chose GraphRAG, and says why")  # fmt: skip
    await seg.hold(3.0)
    await seg.highlight(step(second, "Find the entities"), "1 · entities")
    await seg.say("It finds the question's entity, Dragon Ball GT, by its names.")
    await seg.clear()
    await seg.click(second.get_by_role("button", name="Replay"))  # draws the walk again
    await seg.hold(0.4)
    walk = step(second, "Walk the graph")
    await seg.highlight(walk, "2 · the walk, hop by hop")
    hops = await hop_counts(page)
    counts = f"here {hops[0]} then {hops[1]}" if len(hops) >= 2 else "at every hop"
    await seg.say(
        "A hop is one step along an edge. One hop from Dragon Ball GT reaches what it is directly "
        "linked to: Dragon Ball and Dragon Ball Z, and its own staff, the inner ring."
    )
    await seg.say(
        "Two hops reach their neighbours, the outer ring: among them Daisuke Nishio, the series "
        "director of the show it continues."
    )
    await seg.say(
        f"Three hops would go on to his other works; each hop multiplies the facts, {counts}, so "
        "two is the default and three the maximum."
    )
    await seg.say(
        "The walk never goes through a hub like a studio or a genre, which thousands of shows "
        "share."
    )
    await seg.highlight(step(second, "Write the facts as TOON"), "3 · facts as a TOON table")
    await seg.say(
        "The facts go to the model as a compact table, a quarter fewer tokens than sentences, so "
        "more facts fit in the free tier's budget."
    )
    await seg.highlight(second.locator(".bot-answer"), "the answer, two hops away", block="center")
    await seg.say(
        "The session said: keep the graph as a nodes table and an edges table in an ordinary "
        "database, and either run both retrievals or put a router first.",
        tag="LESSON · GRAPHRAG",
    )
    await seg.highlight(second.locator(".citations"), "cited to the pages the facts came from",
                        block="center")  # fmt: skip
    await seg.say(
        "I did both: graph facts plus hybrid search in one prompt, and a small model routing "
        "each question.",
        tag="LESSON · GRAPHRAG",
    )
    await seg.say(
        "On our 30 test questions, multi-hop answers went from 38% to 62%.",
        tag="LESSON · GRAPHRAG",
    )
    await seg.clear()

    # The answer's own link opens the graph view (scene 7, segment s07).
    facts = second.locator("details.subgraph")
    await seg.click(facts.locator("summary"))
    await seg.hold(0.6)
    await seg.click(facts.get_by_role("link", name=re.compile("Open .* in the graph")))
    await page.locator(".graph-box canvas").first.wait_for(timeout=60_000)
    await seg.hold(2.2)
    (lib.OUT / "_graph_url.txt").write_text(page.url, encoding="utf-8")
    await seg.stop()
    await page.close()


SPOTS = """() => {
  const el = [...document.querySelectorAll(".graph-box *")].find((e) => e._cyreg);
  const cy = el._cyreg.cy, box = el.getBoundingClientRect();
  const centre = cy.nodes(".center")[0];
  const edge = centre.connectedEdges().filter((e) => {
    const other = e.source().id() === centre.id() ? e.target() : e.source();
    return other.data("label") === "Dragon Ball Z" && /sequel/i.test(e.data("label"));
  })[0];
  if (!edge) return null;
  const other = edge.source().id() === centre.id() ? edge.target() : edge.source();
  const mid = edge.renderedMidpoint(), at = other.renderedPosition();
  return { edge: [box.x + mid.x, box.y + mid.y], node: [box.x + at.x, box.y + at.y] };
}"""

# What a viewer does with the mouse wheel: zoom in on the two works and their link.
ZOOM = """() => {
  const el = [...document.querySelectorAll(".graph-box *")].find((e) => e._cyreg);
  const cy = el._cyreg.cy, centre = cy.nodes(".center")[0];
  const other = centre.neighborhood("node").filter((n) => n.data("label") === "Dragon Ball Z");
  cy.animate({ fit: { eles: centre.union(other), padding: 48 } }, { duration: 1100 });
}"""


async def s07(context: BrowserContext) -> None:
    """Scene 7: the graph view the GraphRAG answer links to (s06 saved its address)."""
    seg = await new_segment(context, "s07")
    page = seg.page
    await lib.login(page)
    await page.goto((lib.OUT / "_graph_url.txt").read_text(encoding="utf-8").strip())
    await page.locator(".graph-box canvas").first.wait_for(timeout=60_000)
    await page.wait_for_timeout(2500)
    graph = page.locator(".graph-box")
    panel = page.locator(".edge-panel")

    await seg.start("7 · The graph view")
    await seg.hold(0.6)
    await seg.scroll_top(graph, 96)

    async def types() -> None:
        await seg.highlight(page.locator(".legend"), "six node types", ring=True, scroll=False)
        await seg.hold(3.2)
        await seg.clear()
        await page.evaluate(ZOOM)
        await seg.hold(1.5)

    await seg.say(
        "Six node types, defined before any extraction. Most facts come for free from the fields "
        "Phase 1 already extracts by CSS selector;",
        during=types(),
    )
    spots = await page.evaluate(SPOTS)
    if spots is None:
        raise RuntimeError("the sequel edge to Dragon Ball Z is not in the graph view")

    async def open_edge() -> None:
        await seg.click_at(*spots["edge"])
        await panel.wait_for(timeout=30_000)
        await seg.hold(0.8)
        await seg.highlight(panel, "the edge's evidence: page and exact text", ring=True,
                            scroll=False)  # fmt: skip

    await seg.say(
        "the language model only reads the chunks that list relations, and a fact is kept only "
        "if its quote is really in the chunk.",
        during=open_edge(),
    )
    await seg.say(
        "Store the source on every edge, so an answer can be traced back: here is the page, the "
        "version and the exact text.",
        tag="LESSON · GRAPHRAG",
    )

    async def recentre() -> None:
        await seg.clear()
        await page.keyboard.press("Escape")
        await seg.hold(0.7)
        again = await page.evaluate(SPOTS)
        before = page.url
        await seg.click_at(*again["node"])
        await page.wait_for_function("(u) => location.href !== u", arg=before, timeout=30_000)
        await seg.hold(2.0)
        names = page.locator(".aliases")
        if await names.count():
            await seg.highlight(names, "one node, all its names", ring=True)

    await seg.say(
        "And merge names carefully: 'DBZ' and 'Dragon Ball Z' are one node, but a film and a TV "
        "series of the same name stay two, because a wrong merge gives confident wrong answers.",
        tag="LESSON · GRAPHRAG",
        during=recentre(),
    )
    await seg.clear()
    await seg.stop()
    await page.close()


async def s08(context: BrowserContext) -> None:
    seg = await open_ask(context, "s08")
    page = seg.page
    await seg.start("8 · Not in the pages")
    await seg.hold(0.5)
    await ask(seg, "When was Akira Toriyama born?")
    turn = page.locator(".turn").first
    await wait_answer(seg, turn)
    await seg.highlight(turn.locator(".bot-answer"), "refused: not in the sources")
    await seg.say(
        "None of the crawled pages gives a birth date, so it says so instead of answering from "
        "the model's memory: a grounded answer, even if the model happens to know the date."
    )
    await seg.clear()
    await seg.stop()
    await page.close()


async def s08b(context: BrowserContext) -> None:
    seg = await open_ask(context, "s08b")
    page = seg.page
    await seg.start("8 · Off topic, big picture, follow-up")
    await seg.hold(0.5)

    await ask(seg, "What is the capital of France?")
    turn = page.locator(".turn").nth(0)
    await wait_answer(seg, turn)
    chip = turn.locator(".pipeline-replay .threshold .chip").first
    numbers = re.findall(r"\d\.\d\d", await chip.inner_text())
    closest, threshold = [*numbers, "0.58", "0.60"][:2]
    await seg.highlight(turn.locator(".pipeline-replay .threshold"), "the distance threshold")
    await seg.say(
        f"A question about something else is stopped before the model: the closest passage "
        f"scores {closest}, under the threshold of {threshold}, so no tokens are spent."
    )
    await seg.clear()

    await ask(seg, "Besides the four main franchises, what other groups of anime does the "
                   "collection cover?", delay=14)  # fmt: skip
    turn = page.locator(".turn").nth(1)
    await wait_answer(seg, turn)
    await seg.highlight(
        turn.locator(".pipeline-replay .route-card"), "the router chose global search"
    )
    await seg.say(
        "For a big-picture question the router picks global search: the graph is grouped into "
        "communities, each with a short report,",
    )
    await seg.highlight(turn.locator(".bot-answer"), "one community report per group",
                        block="center")  # fmt: skip
    await seg.say("and the answer cites one report per group.")
    await seg.clear()

    await ask(seg, "When did Dragon Ball Z first air?")
    turn = page.locator(".turn").nth(2)
    await wait_answer(seg, turn)
    await seg.show(turn.locator(".bot-answer"))
    await seg.hold(1.6)
    await ask(seg, "Who directed it?")
    turn = page.locator(".turn").nth(3)
    await wait_answer(seg, turn)
    await seg.highlight(turn.locator(".pipeline-replay .route-read-as"),
                        "the follow-up, read with the conversation")  # fmt: skip
    await seg.say(
        "And a follow-up is read with the conversation: 'Who directed it?' is searched as 'Who "
        "directed Dragon Ball Z?'"
    )
    await seg.highlight(turn.locator(".bot-answer"), "answered for Dragon Ball Z", block="center")
    await seg.say(
        "Always apply a distance threshold, and rewrite a follow-up with a small model before "
        "retrieval.",
        tag="LESSON · RAG ENGINEERING",
    )
    await seg.clear()
    await seg.stop()
    await page.close()


# ---------------------------------------------------------------- scenes 9 to 11


async def s09(context: BrowserContext) -> None:
    seg = await new_segment(context, "s09")
    page = seg.page
    await page.set_content(
        "<body style='margin:0;height:100vh;background:#1b2550'></body>", wait_until="load"
    )
    before, after = asyncio.Event(), asyncio.Event()

    async def on_line(text: str) -> str:
        if "] before:" in text:
            seg.speed(1)  # the first answer plays at normal speed
            before.set()
            return "hot"
        if "] after:" in text:
            seg.speed(1)
            after.set()
            return "hot"
        if "cites" in text or "edited the Pricing page" in text or "chunks left" in text:
            return "hot"
        return ""

    await seg.start("9 · A changed page changes the answer")
    await seg.term_open("Windows PowerShell", full=True)
    await seg.term_type(r".venv\Scripts\python.exe scripts\demo\answer_update.py")
    demo = asyncio.create_task(
        run_command(seg, [PYTHON, "-u", "scripts/demo/answer_update.py"], on_line=on_line)
    )
    await seg.say(
        "This edits a page on our test site, from $10 to $19 a month, re-crawls it and asks the "
        "same question before and after."
    )
    if not before.is_set():
        seg.speed(8)  # the first crawl and index
    await before.wait()
    await seg.hold(4.0)
    seg.speed(8)  # the edit, the re-crawl and the re-index
    await after.wait()
    code = await demo
    await seg.hold(1.2)
    await seg.say(
        "Before: $10, citing the Pricing page. The crawl stored a new version, the index job "
        "replaced that page's chunks in one transaction,"
    )
    await seg.say("and now the answer is $19, with no chunk of the old version left.")
    await seg.hold(0.6)
    await seg.stop()
    await page.close()
    if code != 0:
        raise RuntimeError("answer_update.py did not pass")


async def s10(context: BrowserContext) -> None:
    seg = await new_segment(context, "s10")
    page = seg.page
    report = (DOCS / "REPORT.md").read_text(encoding="utf-8")
    await open_viewer(page, viewer("report", report, DOCS))

    def table_after(heading: str) -> Locator:
        return page.locator(f"xpath=//h2[contains(., '{heading}')]/following-sibling::table[1]")

    scores = table_after("9. Evaluation")
    routing = table_after("4. Choosing the way")
    await scores.evaluate("(e) => e.scrollIntoView({ block: 'center' })")
    await page.wait_for_timeout(600)
    await seg.start("10 · Evaluation, and what was measured")
    await seg.hold(0.5)
    await seg.say(
        "Thirty questions checked against the pages, graded by a model from another family. "
        "Every claim here was measured, not assumed:",
        during=seg.highlight(scores, "30 questions, by category", ring=True),
    )

    async def wins() -> None:
        await seg.highlight(scores.locator("tr", has_text="Multi-hop"), "GraphRAG wins: 38% → 62%",
                            scroll=False)  # fmt: skip
        await seg.hold(2.4)
        await seg.highlight(scores.locator("tr", has_text="Multi-source"),
                            "RAG wins: 58% against 42%", scroll=False)  # fmt: skip
        await seg.hold(2.2)
        await seg.clear()
        await seg.highlight(
            routing.locator("tr", has_text="Auto"), "the router: as good as GraphRAG"
        )

    await seg.say(
        "GraphRAG wins multi-hop and loses comparisons between sites, so the router sends three "
        "questions in four to plain RAG and scores as well as GraphRAG.",
        during=wins(),
    )
    neo4j = page.locator("li", has_text="A graph database at scale").first
    await seg.clear()
    await seg.say(
        "I also ran Neo4j in Docker with the whole graph: the same facts, about eight times "
        "slower at this size, so the graph stays in PostgreSQL.",
        during=seg.highlight(
            neo4j.locator("p").first, "measured, then kept as a suggestion", ring=True
        ),
    )
    cost = page.locator("p", has_text="Cost: $0.").first
    await seg.clear()
    await seg.say(
        "Everything runs on free models, total cost zero.",
        during=seg.highlight(cost, "cost: $0", ring=True),
    )
    tests = page.locator("table").first.locator("tr", has_text="Tests")
    await seg.clear()
    await seg.say(
        "Retrieval is tested like unit tests, with the expected page in the top five; "
        "integration tests run on a real PostgreSQL, never a mock;",
        tag="LESSON · QUALITY ENGINEERING",
        during=seg.highlight(tests, "all in CI", ring=True),
    )
    await seg.say(
        "and a new test is first broken on purpose, to prove it can fail.",
        tag="LESSON · QUALITY ENGINEERING",
    )
    await seg.clear()
    await seg.stop()
    await page.close()


async def s11(context: BrowserContext) -> None:
    seg = await open_ask(context, "s11")
    page = seg.page
    await seg.start("11 · Try it yourself")
    await seg.hold(0.6)

    async def tour() -> None:
        await seg.highlight(page.locator(".suggestions"), "pick a question, or type your own",
                            ring=True)  # fmt: skip
        await seg.hold(4.0)
        await seg.highlight(page.locator(".composer-box"), "anything about the four franchises",
                            ring=True)  # fmt: skip

    await seg.say(
        "Everything is in one docker compose up. Restore the database dump and you have every "
        "page, chunk and graph fact; then ask it anything about these four franchises.",
        during=tour(),
    )
    await seg.hold(1.0)
    await seg.clear()
    await seg.stop()
    await page.close()


SCENES = {
    "s01": s01, "s02": s02, "s03": s03, "s04": s04, "s05": s05, "s06": s06, "s07": s07,
    "s08": s08, "s08b": s08b, "s09": s09, "s10": s10, "s11": s11,
}  # fmt: skip


async def main(names: list[str]) -> int:
    unknown = [n for n in names if n not in SCENES]
    if unknown:
        print(f"unknown segment: {', '.join(unknown)} (choose from {', '.join(SCENES)})")
        return 2
    async with async_playwright() as playwright:
        browser, context = await lib.launch(playwright)
        failed = []
        for name in names or list(SCENES):
            try:
                await SCENES[name](context)
            except Exception as exc:  # one failed segment must not lose the others
                log(f"[{name}] FAILED: {type(exc).__name__}: {exc}")
                failed.append(name)
        await browser.close()
    if failed:
        print("failed segments, to record again: " + " ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    sys.exit(asyncio.run(main(sys.argv[1:])))
