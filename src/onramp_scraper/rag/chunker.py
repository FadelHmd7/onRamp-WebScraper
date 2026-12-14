"""Split a document version into chunks for retrieval, following its structure.

Rules:

- **Sections.** A chunk never crosses a top-level heading: the shallowest
  heading level below the page title (aniSearch and the test site: ``h2``;
  AniChart: each season list's ``h2``; ANN has none, so a page is one section).
  Deeper headings (an AniChart show card's ``h3``) stay inside the chunk as a
  line of text, so small cards merge instead of making one tiny chunk each.
- **Heading path.** Each chunk carries the headings above it: the page title,
  then the section, then any heading every block of the chunk sits under.
  The path is also the chunk's first line, so both the embedding and the
  keyword index know which page and section a chunk is about.
- **Merging.** Small blocks are packed into one chunk up to the setting's
  token budget. A heading never ends a chunk; it moves to the next one.
- **Long text** is split on sentence boundaries, with an overlap of the last
  sentences, so a fact cut at a boundary is whole in one of the two pieces.
  A sentence longer than the budget is cut between words.
- **Lists** are split only between items, **tables** only between rows, and
  every piece of a table repeats its caption and header row.
- **Fields** (the site's CSS-selector values, such as ANN's staff, which the
  cleaner removes from the page text) become a "Facts" section at the end.

Tokens are estimated (words and punctuation marks, see ``count_tokens``):
the chunker runs anywhere, without the embedding model's tokenizer. The
large setting stays below 512, where bge-small stops reading.
"""

import hashlib
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from onramp_scraper.processing.text import collapse

Block = Mapping[str, Any]


@dataclass(frozen=True)
class ChunkSetting:
    name: str
    max_tokens: int
    overlap_tokens: int


SETTINGS: dict[str, ChunkSetting] = {
    "small": ChunkSetting("small", max_tokens=200, overlap_tokens=30),
    "large": ChunkSetting("large", max_tokens=450, overlap_tokens=60),
}

# Words, numbers and single punctuation marks. bge's WordPiece tokenizer splits
# rare words (romanised Japanese names) into pieces, so the count is scaled up.
# Measured on 2,000 stored paragraphs, real tokens per estimated word were 1.0
# (test site) to 1.22 (ANN); 1.3 keeps a large chunk under 512 real tokens.
_TOKEN = re.compile(r"\w+|[^\w\s]")
TOKEN_FACTOR = 1.3
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
PATH_SEPARATOR = " > "


def count_tokens(text: str) -> int:
    return math.ceil(len(_TOKEN.findall(text)) * TOKEN_FACTOR)


@dataclass(frozen=True)
class SourceDocument:
    """One document version, as the chunker needs it."""

    page_id: int
    version_id: int
    version: int
    url: str
    site_key: str
    title: str
    blocks: Sequence[Block]
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ChunkDraft:
    """A chunk before it is embedded and stored (storage/models.py: Chunk)."""

    page_id: int
    version_id: int
    version: int
    url: str
    site_key: str
    setting: str
    position: int
    heading_path: tuple[str, ...]
    text: str
    token_count: int

    @property
    def content_hash(self) -> str:
        """The key of the embedding cache: the same text is embedded once."""
        return hashlib.sha256(self.text.encode()).hexdigest()


@dataclass(frozen=True)
class _Unit:
    """The smallest piece the packer moves: never split further."""

    text: str
    path: tuple[str, ...]
    heading: bool = False

    @property
    def tokens(self) -> int:
        return count_tokens(self.text)


@dataclass
class _Section:
    path: tuple[str, ...]
    units: list[_Unit] = field(default_factory=list)


# ---------------------------------------------------------------- public


def chunk_document(
    doc: SourceDocument,
    setting: ChunkSetting,
    index_fields: Iterable[str] | None = None,
) -> list[ChunkDraft]:
    """The document's chunks in order. ``index_fields``: which fields to add (None: all)."""
    title = collapse(doc.title) or doc.url
    sections = _sections(doc.blocks, title, setting)
    facts = _facts(doc.fields, index_fields)
    if facts:
        facts_path = (title, "Facts")
        units = [u for item in facts for u in _split_text(item, facts_path, setting)]
        sections.append(_Section(facts_path, units))
    drafts: list[ChunkDraft] = []
    for section in sections:
        for path, text in _pack(section, setting):
            drafts.append(
                ChunkDraft(
                    page_id=doc.page_id,
                    version_id=doc.version_id,
                    version=doc.version,
                    url=doc.url,
                    site_key=doc.site_key,
                    setting=setting.name,
                    position=len(drafts),
                    heading_path=path,
                    text=text,
                    token_count=count_tokens(text),
                )
            )
    return drafts


# ---------------------------------------------------------------- sections


def _top_level(blocks: Sequence[Block]) -> int | None:
    levels = [int(b["level"]) for b in _body(blocks) if b["type"] == "heading"]
    return min(levels) if levels else None


def _body(blocks: Sequence[Block]) -> Sequence[Block]:
    """The blocks after the page's own ``h1``, which the title already names."""
    if blocks and blocks[0]["type"] == "heading" and int(blocks[0]["level"]) == 1:
        return blocks[1:]
    return blocks


def _sections(blocks: Sequence[Block], title: str, setting: ChunkSetting) -> list[_Section]:
    top = _top_level(blocks)
    sections = [_Section((title,))]
    stack: list[tuple[int, str]] = []  # headings below the section's own
    for block in _body(blocks):
        if block["type"] == "heading":
            level, text = int(block["level"]), collapse(str(block["text"]))
            if not text:
                continue
            if top is not None and level <= top:
                sections.append(_Section((title, text)))
                stack = []
                continue
            stack = [(lv, t) for lv, t in stack if lv < level] + [(level, text)]
            path = sections[-1].path + tuple(t for _, t in stack)
            sections[-1].units.append(_Unit(text, path, heading=True))
            continue
        path = sections[-1].path + tuple(t for _, t in stack)
        sections[-1].units.extend(_block_units(block, path, setting))
    return [s for s in sections if s.units]


def _block_units(block: Block, path: tuple[str, ...], setting: ChunkSetting) -> list[_Unit]:
    kind = block["type"]
    budget = _budget(path, setting)
    if kind == "list":
        items = [f"- {collapse(str(i))}" for i in block["items"] if collapse(str(i))]
        whole = "\n".join(items)
        if count_tokens(whole) <= budget:
            return [_Unit(whole, path)] if whole else []
        return [u for item in items for u in _split_text(item, path, setting)]
    if kind == "table":
        return _table_units(block, path, budget)
    text = str(block.get("text", "")).strip() if kind == "code" else collapse(str(block["text"]))
    return _split_text(text, path, setting) if text else []


def _table_units(block: Block, path: tuple[str, ...], budget: int) -> list[_Unit]:
    """Whole rows only; each piece repeats the caption and the header row."""
    lead = [collapse(str(block["caption"]))] if block.get("caption") else []
    header = [str(c) for c in block.get("header") or []]
    if any(header):
        lead.append(" | ".join(header))
    rows = [" | ".join(str(c) for c in row) for row in block["rows"] if any(row)]
    units: list[_Unit] = []
    group: list[str] = []
    for row in rows:
        if group and count_tokens("\n".join([*lead, *group, row])) > budget:
            units.append(_Unit("\n".join([*lead, *group]), path))
            group = []
        group.append(row)
    if group or (lead and not units):
        units.append(_Unit("\n".join([*lead, *group]), path))
    return units


def _facts(fields: Mapping[str, Any], wanted: Iterable[str] | None) -> list[str]:
    names = list(fields) if wanted is None else [n for n in wanted if n in fields]
    lines: list[str] = []
    for name in names:
        value = fields[name]
        label = name.replace("_", " ").capitalize()
        if value is None or value == "" or value == [] or value == {}:
            continue
        if isinstance(value, Mapping):
            lines += [
                f"- {label}: {collapse(str(k))}: {collapse(str(v))}" for k, v in value.items()
            ]
        elif isinstance(value, list):
            lines.append(f"- {label}: {', '.join(collapse(str(v)) for v in value)}")
        else:
            lines.append(f"- {label}: {collapse(str(value))}")
    return lines


# ---------------------------------------------------------------- splitting


def _budget(path: tuple[str, ...], setting: ChunkSetting) -> int:
    """Tokens left for content once the heading-path line is in the chunk."""
    return max(setting.max_tokens - count_tokens(PATH_SEPARATOR.join(path)), 20)


def _split_text(text: str, path: tuple[str, ...], setting: ChunkSetting) -> list[_Unit]:
    """One unit if it fits; else pieces on sentence boundaries, with overlap."""
    budget = _budget(path, setting)
    if count_tokens(text) <= budget:
        return [_Unit(text, path)]
    sentences: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        sentences += _cut_words(sentence, budget) if count_tokens(sentence) > budget else [sentence]
    pieces: list[list[str]] = [[]]
    for sentence in sentences:
        current = pieces[-1]
        if current and count_tokens(" ".join([*current, sentence])) > budget:
            overlap = _tail(current, setting.overlap_tokens)
            if count_tokens(" ".join([*overlap, sentence])) > budget:
                overlap = []
            pieces.append([*overlap, sentence])
        else:
            current.append(sentence)
    return [_Unit(" ".join(p), path) for p in pieces if p]


def _tail(sentences: list[str], tokens: int) -> list[str]:
    """The last whole sentences that fit in ``tokens``."""
    tail: list[str] = []
    for sentence in reversed(sentences):
        if count_tokens(" ".join([sentence, *tail])) > tokens:
            break
        tail.insert(0, sentence)
    return tail


def _cut_words(sentence: str, budget: int) -> list[str]:
    pieces: list[str] = []
    current: list[str] = []
    for word in sentence.split():
        if current and count_tokens(" ".join([*current, word])) > budget:
            pieces.append(" ".join(current))
            current = []
        current.append(word)
    if current:
        pieces.append(" ".join(current))
    return pieces


# ---------------------------------------------------------------- packing


def _pack(section: _Section, setting: ChunkSetting) -> list[tuple[tuple[str, ...], str]]:
    chunks: list[tuple[tuple[str, ...], str]] = []
    current: list[_Unit] = []

    def flush(units: list[_Unit]) -> None:
        if not units:
            return
        path = _common_prefix([u.path for u in units], minimum=section.path)
        body = "\n".join(u.text for u in units)
        chunks.append((path, f"{PATH_SEPARATOR.join(path)}\n{body}"))

    def fits(units: list[_Unit]) -> bool:
        path = _common_prefix([u.path for u in units], minimum=section.path)
        size = count_tokens(PATH_SEPARATOR.join(path)) + sum(u.tokens for u in units)
        return size <= setting.max_tokens

    for unit in section.units:
        if not current or fits([*current, unit]):
            current.append(unit)
            continue
        # Full. Break before the last sub-heading, so a show card that fits in
        # one chunk is never cut in two and its facts keep its name.
        last = max((i for i, u in enumerate(current) if u.heading and i > 0), default=None)
        if last is not None:
            flush(current[:last])
            current = current[last:]
            if fits([*current, unit]):
                current.append(unit)
                continue
        carried: list[_Unit] = []
        while current and current[-1].heading:  # a heading starts the next chunk
            carried.insert(0, current.pop())
        flush(current)
        current = [*carried, unit]
    if any(not u.heading for u in current):  # trailing headings with nothing under them: dropped
        flush(current)
    return chunks


def _common_prefix(paths: list[tuple[str, ...]], minimum: tuple[str, ...]) -> tuple[str, ...]:
    prefix = paths[0]
    for path in paths[1:]:
        n = 0
        while n < min(len(prefix), len(path)) and prefix[n] == path[n]:
            n += 1
        prefix = prefix[:n]
    return prefix if len(prefix) >= len(minimum) else minimum
