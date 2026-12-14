"""Put the recorded voice-over on the demo video, with the voice leading.

    .venv\\Scripts\\python.exe scripts/video/dub.py [--plan]   (after transcribe.py)

Inputs, in ``video/``: ``onramp-demo.mp4`` and ``onramp-demo.srt`` (from
``assemble.py``), ``TRANSCRIPT.md`` (each caption's scene), ``VOICEOVER.md``
(what each part of the video is about), and in ``voices/``: the recordings,
``words.json`` (``transcribe.py``: every spoken word with its time) and
``spoken.md`` (what was said, with names spelled right: the subtitles).

1. **Files to parts.** Each recording is matched to the part of the video it
   speaks about by its words, whatever its file name.
2. **Units.** A part is cut into units with a place in the video: a caption
   for the parts read line by line (1 and 2), a paragraph for the parts
   written as a story (3 to 5), at its landmark time. Each unit is found in
   its recording by matching words (``difflib``), from its first spoken word
   to the next unit's.
3. **Clean sound.** Stumbles listed in ``CUTS`` are cut out, and pauses longer
   than ``GAP_MAX`` are shortened to ``GAP_KEEP``.
4. **Timeline.** Unit k covers the video from its place to the next unit's,
   for as long as the voice needs. Picture shorter than the voice plays at
   normal speed, then holds its last frame until the voice is done; picture
   longer than the voice plays faster, up to ``MAX_SPEED``, and the voice
   rests. So every sentence starts on the picture it describes.
5. **Subtitles.** The old captions are replaced by ``spoken.md``, sentence by
   sentence, timed by its words' match in the recording.
6. **Loudness.** High-passed, lightly denoised, normalised to -16 LUFS.

Output: ``video/onramp-demo-voiced.mp4`` and ``onramp-demo-voiced.srt``.
``--plan`` prints the timeline without encoding anything; ``--subtitles-only``
redoes only the subtitles, reusing the last run's picture and sound.
ffmpeg: ``imageio-ffmpeg`` if installed, else ``FFMPEG`` or ``ffmpeg`` on PATH.
"""

import asyncio
import bisect
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "video"
VOICES = OUT / "voices"
FPS = 30
RATE = 48_000
MAX_SPEED = 2.0  # how much faster the picture may play to keep up with a shorter voice
LEAD = 0.12  # seconds of the recording kept before a unit's first word
TAIL = 0.35  # and after its last word
BREATH = 0.45  # silence between two units when the picture does not need more
GAP_MAX = 0.55  # a pause longer than this inside the speech ...
GAP_KEEP = 0.35  # ... is shortened to this
# The voice plays this much faster (ffmpeg's atempo keeps the pitch): with the
# pauses shortened, the narration of the full video then fits in 10 minutes.
TEMPO = 1.04
LINE_PARTS = {1, 2}  # parts read caption by caption; the others are paragraphs
SUBTITLE_CHARS = 110  # a longer sentence is shown in pieces
# Stumbles cut from the sound: (recording, words heard around it, the words to cut).
CUTS = [
    ("part1", "were defined before an extraction were defined for an extraction",
     "were defined for an extraction"),
    ("part1", "like deep dragon ball z and dragon ball and like dbz",
     "like deep dragon ball z and dragon ball and"),
    ("part3", "so answer so the answer", "so answer"),
    ("part4", "nothing nothing left", "nothing"),
    ("part5", "30 questions checks checked", "checks"),
    ("part5", "it also i also tried", "it also"),
]  # fmt: skip


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except ImportError:
        found = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
        if not found:
            sys.exit("ffmpeg not found: install imageio-ffmpeg or set FFMPEG")
        return found


def run(*args: str) -> None:
    subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args], check=True)  # noqa: S603


def seconds(stamp: str) -> float:
    stamp = "0:" * (2 - stamp.count(":")) + stamp.strip()
    h, m, s = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def mmss(x: float) -> str:
    return f"{int(x // 60)}:{x % 60:04.1f}"


def tokens(text: str) -> list[str]:
    """Words as compared: lower case, no punctuation, digits kept together."""
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"(\d),(\d)", r"\1\2", text)  # 1,083 -> 1083
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text)


def match(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Pairs (i, j) of equal words, in order (difflib's matching blocks)."""
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return [(x.a + k, x.b + k) for x in m.get_matching_blocks() for k in range(x.size)]


Word = tuple[float, float, str]


# ---------------------------------------------------------------- recordings


@dataclass
class Recording:
    name: str
    path: Path
    words: list[Word]
    removed: list[tuple[float, float]] = field(default_factory=list)  # cut from the sound

    def kept(self, lo: float, hi: float) -> list[tuple[float, float]]:
        """The parts of [lo, hi) that are not cut."""
        out, at = [], lo
        for a, b in self.removed:
            if b <= at or a >= hi:
                continue
            if a > at:
                out.append((at, a))
            at = max(at, b)
        if at < hi:
            out.append((at, hi))
        return out


def recordings(work: Path) -> dict[str, Recording]:
    """The recordings, sped up by ``TEMPO`` (word times scaled to match)."""
    heard = json.loads((VOICES / "words.json").read_text(encoding="utf-8"))
    out = {}
    for path in sorted(VOICES.glob("part*.*")):
        if path.stem in heard and path.suffix not in (".json", ".md"):
            faster = work / f"{path.stem}.wav"
            if not faster.exists():
                run("-i", str(path), "-ac", "1", "-ar", str(RATE), "-af", f"atempo={TEMPO}",
                    str(faster))  # fmt: skip
            words = [
                (float(w[0]) / TEMPO, float(w[1]) / TEMPO, str(w[2])) for w in heard[path.stem]
            ]
            out[path.stem] = Recording(path.stem, faster, words)
    for rec in out.values():
        rec.removed = removals(rec)
    return out


def removals(rec: Recording) -> list[tuple[float, float]]:
    """Time ranges cut from a recording: listed stumbles, and the excess of long pauses."""
    flat = [(t, i) for i, w in enumerate(rec.words) for t in tokens(w[2])]
    text = [t for t, _ in flat]
    out = []
    for name, context, cut in CUTS:
        if name != rec.name:
            continue
        ctx, part = tokens(context), tokens(cut)
        offset = next(k for k in range(len(ctx)) if ctx[k : k + len(part)] == part)
        for i in range(len(text) - len(ctx) + 1):
            if text[i : i + len(ctx)] == ctx:
                first = flat[i + offset][1]
                last = flat[i + offset + len(part) - 1][1]
                nxt = rec.words[last + 1][0] if last + 1 < len(rec.words) else rec.words[last][1]
                out.append((rec.words[first][0], nxt))
                break
        else:
            print(f"cut not found in {rec.name}: {cut!r}")
    for a, b in zip(rec.words, rec.words[1:], strict=False):
        if b[0] - a[1] > GAP_MAX:
            out.append((a[1] + GAP_KEEP / 2, b[0] - GAP_KEEP / 2))
    return sorted(out)


# ---------------------------------------------------------------- units


@dataclass
class Unit:
    part: int
    scene: str
    video: float  # where it belongs in the silent video
    text: str
    rec: Recording | None = None
    first: int = -1  # its first and last word in the recording
    last: int = -1
    clip: tuple[float, float] = (0.0, 0.0)  # the stretch of the recording it plays

    @property
    def found(self) -> bool:
        return self.first >= 0


def captions() -> list[tuple[float, float, str, str]]:
    """(start, end, text, scene) of each caption of the silent video."""
    scenes, current = [], ""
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
        out.append((begin, end, re.sub(r"^\[[^\]]+\] ", "", " ".join(text)), scene))
    return out


def units() -> list[Unit]:
    caps = captions()
    text = (OUT / "VOICEOVER.md").read_text(encoding="utf-8")
    spans = {
        int(n): (seconds(a), seconds(b))
        for n, a, b in re.findall(r"^## Part (\d) · (\d+:\d+) to (\d+:\d+)", text, re.M)
    }
    sections = re.split(r"^## Part \d", text, flags=re.M)
    out: list[Unit] = []
    for part, (begin, end) in sorted(spans.items()):
        mine = [c for c in caps if begin - 0.5 <= c[0] < end]
        if part in LINE_PARTS:
            out += [Unit(part, scene, start, said) for start, _, said, scene in mine]
            continue
        for stamp, said in re.findall(r"^\*\*\[(\d+:\d+)\]\*\* (.+)$", sections[part], re.M):
            at = seconds(stamp)  # a caption's start, rounded down to the second
            cap = min(mine, key=lambda c: abs(c[0] - at - 0.5))
            out.append(Unit(part, cap[3], cap[0], said))
    return out


def assign(all_units: list[Unit], recs: dict[str, Recording]) -> dict[int, Recording]:
    """Which recording speaks about which part: the one sharing the most words."""
    by_part: dict[int, list[str]] = {}
    for u in all_units:
        by_part.setdefault(u.part, []).extend(tokens(u.text))
    heard = {name: [t for w in rec.words for t in tokens(w[2])] for name, rec in recs.items()}
    score = {
        (part, name): len(match(ref, heard[name])) / max(1, len(ref))
        for part, ref in by_part.items()
        for name in recs
    }
    out: dict[int, Recording] = {}
    for (part, name), _ in sorted(score.items(), key=lambda kv: -kv[1]):
        if part not in out and recs[name] not in out.values():
            out[part] = recs[name]
    return out


def align(part_units: list[Unit], rec: Recording) -> None:
    """Each unit runs from its first spoken word to just before the next unit's."""
    voice = [(t, i) for i, w in enumerate(rec.words) for t in tokens(w[2])]
    ref = [(t, k) for k, u in enumerate(part_units) for t in tokens(u.text)]
    first: dict[int, int] = {}
    for i, j in match([t for t, _ in ref], [t for t, _ in voice]):
        first.setdefault(ref[i][1], voice[j][1])
    starts: list[tuple[int, int]] = []  # in order: a unit matched after its successor is dropped
    for k, w in sorted(first.items()):
        if not starts or w > starts[-1][1]:
            starts.append((k, w))
    if not starts:
        return
    starts[0] = (starts[0][0], 0)  # words before the first unit (a greeting) belong to it
    for n, (k, w) in enumerate(starts):
        unit = part_units[k]
        unit.rec, unit.first = rec, w
        unit.last = (starts[n + 1][1] - 1) if n + 1 < len(starts) else len(rec.words) - 1
    for n, (k, _) in enumerate(starts):  # where one unit's sound ends and the next one's starts
        unit = part_units[k]
        a = rec.words[unit.first][0] - LEAD
        b = rec.words[unit.last][1] + TAIL
        if n > 0:
            prev = part_units[starts[n - 1][0]]
            a = max(a, (rec.words[prev.last][1] + rec.words[unit.first][0]) / 2)
        if n + 1 < len(starts):
            nxt = part_units[starts[n + 1][0]]
            b = min(b, (rec.words[unit.last][1] + rec.words[nxt.first][0]) / 2)
        unit.clip = (max(0.0, a), b)


# ---------------------------------------------------------------- timeline


@dataclass
class Piece:
    """One stretch of the output: a span of the silent video, maybe a voice clip."""

    video: tuple[float, float]
    length: float  # in the output
    unit: Unit | None = None
    at: float = 0.0  # where it starts in the output
    sound: list[tuple[float, float]] = field(default_factory=list)  # kept spans of the recording

    def out_time(self, t: float) -> float:
        """Where the recording's time ``t`` is heard in the output."""
        done = 0.0
        for a, b in self.sound:
            if t < a:
                break
            if t < b:
                return self.at + done + (t - a)
            done += b - a
        return self.at + done


def timeline(all_units: list[Unit], video_length: float) -> list[Piece]:
    anchors = sorted((u for u in all_units if u.found), key=lambda u: u.video)
    pieces = [Piece((0.0, anchors[0].video), anchors[0].video)]  # before the first word
    for k, unit in enumerate(anchors):
        assert unit.rec is not None
        v0 = unit.video
        v1 = anchors[k + 1].video if k + 1 < len(anchors) else video_length
        sound = unit.rec.kept(*unit.clip)
        voice = sum(b - a for a, b in sound)
        picture = max(v1 - v0, 0.01)
        if voice >= picture:
            length = voice + BREATH * 0.5  # the picture plays, then holds its last frame
        else:
            length = min(picture, max(voice + BREATH, picture / MAX_SPEED))
        pieces.append(Piece((v0, v1), length, unit, sound=sound))
    at = 0.0
    for piece in pieces:
        piece.at = at
        at += piece.length
    return pieces


# ---------------------------------------------------------------- picture


def picture(pieces: list[Piece], source: Path, work: Path) -> Path:
    """The silent video's picture (the old caption strip cropped off), retimed."""
    listing = []
    for n, piece in enumerate(pieces):
        v0, v1 = piece.video
        span = max(v1 - v0, 1 / FPS)
        speed = max(1.0, span / piece.length)
        hold = max(0.0, piece.length - span / speed)
        clip = work / f"p{n:03d}.mp4"
        vf = (
            f"crop=1920:960:0:0,setpts=(PTS-STARTPTS)/{speed:.5f},fps={FPS},"
            f"tpad=stop_mode=clone:stop_duration={hold:.3f}"
        )
        run("-ss", f"{v0:.3f}", "-t", f"{span:.3f}", "-i", str(source), "-an", "-vf", vf,
            "-t", f"{piece.length:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
            "-pix_fmt", "yuv420p", "-r", str(FPS), str(clip))  # fmt: skip
        listing.append(f"file '{clip.as_posix()}'")
    (work / "pieces.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")
    joined = work / "picture.mp4"
    run("-f", "concat", "-safe", "0", "-i", str(work / "pieces.txt"), "-c", "copy", str(joined))
    return joined


# ---------------------------------------------------------------- sound


def load(path: Path) -> np.ndarray:
    raw = subprocess.run(  # noqa: S603
        [ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(path), "-ac", "1",
         "-ar", str(RATE), "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.float32)


def sound(pieces: list[Piece], total: float, work: Path) -> Path:
    audio: dict[str, np.ndarray] = {}
    track = np.zeros(int((total + 1) * RATE), dtype=np.float32)
    fade = int(0.012 * RATE)
    for piece in pieces:
        if piece.unit is None or piece.unit.rec is None:
            continue
        rec = piece.unit.rec
        if rec.name not in audio:
            audio[rec.name] = load(rec.path)
        samples = audio[rec.name]
        at = int(piece.at * RATE)
        for a, b in piece.sound:  # each kept span, faded in and out: no clicks at the cuts
            clip = samples[int(a * RATE) : int(b * RATE)].copy()
            if len(clip) > 2 * fade:
                clip[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)
                clip[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
            end = min(len(track), at + len(clip))
            track[at:end] += clip[: end - at]
            at += len(clip)
    raw = work / "voice.wav"
    with wave.open(str(raw), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(track, -1, 1) * 32767).astype("<i2").tobytes())
    clean = work / "voice-clean.wav"
    run("-i", str(raw), "-af", "highpass=f=80,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11",
        "-ar", str(RATE), str(clean))  # fmt: skip
    return clean


# ---------------------------------------------------------------- subtitles


@dataclass(frozen=True)
class Line:
    start: float
    end: float
    text: str
    scene: str


def spoken() -> dict[str, str]:
    text = (VOICES / "spoken.md").read_text(encoding="utf-8")
    found = re.findall(r"^## (\S+)\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return {name: body.strip() for name, body in found}


def readable(text: str) -> list[str]:
    """Sentences, and long ones cut at a comma (or between words) into readable lines."""
    out = []
    for sentence in re.findall(r"[^.?!]+[.?!]+\"?|[^.?!]+$", text):
        sentence = sentence.strip()
        while len(sentence) > SUBTITLE_CHARS:
            window = sentence[:SUBTITLE_CHARS]
            cut = max(window.rfind(", "), window.rfind(": "), window.rfind("; "))
            cut = cut + 1 if cut > SUBTITLE_CHARS // 3 else window.rfind(" ")
            out.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            out.append(sentence)
    return out


def subtitles(pieces: list[Piece], recs: dict[str, Recording]) -> list[Line]:
    """What was said (``spoken.md``), each line at the time its words are heard."""
    lines: list[Line] = []
    owners = [p for p in pieces if p.unit is not None]

    def piece_for(rec: Recording, word: int) -> Piece | None:
        for p in owners:
            if p.unit is not None and p.unit.rec is rec and p.unit.first <= word <= p.unit.last:
                return p
        return None

    for name, text in spoken().items():
        rec = recs.get(name)
        if rec is None:
            continue
        heard = [(t, i) for i, w in enumerate(rec.words) for t in tokens(w[2])]
        chunks = readable(text)
        said = [(t, n) for n, chunk in enumerate(chunks) for t in tokens(chunk)]
        spans: dict[int, list[int]] = {}
        for i, j in match([t for t, _ in said], [t for t, _ in heard]):
            spans.setdefault(said[i][1], []).append(heard[j][1])
        for n, chunk in enumerate(chunks):
            if n not in spans:
                continue
            lo, hi = min(spans[n]), max(spans[n])
            start, end = piece_for(rec, lo), piece_for(rec, hi)
            if start is None or start.unit is None:
                continue
            end = end or start
            lines.append(Line(start.out_time(rec.words[lo][0]), end.out_time(rec.words[hi][1]),
                              chunk, start.unit.scene))  # fmt: skip
    lines.sort(key=lambda x: x.start)
    out = []
    for n, line in enumerate(lines):
        nxt = lines[n + 1].start if n + 1 < len(lines) else line.end + 1.5
        # Up until the next line starts (never past it: that would blank the next one).
        end = min(nxt, max(line.start + 1.0, line.end + 0.8))
        out.append(Line(line.start, end, line.text, line.scene))
    return out


async def render_strips(lines: list[Line], scenes: list[str], work: Path) -> dict[str, Path]:
    """One PNG per subtitle (and an empty one per scene), in the recorder's caption style."""
    sys.path.insert(0, str(Path(__file__).parent))
    from lib import STRIP, STRIP_HTML
    from playwright.async_api import async_playwright

    files: dict[str, Path] = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(args=["--force-device-scale-factor=1.25"])
        page = await browser.new_page(viewport=STRIP)  # type: ignore[arg-type]
        await page.set_content(STRIP_HTML)
        wanted = [(s, "") for s in scenes] + [(line.scene, line.text) for line in lines]
        for scene, text in wanted:
            key = f"{scene}|{text}"
            if key in files:
                continue
            path = work / f"s{len(files):04d}.png"
            await page.evaluate("([s, t]) => window.setCaption(s, t, '')", [scene, text])
            await page.screenshot(path=str(path))
            files[key] = path
        await browser.close()
    return files


def strip_video(lines: list[Line], pieces: list[Piece], total: float, work: Path) -> Path:
    scene_at = [(p.at, p.unit.scene) for p in pieces if p.unit]
    scene_at.insert(0, (0.0, scene_at[0][1]))
    files = asyncio.run(render_strips(lines, list(dict.fromkeys(s for _, s in scene_at)), work))
    times = [a for a, _ in scene_at]

    def scene_of(t: float) -> str:
        return scene_at[max(0, bisect.bisect_right(times, t) - 1)][1]

    # Blank (the scene name alone) at the start and after each line; a new piece of
    # the picture must not blank a line that is still being said.
    schedule = [(0.0, files[f"{scene_at[0][1]}|"])]
    for n, line in enumerate(lines):
        schedule.append((line.start, files[f"{line.scene}|{line.text}"]))
        if n + 1 == len(lines) or line.end < lines[n + 1].start:  # a gap: the scene name alone
            schedule.append((line.end, files[f"{scene_of(line.end)}|"]))
    schedule.sort(key=lambda item: item[0])
    out = work / "strip.mp4"
    process = subprocess.Popen(  # noqa: S603
        [ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-f", "image2pipe",
         "-framerate", str(FPS), "-c:v", "png", "-i", "-", "-vf", "scale=1920:120,setsar=1",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", str(out)],
        stdin=subprocess.PIPE,
    )  # fmt: skip
    assert process.stdin is not None
    starts = [t for t, _ in schedule]
    current, data = None, b""
    for k in range(round(total * FPS)):
        path = schedule[max(0, bisect.bisect_right(starts, (k + 0.5) / FPS) - 1)][1]
        if path != current:
            current, data = path, path.read_bytes()
        process.stdin.write(data)
    process.stdin.close()
    if process.wait() != 0:
        sys.exit("encoding the subtitle strip failed")
    return out


def stamp(x: float) -> str:
    ms = round(x * 1000)
    return f"{ms // 3_600_000:02}:{ms // 60_000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


# ---------------------------------------------------------------- main


def main() -> int:
    source = OUT / "onramp-demo.mp4"
    cache = OUT / "voices" / ".tempo"  # the sped-up recordings, reused between runs
    cache.mkdir(exist_ok=True)
    recs = recordings(cache)
    every = units()
    owner = assign(every, recs)
    for part, rec in sorted(owner.items()):
        print(f"part {part} of the video <- {rec.path.name}")
        align([u for u in every if u.part == part], rec)
    for unit in every:
        if not unit.found:
            print(f"  not found in the voice (part {unit.part}): {unit.text[:70]!r}")
    probe = subprocess.run(  # noqa: S603
        [ffmpeg(), "-hide_banner", "-i", str(source)], capture_output=True, text=True
    ).stderr
    found = re.search(r"Duration: (\d+:\d+:[\d.]+)", probe)
    length = seconds(found.group(1)) if found else captions()[-1][1] + 1.0
    pieces = timeline(every, length)
    total = sum(p.length for p in pieces)
    placed = sum(u.found for u in every)
    print(f"{placed} of {len(every)} units placed; video {mmss(length)} -> {mmss(total)}")
    if "--plan" in sys.argv:
        for p in pieces:
            if p.unit:
                voice = sum(b - a for a, b in p.sound)
                print(f"  {mmss(p.at):>7} part {p.unit.part} voice {voice:5.1f}s picture "
                      f"{p.video[1] - p.video[0]:5.1f}s -> {p.length:5.1f}s  {p.unit.text[:55]}")  # fmt: skip
        return 0
    lines = subtitles(pieces, recs)
    reuse = "--subtitles-only" in sys.argv  # keep the picture and sound of the last run
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        kept = cache / "last"
        kept.mkdir(exist_ok=True)
        if reuse and (kept / "picture.mp4").exists() and (kept / "voice-clean.wav").exists():
            pic, voice = kept / "picture.mp4", kept / "voice-clean.wav"
        else:
            pic = shutil.copy(picture(pieces, source, work), kept / "picture.mp4")
            voice = shutil.copy(sound(pieces, total, work), kept / "voice-clean.wav")
        strip = strip_video(lines, pieces, total, work)
        final = OUT / "onramp-demo-voiced.mp4"
        run("-i", str(pic), "-i", str(strip), "-i", str(voice), "-filter_complex",
            "[0:v][1:v]vstack=inputs=2,format=yuv420p[v]", "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "160k",
            "-t", f"{total:.3f}", "-movflags", "+faststart", str(final))  # fmt: skip
    srt = [f"{n}\n{stamp(x.start)} --> {stamp(x.end)}\n{x.text}\n" for n, x in enumerate(lines, 1)]
    (OUT / "onramp-demo-voiced.srt").write_text("\n".join(srt), encoding="utf-8")
    print(f"wrote {final} ({mmss(total)}) and {len(lines)} subtitles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
