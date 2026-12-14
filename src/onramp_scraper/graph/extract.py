"""LLM extraction of graph facts from a version's chunks (G4).

Several chunks go to the model in one request (free tiers count requests),
and the answer is validated item by item against the ontology:

- the answer must be JSON in the shape of ``LlmAnswer`` (else ``bad_json``);
- every type must be an ontology type (``unknown_type``);
- a relation's ends must be refs the chunk defines (``unknown_ref``) and of
  the types the relation allows (``direction``);
- RELATED_TO needs a known kind (``unknown_kind``);
- the evidence quote, and every entity's name, must occur in the chunk's
  text (``span``).

What fails is logged in ``kg_rejections``; what passes is cached per chunk
by (model, prompt version, chunk text hash), so a second run, or the same
text in a new version, calls no model.
"""

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from onramp_scraper.ai.chat import Message
from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import InvalidModelOutput
from onramp_scraper.graph.identity import normalize, split_title
from onramp_scraper.graph.ontology import (
    EDGE_ENDS,
    EDGE_TYPES,
    FORMATS,
    NODE_TYPES,
    Extraction,
    Fact,
    Mention,
    NodeFact,
    Origin,
)
from onramp_scraper.prompts import load

log = logging.getLogger(__name__)

PROMPT = load("extract_graph")
PROMPT_VERSION = hashlib.sha256(PROMPT.encode()).hexdigest()[:16]
PURPOSE = "extract:graph"
# Chunk tokens per request. With several long chunks in one request the model
# skims (measured: 8 of 16 relations of a list); one large chunk, or a few
# small ones, keep it whole. Groq counts max_tokens against tokens a minute.
BATCH_TOKENS = 600
BATCH_CHUNKS = 3
MAX_OUTPUT_TOKENS = 3000
PAGE_REF = "page"


# ------------------------------------------------------------ the model's answer


class LlmEntity(BaseModel):
    ref: str
    type: str
    name: str
    year: int | None = None
    format: str | None = None


class LlmRelation(BaseModel):
    type: str
    source: str
    target: str
    kind: str | None = None
    role: str | None = None
    evidence: str = Field(description="An exact quote from the chunk that states the relation")


class LlmChunk(BaseModel):
    chunk: int = Field(description="The chunk's number")
    entities: list[LlmEntity] = Field(default_factory=list)
    relations: list[LlmRelation] = Field(default_factory=list)


class LlmAnswer(BaseModel):
    chunks: list[LlmChunk]


# ------------------------------------------------------------ validation

_KINDS = {
    "sequel": "sequel",
    "prequel": "prequel",
    "side story": "side_story",
    "side_story": "side_story",
    "spin off": "spin_off",
    "spin_off": "spin_off",
    "spinoff": "spin_off",
    "summary": "summary",
    "recap": "summary",
    "compilation": "summary",
    "remake": "remake",
    "other": "other",
    "alternative version": "other",
    "alternate version": "other",
    "adaptation": "other",
}


@dataclass(frozen=True)
class Rejection:
    reason: str
    detail: str


@dataclass
class Checked:
    """One chunk's accepted entities and relations, in the cached form."""

    entities: list[dict[str, Any]] = field(default_factory=list)
    relations: list[dict[str, Any]] = field(default_factory=list)
    rejections: list[Rejection] = field(default_factory=list)

    def cached(self) -> dict[str, Any]:
        return {"entities": self.entities, "relations": self.relations}


def _flat(text_: str) -> str:
    return " ".join(text_.split()).casefold()


def validate_chunk(answer: LlmChunk, chunk_text: str) -> Checked:
    out = Checked()
    flat_text = _flat(chunk_text)
    norm_text = normalize(chunk_text)
    types: dict[str, str] = {PAGE_REF: "Anime"}
    for entity in answer.entities:
        if entity.ref == PAGE_REF:
            continue
        if entity.type not in NODE_TYPES:
            out.rejections.append(
                Rejection("unknown_type", f"entity {entity.name!r}: {entity.type}")
            )
            continue
        core = normalize(split_title(entity.name)[0])
        if not core or core not in norm_text:
            out.rejections.append(Rejection("span", f"entity {entity.name!r} is not in the chunk"))
            continue
        year = entity.year if entity.year and 1900 <= entity.year <= 2100 else None
        fmt = entity.format if entity.format in FORMATS else None
        types[entity.ref] = entity.type
        out.entities.append(
            {
                "ref": entity.ref,
                "type": entity.type,
                "name": entity.name,
                "year": year,
                "format": fmt,
            }
        )
    used: set[str] = set()
    for rel in answer.relations:
        problem = _check_relation(rel, types, flat_text)
        if isinstance(problem, Rejection):
            out.rejections.append(problem)
            continue
        source, target, qualifier = problem
        used.update((source, target))
        out.relations.append(
            {
                "type": rel.type,
                "source": source,
                "target": target,
                "qualifier": qualifier,
                "evidence": rel.evidence.strip(),
            }
        )
    return out


def _check_relation(
    rel: LlmRelation, types: Mapping[str, str], flat_text: str
) -> Rejection | tuple[str, str, str]:
    label = f"{rel.type} {rel.source} -> {rel.target}"
    if rel.type not in EDGE_TYPES:
        return Rejection("unknown_type", f"relation {label}")
    if rel.source not in types or rel.target not in types:
        return Rejection("unknown_ref", f"relation {label}: no such entity in the chunk")
    want = EDGE_ENDS[rel.type]  # checked above
    if (types[rel.source], types[rel.target]) != want:
        got = f"{types[rel.source]} -> {types[rel.target]}"
        return Rejection("direction", f"relation {label}: {got}, allowed {want[0]} -> {want[1]}")
    evidence = _flat(rel.evidence)
    if not evidence or evidence not in flat_text:
        return Rejection("span", f"relation {label}: evidence {rel.evidence!r} is not in the chunk")
    source, target, qualifier = rel.source, rel.target, ""
    if rel.type == "RELATED_TO":
        kind = _KINDS.get((rel.kind or "other").casefold().replace("-", " ").strip())
        if kind is None:
            return Rejection("unknown_kind", f"relation {label}: kind {rel.kind!r}")
        if kind == "prequel":  # the target is the prequel: stored as its sequel, reversed
            source, target, kind = target, source, "sequel"
        qualifier = kind
    elif rel.type == "WORKED_ON":
        qualifier = (rel.role or "staff").strip()
    return source, target, qualifier


# ------------------------------------------------------------ requests


@dataclass(frozen=True)
class ChunkToExtract:
    chunk_id: int
    position: int
    text: str
    content_hash: str
    token_count: int


def batches(chunks: Sequence[ChunkToExtract]) -> list[list[ChunkToExtract]]:
    """Chunks in order, grouped up to ``BATCH_TOKENS`` and ``BATCH_CHUNKS`` per request."""
    out: list[list[ChunkToExtract]] = []
    current: list[ChunkToExtract] = []
    tokens = 0
    for chunk in chunks:
        if current and (tokens + chunk.token_count > BATCH_TOKENS or len(current) >= BATCH_CHUNKS):
            out.append(current)
            current, tokens = [], 0
        current.append(chunk)
        tokens += chunk.token_count
    if current:
        out.append(current)
    return out


def prompt_for(page: Mention, site: str, chunks: Sequence[ChunkToExtract]) -> str:
    year = f", first released {page.year}" if page.year else ""
    numbered = "\n\n".join(f"CHUNK {i}:\n{c.text}" for i, c in enumerate(chunks, 1))
    return PROMPT.format(page=f"{page.name}{year}", site=site, chunks=numbered)


def ask(
    models: ModelClient, page: Mention, site: str, chunks: Sequence[ChunkToExtract]
) -> tuple[dict[str, Checked], list[tuple[str | None, Rejection, str | None]]]:
    """One request for ``chunks``: the checked result per chunk hash, and the rejections.

    A rejection is (chunk hash, rejection, raw answer); the raw answer is kept
    only for a ``bad_json`` rejection.
    """
    messages: list[Message] = [{"role": "user", "content": prompt_for(page, site, chunks)}]
    try:
        answer = models.complete_json(
            "extract", messages, LlmAnswer, purpose=PURPOSE, max_tokens=MAX_OUTPUT_TOKENS
        )
    except InvalidModelOutput as exc:
        rejection = Rejection("bad_json", str(exc)[:500])
        return (
            {c.content_hash: Checked() for c in chunks},
            [(c.content_hash, rejection, exc.raw[:20_000]) for c in chunks],
        )
    by_number = {a.chunk: a for a in answer.chunks}
    results: dict[str, Checked] = {}
    rejections: list[tuple[str | None, Rejection, str | None]] = []
    for number, chunk in enumerate(chunks, 1):
        found = by_number.get(number)
        checked = validate_chunk(found, chunk.text) if found else Checked()
        if found is None:
            checked.rejections.append(Rejection("missing_chunk", f"no answer for chunk {number}"))
        results[chunk.content_hash] = checked
        rejections += [(chunk.content_hash, r, None) for r in checked.rejections]
    return results, rejections


# ------------------------------------------------------------ cache and facts


def cached_results(
    session: Session, model: str, hashes: Sequence[str]
) -> dict[str, dict[str, Any]]:
    rows = session.execute(
        text(
            "SELECT content_hash, result FROM kg_extraction_cache WHERE model = :m "
            "AND prompt_version = :p AND content_hash = ANY(:h)"
        ),
        {"m": model, "p": PROMPT_VERSION, "h": list(hashes)},
    ).all()
    return {h: r for h, r in rows}


def save_results(
    session: Session,
    model: str,
    results: Mapping[str, Checked],
    rejections: Sequence[tuple[str | None, Rejection, str | None]],
    *,
    version_id: int,
    url: str,
) -> None:
    for content_hash, checked in results.items():
        session.execute(
            text(
                "INSERT INTO kg_extraction_cache (model, prompt_version, content_hash, result) "
                "VALUES (:m, :p, :h, CAST(:r AS jsonb)) ON CONFLICT DO NOTHING"
            ),
            {"m": model, "p": PROMPT_VERSION, "h": content_hash, "r": json.dumps(checked.cached())},
        )
    for chunk_hash, rejection, raw in rejections:
        session.execute(
            text(
                "INSERT INTO kg_rejections (version_id, chunk_hash, url, model, prompt_version, "
                "reason, detail, raw) VALUES (:v, :h, :u, :m, :p, :r, :d, :raw)"
            ),
            {
                "v": version_id,
                "h": chunk_hash,
                "u": url,
                "m": model,
                "p": PROMPT_VERSION,
                "r": rejection.reason,
                "d": rejection.detail,
                "raw": raw,
            },
        )


def facts_from(result: Mapping[str, Any], chunk_id: int, page: Mention) -> Extraction:
    """A chunk's cached result as facts, with the chunk as their evidence."""
    out = Extraction()
    mentions: dict[str, Mention] = {PAGE_REF: page}
    for entity in result.get("entities", []):
        mentions[entity["ref"]] = Mention(
            entity["type"], entity["name"], year=entity.get("year"), format=entity.get("format")
        )
    linked: set[str] = set()
    for rel in result.get("relations", []):
        source, target = mentions.get(rel["source"]), mentions.get(rel["target"])
        if source is None or target is None:
            continue
        origin = Origin(rel["evidence"], chunk_id=chunk_id)
        out.add(Fact(rel["type"], source, target, origin, qualifier=rel.get("qualifier", "")))
        linked.update((rel["source"], rel["target"]))
    for ref, mention in mentions.items():
        if ref not in linked and ref != PAGE_REF:
            out.nodes.append(NodeFact(mention, Origin(mention.name, chunk_id=chunk_id)))
    return out
