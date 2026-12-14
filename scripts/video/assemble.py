"""Join the recorded segments into the demo video, its subtitles and its transcript.

    uv run --no-project --with imageio-ffmpeg python scripts/video/assemble.py [segment ...]

Reads ``video/segments/<name>/`` (written by ``record.py``) in the order of
``ORDER`` and writes, in ``video/``:

- ``onramp-demo.mp4``: 1920x1080, 30 fps: the picture (1920x960) with the
  caption strip (1920x120) under it;
- ``onramp-demo.srt``: the same captions with the same time codes;
- ``TRANSCRIPT.md``: the narration scene by scene, with when to say each line.

Each segment has its own clock. A stretch marked speed 0 is cut and a stretch
marked 8 plays eight times faster; what happens between two captions (typing,
scrolling) plays ``GAP_SPEED`` times faster, to keep the video under ten minutes; captions are mapped through the same
function as the frames, so a caption covers exactly the frames it was shown over.
ffmpeg comes from the ``imageio-ffmpeg`` package (no system install needed).
"""

import bisect
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "video"
SEGMENTS = OUT / "segments"
ORDER = ["s01", "s02", "s03", "s04", "s05", "s06", "s07", "s08", "s08b", "s09", "s10", "s11"]
FPS = 30
GAP_SPEED = 3.0  # how much faster the stretches without a caption play (the video must stay under 10 minutes)


class Clock:
    """Real time of one segment to its time in the video."""

    def __init__(self, meta: dict[str, Any]) -> None:
        self.start, self.stop = meta["started"], meta["stopped"]
        marks = sorted((max(t, self.start), s) for t, s in meta["speeds"])
        self.at = [t for t, _ in marks]
        self.speed = [s for _, s in marks]
        self.video = [0.0]
        for i in range(1, len(marks)):
            self.video.append(self.video[-1] + self._span(i - 1, self.at[i]))

    def _span(self, i: int, until: float) -> float:
        real = max(0.0, until - self.at[i])
        return real / self.speed[i] if self.speed[i] > 0 else 0.0

    def __call__(self, t: float) -> float:
        t = min(max(t, self.start), self.stop)
        i = max(0, bisect.bisect_right(self.at, t) - 1)
        return self.video[i] + self._span(i, t)

    @property
    def length(self) -> float:
        return self(self.stop)


class Squeeze:
    """Plays what happens between two captions GAP_SPEED times faster.

    Typing a question, scrolling and short holds need no narration, so they
    are tightened; a caption always keeps the full time it was recorded with.
    """

    def __init__(self, spoken: list[tuple[float, float]]) -> None:
        self.spoken = sorted(spoken)

    def __call__(self, x: float) -> float:
        said = sum(max(0.0, min(x, end) - begin) for begin, end in self.spoken if begin < x)
        return said + (x - said) / GAP_SPEED


def timecode(seconds: float, sep: str = ",") -> str:
    ms = round(seconds * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{sep}{ms:03}"


def short(seconds: float) -> str:
    return f"{int(seconds // 60)}:{seconds % 60:04.1f}"


def encode(
    ffmpeg: str, codec: str, size: str, schedule: list[tuple[float, Path]], total: int, out: Path
) -> int:
    """One video at exactly FPS frames a second: frame k shows the file on at k / FPS."""
    command = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "image2pipe", "-framerate", str(FPS), "-c:v", codec, "-i", "-",
        "-vf", f"scale={size}:flags=lanczos,setsar=1",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "10", "-pix_fmt", "yuv420p", str(out),
    ]  # fmt: skip
    process = subprocess.Popen(command, stdin=subprocess.PIPE)  # noqa: S603
    assert process.stdin is not None
    starts = [t for t, _ in schedule]
    current, data = None, b""
    for k in range(total):
        path = schedule[max(0, bisect.bisect_right(starts, (k + 0.5) / FPS) - 1)][1]
        if path != current:
            current, data = path, path.read_bytes()
        process.stdin.write(data)
    process.stdin.close()
    return process.wait()


def main() -> int:
    import imageio_ffmpeg

    names = sys.argv[1:] or ORDER
    pictures: list[tuple[float, Path]] = []  # (video time it appears at, file)
    strips: list[tuple[float, Path]] = []
    subtitles: list[tuple[float, float, str, str, str]] = []
    offset = 0.0
    for name in names:
        folder = SEGMENTS / name
        if not (folder / "meta.json").exists():
            print(f"missing segment {name}: skipped")
            continue
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
        real = Clock(meta)
        squeeze = Squeeze([(real(c["start"]), real(c["end"])) for c in meta["captions"]])

        def clock(t: float, real: Clock = real, squeeze: Squeeze = squeeze) -> float:
            return squeeze(real(t))

        length = squeeze(real.length)
        for i, (t, file) in enumerate(meta["frames"]):
            pictures.append((offset + (0.0 if i == 0 else clock(t)), folder / "frames" / file))

        def empty(scene: str, folder: Path = folder) -> Path:
            return (
                folder / "caps" / (hashlib.sha256(f"{scene}||".encode()).hexdigest()[:16] + ".png")
            )

        scene = meta["captions"][0]["scene"] if meta["captions"] else ""
        strips.append((offset, empty(scene)))
        for cap in meta["captions"]:
            begin, end = clock(cap["start"]), clock(cap["end"])
            scene = cap["scene"]
            if end - begin < 0.05:
                continue
            strips.append((offset + begin, folder / "caps" / cap["file"]))
            strips.append((offset + end, empty(scene)))
            subtitles.append((offset + begin, offset + end, cap["text"], cap["tag"], scene))
        print(f"{name}: {short(offset)} to {short(offset + length)} "
              f"({length:.1f}s from {meta['stopped'] - meta['started']:.0f}s recorded)")  # fmt: skip
        offset += length
    if not pictures:
        print("nothing to assemble")
        return 1
    pictures.sort(key=lambda item: item[0])
    strips.sort(key=lambda item: item[0])

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    total = round(offset * FPS)
    suffix = "" if names == ORDER else "-" + "-".join(names)
    video = OUT / f"onramp-demo{suffix}.mp4"
    top, bottom = OUT / "_picture.mp4", OUT / "_captions.mp4"
    if encode(ffmpeg, "mjpeg", "1920:960", pictures, total, top) or encode(
        ffmpeg, "png", "1920:120", strips, total, bottom
    ):
        return 1
    graph = (
        "[0:v]scale=1920:960:flags=lanczos,setsar=1[a];[1:v]scale=1920:120,setsar=1[b];"
        "[a][b]vstack=inputs=2,format=yuv420p[v]"
    )
    command = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(top), "-i", str(bottom),
        "-filter_complex", graph, "-map", "[v]", "-r", str(FPS),
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-movflags", "+faststart",
        str(video),
    ]  # fmt: skip
    code = subprocess.run(command, check=False).returncode  # noqa: S603
    top.unlink(missing_ok=True)
    bottom.unlink(missing_ok=True)
    if code != 0:
        return code

    srt = []
    for n, (begin, end, text, tag, _) in enumerate(subtitles, 1):
        line = f"[{tag.title()}] {text}" if tag else text
        srt.append(f"{n}\n{timecode(begin)} --> {timecode(end)}\n{line}\n")
    (OUT / f"onramp-demo{suffix}.srt").write_text("\n".join(srt), encoding="utf-8")

    doc = [
        "# Voice-over transcript\n",
        f"Video: `{video.name}`, {short(offset)} long. Each line is on screen, in the strip under "
        "the picture, from **start** to **end**: say it in that window. Lines marked *Lesson* name "
        "the course session they apply.\n",
    ]
    scene = None
    for begin, end, text, tag, where in subtitles:
        if where != scene:
            scene = where
            doc.append(f"\n## {scene} (from {short(begin)})\n")
            doc.append("| Start | End | Say |\n| --- | --- | --- |")
        say = f"*Lesson:* {text}" if tag else text
        doc.append(f"| {short(begin)} | {short(end)} | {say} |")
    (OUT / f"TRANSCRIPT{suffix}.md").write_text("\n".join(doc) + "\n", encoding="utf-8")
    print(f"wrote {video} ({offset:.1f}s), the .srt and the transcript")
    return 0


if __name__ == "__main__":
    sys.exit(main())
