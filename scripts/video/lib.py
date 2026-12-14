"""Recording toolkit for the demo video (scripts/video/record.py).

A segment is one browser tab recorded from start to stop:

- every frame Chrome's screencast sends is saved with the time it arrived;
- every caption (a line of the narration) is logged with its start and end;
- ``speed`` marks say which stretches are cut (0) or sped up (8 = 8x).

``scripts/video/assemble.py`` turns the segments into one MP4, with the
captions as a strip under the picture, and into an SRT file and a transcript
with the same time codes. Because frames and captions share one clock, a
caption is on screen for exactly the frames it was logged over.

The browser runs at 125% zoom (``--force-device-scale-factor``): a
1536x768 viewport gives 1920x960 frames, and the caption strip is 1920x120.
"""

import asyncio
import base64
import contextlib
import hashlib
import json
import shutil
import sys
import time
from collections.abc import Awaitable, Sequence
from pathlib import Path
from typing import Any

from playwright.async_api import Browser, BrowserContext, CDPSession, Locator, Page, Playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "video"
SEGMENTS = OUT / "segments"
STAGE_JS = (Path(__file__).parent / "stage.js").read_text(encoding="utf-8")
UI = "http://localhost:9070"
VIEW = {"width": 1536, "height": 768}  # x 1.25 = 1920 x 960
STRIP = {"width": 1536, "height": 96}  # x 1.25 = 1920 x 120
WORDS_PER_SECOND = 2.7  # the pace the captions are timed for (about 160 words a minute)
PAD = 0.45  # seconds of breath after each caption

STRIP_HTML = """<!doctype html><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#141a36;overflow:hidden}
body{display:flex;align-items:center;gap:22px;padding:0 30px;box-sizing:border-box;
  font-family:"Segoe UI",system-ui,sans-serif;color:#fff}
.scene{flex:none;width:190px;color:#c3ccf0;font:700 15px/1.3 "Segoe UI",system-ui,sans-serif;
  border-right:1px solid #2f3a6e;padding-right:18px;align-self:stretch;display:flex;align-items:center}
.text{flex:1;font-weight:500;line-height:1.28;max-height:86px;overflow:hidden}
.tag{display:inline-block;background:#ffb300;color:#18203c;font:800 11.5px/1 "Segoe UI",sans-serif;
  letter-spacing:.06em;padding:4px 7px;border-radius:5px;margin-right:9px;vertical-align:.18em}
</style><div class="scene"></div><div class="text"></div>
<script>
window.setCaption = (scene, text, tag) => {
  document.querySelector(".scene").textContent = scene;
  const el = document.querySelector(".text");
  el.textContent = "";
  if (tag) { const t = document.createElement("span"); t.className = "tag"; t.textContent = tag; el.appendChild(t); }
  el.appendChild(document.createTextNode(text));
  let size = 25;
  el.style.fontSize = size + "px";
  while (el.scrollHeight > 88 && size > 15) { size -= 0.5; el.style.fontSize = size + "px"; }
};
</script>"""


def log(*parts: object) -> None:
    text = " ".join(str(p) for p in parts).encode("ascii", "replace").decode()
    print(time.strftime("%H:%M:%S"), text, flush=True)


async def launch(playwright: Playwright) -> tuple[Browser, BrowserContext]:
    browser = await playwright.chromium.launch(args=["--force-device-scale-factor=1.25"])
    context = await browser.new_context(viewport=VIEW, color_scheme="light")  # type: ignore[arg-type]
    await context.add_init_script(STAGE_JS)
    return browser, context


async def login(page: Page, user: str = "admin", password: str = "admin-dev-password") -> None:
    await page.goto(UI + "/login", timeout=120_000)
    await page.get_by_label("Username").fill(user)
    await page.get_by_label("Password").fill(password)
    await page.get_by_role("button", name="Sign in").click()
    await page.wait_for_url(UI + "/", timeout=120_000, wait_until="commit")
    await page.get_by_text("All systems up").wait_for(timeout=60_000)


class Segment:
    """One recorded tab: its frames, captions and speed marks."""

    def __init__(self, name: str, context: BrowserContext, page: Page) -> None:
        self.name = name
        self.context = context
        self.page = page
        self.dir = SEGMENTS / name
        self.scene = ""
        self.frames: list[tuple[float, str]] = []
        self.captions: list[dict[str, Any]] = []
        self.speeds: list[tuple[float, float]] = []
        self.started = 0.0
        self.stopped = 0.0
        self._cdp: CDPSession | None = None
        self._n = 0

    # ------------------------------------------------------------ recording

    async def start(self, scene: str) -> None:
        if self.dir.exists():
            shutil.rmtree(self.dir)
        (self.dir / "frames").mkdir(parents=True)
        self.scene = scene
        self._cdp = await self.context.new_cdp_session(self.page)
        self._cdp.on("Page.screencastFrame", lambda ev: asyncio.ensure_future(self._frame(ev)))
        await self._cdp.send(
            "Page.startScreencast", {"format": "jpeg", "quality": 90, "everyNthFrame": 1}
        )
        self.started = time.time()
        self.speeds.append((self.started, 1.0))
        # A still page sends no frame: nudge it so the first frame exists.
        await self.page.evaluate("() => window.scrollBy(0, 0)")
        await self.page.screenshot()  # forces a paint, hence a screencast frame
        await self.page.wait_for_timeout(300)
        log(f"[{self.name}] recording")

    async def _frame(self, event: dict[str, Any]) -> None:
        now = time.time()
        self._n += 1
        name = f"f{self._n:06d}.jpg"
        (self.dir / "frames" / name).write_bytes(base64.b64decode(event["data"]))
        self.frames.append((now, name))
        if self._cdp is not None:
            with contextlib.suppress(Exception):  # the tab closed while a frame was on its way
                await self._cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    async def stop(self) -> None:
        await self.page.wait_for_timeout(350)
        self.stopped = time.time()
        if self._cdp is not None:
            await self._cdp.send("Page.stopScreencast")
        await self._render_captions()
        meta = {
            "name": self.name, "started": self.started, "stopped": self.stopped,
            "frames": self.frames, "captions": self.captions, "speeds": self.speeds,
        }  # fmt: skip
        (self.dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        log(f"[{self.name}] stopped: {len(self.frames)} frames, {len(self.captions)} captions, "
            f"{self.stopped - self.started:.0f}s real time")  # fmt: skip

    def speed(self, factor: float) -> None:
        """From now on: 1 = as it happens, 0 = cut out, 8 = eight times faster."""
        self.speeds.append((time.time(), factor))

    def set_scene(self, scene: str) -> None:
        self.scene = scene

    # ------------------------------------------------------------ captions

    async def say(
        self,
        text: str,
        *,
        tag: str = "",
        during: Awaitable[Any] | None = None,
        extra: float = 0.0,
    ) -> None:
        """Show one caption for as long as it takes to say (and ``during`` to finish)."""
        words = len(text.split())
        duration = max(1.7, words / WORDS_PER_SECOND + PAD) + extra
        entry = {"scene": self.scene, "text": text, "tag": tag, "start": time.time(), "end": 0.0}
        self.captions.append(entry)
        if during is not None:
            await during
        left = duration - (time.time() - entry["start"])
        if left > 0:
            await self.page.wait_for_timeout(left * 1000)
        entry["end"] = time.time()

    async def lesson(self, text: str, **kw: Any) -> None:
        await self.say(text, tag="LESSON", **kw)

    async def hold(self, seconds: float) -> None:
        await self.page.wait_for_timeout(seconds * 1000)

    async def _render_captions(self) -> None:
        caps = self.dir / "caps"
        caps.mkdir(exist_ok=True)
        strip = await self.context.new_page()
        await strip.set_viewport_size(STRIP)  # type: ignore[arg-type]
        await strip.set_content(STRIP_HTML)
        scenes = {c["scene"] for c in self.captions} | {self.scene}
        wanted = [(s, "", "") for s in scenes] + [
            (c["scene"], c["text"], c["tag"]) for c in self.captions
        ]
        for scene, text, tag in wanted:
            name = caption_file(scene, text, tag)
            if not (caps / name).exists():
                await strip.evaluate(
                    "([s, t, g]) => window.setCaption(s, t, g)", [scene, text, tag]
                )
                await strip.screenshot(path=str(caps / name))
        for c in self.captions:
            c["file"] = caption_file(c["scene"], c["text"], c["tag"])
        await strip.close()

    # ------------------------------------------------------------ pointing

    async def _stage(self, call: str, *args: Any) -> None:
        await self.page.evaluate(
            f"(a) => window.__stage && window.__stage.{call}(...a)", list(args)
        )

    async def move(self, x: float, y: float, ms: int = 650) -> None:
        await self._stage("cursor", x, y, ms)
        await self.page.mouse.move(x, y)
        await self.page.wait_for_timeout(ms + 60)

    async def point(self, target: Locator, ms: int = 650) -> tuple[float, float]:
        box = await target.bounding_box()
        if box is None:
            raise RuntimeError("nothing to point at")
        x, y = box["x"] + box["width"] / 2, box["y"] + min(box["height"] / 2, 40)
        await self.move(x, y, ms)
        return x, y

    async def click(self, target: Locator, *, scroll: bool = True) -> None:
        if scroll:
            await self.show(target)
        x, y = await self.point(target)
        await self._stage("ripple", x, y)
        await self.page.wait_for_timeout(180)
        await target.click()

    async def click_at(self, x: float, y: float) -> None:
        await self.move(x, y)
        await self._stage("ripple", x, y)
        await self.page.wait_for_timeout(180)
        await self.page.mouse.click(x, y)

    async def type(self, target: Locator, text: str, delay: int = 26) -> None:
        await self.click(target)
        await target.press_sequentially(text, delay=delay)

    async def show(self, target: Locator, block: str = "center") -> None:
        """Scroll ``target`` into view, smoothly, if it is not comfortably in it."""
        box = await target.bounding_box()
        if box is not None and box["y"] > 90 and box["y"] + box["height"] < VIEW["height"] - 160:
            return
        await target.evaluate(
            "(e, block) => e.scrollIntoView({ block, behavior: 'smooth' })", block
        )
        await self.settle(target)

    async def scroll_top(self, target: Locator, top: int = 108) -> None:
        """Scroll so ``target`` starts ``top`` pixels under the top of the window."""
        await target.evaluate(
            "(e, top) => window.scrollBy({ top: e.getBoundingClientRect().top - top, "
            "behavior: 'smooth' })", top,
        )  # fmt: skip
        await self.settle(target)

    async def settle(self, target: Locator) -> None:
        """Wait until ``target`` has stopped moving (a smooth scroll takes a while)."""
        last, still = None, 0
        for _ in range(60):
            await self.page.wait_for_timeout(110)
            box = await target.bounding_box()
            y = round(box["y"]) if box else None
            still = still + 1 if y == last else 0
            last = y
            if still >= 3:
                return

    async def highlight(
        self,
        targets: Locator | Sequence[Locator],
        label: str = "",
        *,
        pad: int = 8,
        ring: bool = False,
        block: str = "center",
        scroll: bool = True,
    ) -> None:
        """Spotlight one element, or the area covering several."""
        items = [targets] if isinstance(targets, Locator) else list(targets)
        if scroll:
            await self.show(items[0].first, block)
        handles = [h for t in items for h in await t.element_handles()]
        if not handles:
            raise RuntimeError(f"nothing to highlight for {label!r}")
        await self.page.evaluate(
            "([els, label, ring, pad]) => window.__stage.track(els, label, ring, pad)",
            [handles, label, ring, pad],
        )
        await self.page.wait_for_timeout(480)

    async def clear(self) -> None:
        await self._stage("untrack")
        await self.page.wait_for_timeout(250)

    # ------------------------------------------------------------ terminal

    async def term_open(self, title: str, *, full: bool = False) -> None:
        await self._stage("term.open", title, full)
        await self.page.wait_for_timeout(300)

    async def term_close(self) -> None:
        await self._stage("term.close")

    async def term_line(self, text: str, cls: str = "") -> None:
        await self._stage("term.line", text, cls)

    async def term_type(self, command: str, prompt: str = "PS onRamp-WebScraper> ") -> None:
        await self._stage("term.prompt", prompt)
        for ch in command:
            await self._stage("term.key", ch)
            await self.page.wait_for_timeout(22)
        await self.page.wait_for_timeout(350)


def caption_file(scene: str, text: str, tag: str) -> str:
    return hashlib.sha256(f"{scene}|{tag}|{text}".encode()).hexdigest()[:16] + ".png"


async def run_command(
    seg: Segment, args: Sequence[str], *, on_line: Any = None, cwd: Path = ROOT
) -> int:
    """Run a real command and show each line it prints in the stage's terminal."""
    process = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    assert process.stdout is not None
    while True:
        raw = await process.stdout.readline()
        if not raw:
            break
        text = raw.decode("utf-8", "replace").rstrip()
        cls = "ok" if text.strip().startswith(("ok ", "PASS")) else ""
        if on_line is not None:
            cls = (await on_line(text)) or cls
        await seg.term_line(text, cls)
    return await process.wait()


async def quiet(args: Sequence[str]) -> str:
    """Run a command off camera; its output is returned, not shown."""
    process = await asyncio.create_subprocess_exec(
        *args, cwd=ROOT, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    out, _ = await process.communicate()
    return out.decode("utf-8", "replace")


PYTHON = sys.executable
