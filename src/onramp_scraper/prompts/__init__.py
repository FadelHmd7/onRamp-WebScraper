"""Prompt templates, one Markdown file per prompt, read with ``load``.

Kept as files rather than strings in code so a prompt can be read, reviewed
and changed on its own. ``{placeholders}`` are filled with ``str.format``.
"""

from functools import cache
from importlib.resources import files


@cache
def load(name: str) -> str:
    return (files(__package__) / f"{name}.md").read_text(encoding="utf-8")
