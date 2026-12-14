"""Transcribe the recorded voice notes, with the time of every word.

    uv run --no-project --with faster-whisper --with imageio-ffmpeg python scripts/video/transcribe.py

Reads ``video/voices/part1`` … ``part5`` (any audio format ffmpeg reads) and
writes ``video/voices/words.json``: for each part, ``[start, end, word]`` in
seconds. Runs locally on the CPU (faster-whisper, ``small.en``): nothing is
sent anywhere. ``dub.py`` uses the word times to put the voice on the video.
``WHISPER_MODEL`` may point at a local copy of the model, for a slow network.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

VOICES = Path(__file__).resolve().parents[2] / "video" / "voices"


def decode(path: Path) -> "np.ndarray":
    """16 kHz mono samples, decoded by ffmpeg (faster-whisper's own decoder breaks with
    some PyAV versions)."""
    import imageio_ffmpeg
    import numpy as np

    raw = subprocess.run(  # noqa: S603
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(path),
         "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout  # fmt: skip
    return np.frombuffer(raw, dtype=np.float32)


def main() -> int:
    from faster_whisper import WhisperModel

    # WHISPER_MODEL may name a local folder (a model downloaded by hand).
    name = os.environ.get("WHISPER_MODEL", "small.en")
    model = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=4)
    out: dict[str, list[list[object]]] = {}
    for path in sorted(p for p in VOICES.glob("part*.*") if p.suffix != ".json"):
        started = time.time()
        segments, _ = model.transcribe(decode(path), word_timestamps=True, beam_size=5)
        words = [
            [round(w.start, 2), round(w.end, 2), w.word]
            for seg in segments
            for w in seg.words or []
        ]
        out[path.stem] = words
        print(f"{path.name}: {len(words)} words in {time.time() - started:.0f}s", flush=True)
    (VOICES / "words.json").write_text(json.dumps(out, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
