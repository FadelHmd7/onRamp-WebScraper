"""Write video/VOICEOVER.md: the narration in five parts, one voice note each.

    uv run python scripts/video/voiceover.py [--force]

Reads the subtitles ``assemble.py`` wrote (``video/onramp-demo.srt``, which
has each caption's start and end) and the transcript (for each line's scene),
and groups the lines by scene into the parts below. Each sentence gets the
second it starts, and a gap of three seconds or more is marked as silence.
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "video"
# Each part: its title and the scene numbers it covers (as they start the scene names).
PARTS = [
    ("Introduction, scaling, a worker killed", ("1 ", "2 ", "3 ")),
    ("RAG step by step, and two sites", ("4 ", "5 ")),
    ("GraphRAG and hops, and the graph view", ("6 ", "7 ")),
    ("Refusals, global search, follow-ups, a changed page", ("8 ", "9 ")),
    ("Evaluation, and try it yourself", ("10 ", "11 ")),
]
SPOKEN = "Written to be spoken"  # marks parts rewritten by hand (kept unless --force)
SESSIONS = {"graphrag": "GraphRAG", "rag engineering": "RAG Engineering"}


def seconds(stamp: str) -> float:
    h, m, s = stamp.strip().replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def mmss(x: float) -> str:
    return f"{int(x // 60)}:{int(x % 60):02d}"


@dataclass(frozen=True)
class Line:
    scene: str
    begin: float
    end: float
    text: str
    lesson: str | None


def lines() -> list[Line]:
    scenes = []
    current = ""
    for row in (OUT / "TRANSCRIPT.md").read_text(encoding="utf-8").splitlines():
        if row.startswith("## "):
            current = row[3:].split(" (from")[0]
        elif re.match(r"\| \d", row):
            scenes.append(current)
    blocks = (OUT / "onramp-demo.srt").read_text(encoding="utf-8").strip().split("\n\n")
    out = []
    for block, scene in zip(blocks, scenes, strict=True):
        _, times, *text = block.split("\n")
        begin, end = (seconds(t) for t in times.split("-->"))
        said = " ".join(text)
        lesson = None
        tag = re.match(r"\[Lesson(?: · ([^\]]+))?\] ", said)
        if tag:
            name = (tag.group(1) or "").lower()
            lesson = SESSIONS.get(name, (tag.group(1) or "").title().replace(" And ", " and "))
            said = said[tag.end() :]
        out.append(Line(scene, begin, end, said, lesson))
    return out


def main() -> int:
    every = lines()
    doc = [
        "# Voice-over: what to record",
        "",
        "Five voice notes, one per part of the video. Record each on your phone in one go and "
        "name it `part1`, `part2` … `part5` (any audio format: `.m4a`, `.mp3`, …).",
        "",
        "**Easiest way to keep in time:** play `onramp-demo.mp4` on the computer, muted, and "
        "record on the phone while it plays. Read the caption at the bottom of the video as it "
        "appears: the captions are your teleprompter, and each one is on screen exactly while you "
        "should be saying it. Start the video a second or two before the part starts, and start "
        "recording at the same moment.",
        "",
        "If you prefer to read from this page, each sentence below has the time it starts. Where "
        "it says *(silence)*, stop talking: the video shows something on its own.",
        "",
        "You do not need to be exact. I cut each voice note at its pauses and move every sentence "
        "to the second its caption starts, so small drifts disappear; if a sentence runs long, "
        "the picture holds still for a moment. Leave a short breath between sentences, and if you "
        "stumble, pause and say the whole sentence again: I keep the last take. Say the *Lesson* "
        "sentences as written: they name the course session.",
        "",
    ]
    end_of_video = every[-1].end
    for number, (title, scenes) in enumerate(PARTS, 1):
        mine = [x for x in every if x.scene.startswith(scenes)]
        after = [x for x in every if x.begin > mine[-1].end and not x.scene.startswith(scenes)]
        begin = 0.0 if number == 1 else mine[0].begin - 1.0
        end = after[0].begin - 1.0 if after else end_of_video + 0.5
        talk = sum(x.end - x.begin for x in mine)
        doc += ["", f"## Part {number} · {mmss(begin)} to {mmss(end)} ({mmss(end - begin)} long): "
                f"{title}", "", f"About {mmss(talk)} of speaking.", ""]  # fmt: skip
        last, scene = begin, ""
        for x in mine:
            if x.scene != scene:
                scene = x.scene
                doc += [f"**{scene}**", ""]
            if x.begin - last >= 3:
                doc += [f"> *(silence, {round(x.begin - last)} s)*", ""]
            lead = f"*Lesson ({x.lesson}):* " if x.lesson else ""
            doc += [f"> **[{mmss(x.begin)}]** {lead}{x.text}", ""]
            last = x.end
        if end - last >= 3:
            doc += [f"> *(silence until {mmss(end)})*", ""]
    words = sum(len(x.text.split()) for x in every)
    doc += ["", f"In all: {len(every)} sentences, {words} words, in a {mmss(end_of_video)} video."]
    target = OUT / "VOICEOVER.md"
    if (
        target.exists()
        and SPOKEN in target.read_text(encoding="utf-8")
        and "--force" not in sys.argv
    ):
        # Parts rewritten by hand to be spoken naturally would be lost.
        print(f"{target} has parts rewritten to be spoken; not overwritten (use --force)")
        return 1
    target.write_text("\n".join(doc) + "\n", encoding="utf-8")
    print(f"wrote {OUT / 'VOICEOVER.md'}: {len(every)} sentences in {len(PARTS)} parts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
