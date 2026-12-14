"""Cited answers: the language model answers only from numbered chunks.

1. Hybrid retrieval (``retrieval.py``) finds the chunks; they are numbered
   ``[1]..[n]`` in the prompt (``prompts/answer_rag.md``).
   Retrieval caps each site at half the sources (``site_quota``) so that
   when several sites match, the model sees, and can compare, all of them.
   Optionally (R8) a cross-encoder re-orders the fused top 30 first.
2. The ``answer`` model returns JSON: ``{"answer": "...", "refused": false}``.
3. The server checks the citations, it does not trust them: every ``[n]`` is
   matched to a chunk that was retrieved; a number that was not is removed
   from the text. The citations left are renumbered in order of first use and
   each gets its URL and a snippet of its chunk.
4. An answer is returned as a refusal when nothing was retrieved, when the
   model says the sources do not contain the answer, or when it answered
   without citing any source it was given (an unsupported answer is not
   shown as one).
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.prompts import load
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import (
    RRF_K,
    Retrieved,
    cap_per_site,
    hybrid_search,
    rerank,
)
from onramp_scraper.rag.toon import FORMAT_NOTE
from onramp_scraper.rag.toon import rows_of as toon_rows
from onramp_scraper.rag.trace import Trace

SNIPPET_CHARS = 300
# A run of citations, such as " [1]", " [2][4]" or " [1, 3]", with its leading space.
_CITATION = re.compile(r"\s?(?:\[\d+(?:\s*,\s*\d+)*\])+")

RefusalReason = Literal["no_sources", "not_in_sources", "uncited", "too_far"]
REFUSALS: dict[RefusalReason, str] = {
    "no_sources": "No indexed passage matches this question.",
    "too_far": "Nothing in the crawled pages is close enough to this question to answer it.",
    "not_in_sources": "",  # the model's own explanation is kept
    "uncited": "The sources found do not support an answer to this question.",
}


class ModelAnswer(BaseModel):
    """What the model must return (sent to it as a JSON Schema)."""

    answer: str = Field(description="The answer, with [n] citations after each fact")
    refused: bool = Field(description="True if the sources do not contain the answer")


@dataclass(frozen=True)
class Citation:
    number: int  # as shown in the final answer, 1..k
    source: Retrieved
    snippet: str


@dataclass(frozen=True)
class Answer:
    question: str
    text: str
    refused: bool
    refusal_reason: RefusalReason | None
    citations: list[Citation]
    sources: list[Retrieved]  # every chunk the model was given, in prompt order
    model: str
    elapsed_ms: int
    dropped_citations: list[int] = field(default_factory=list)  # numbers that matched no source


def snippet(source: Retrieved, limit: int = SNIPPET_CHARS) -> str:
    """The chunk's text without its heading-path line, cut at a word boundary.

    A TOON facts table is read back into facts ("A sequel of B; ..."), for people.
    """
    body = source.text.split("\n", 1)[-1]
    if source.chunk_id == 0 and body.startswith("facts["):
        try:
            rows = toon_rows(body, "facts")
        except ValueError:
            rows = []
        if rows:
            body = "; ".join(f"{r['subject']} {r['relation']} {r['object']}" for r in rows)
    body = body.replace("\n", " ").strip()
    if len(body) <= limit:
        return body
    return body[:limit].rsplit(" ", 1)[0] + " …"


def format_sources(sources: list[Retrieved]) -> str:
    """Numbered sources; with a TOON facts table among them, a line on how to read it first."""
    has_table = any("\nfacts[" in s.text for s in sources if s.chunk_id == 0)
    blocks = [FORMAT_NOTE] if has_table else []
    for n, source in enumerate(sources, start=1):
        blocks.append(f"[{n}] site: {source.site_key} | url: {source.url}\n{source.text}")
    return "\n\n".join(blocks)


def check_citations(text: str, sources: list[Retrieved]) -> tuple[str, list[Citation], list[int]]:
    """Keep citations of retrieved chunks, renumbered by first use; drop the rest."""
    order: dict[int, int] = {}  # number in the model's text -> final number
    dropped: list[int] = []

    def rewrite(match: re.Match[str]) -> str:
        kept = []
        for number in (int(n) for n in re.findall(r"\d+", match.group(0))):
            if not 1 <= number <= len(sources):
                dropped.append(number)
                continue
            order.setdefault(number, len(order) + 1)
            if order[number] not in kept:
                kept.append(order[number])
        if not kept:
            return ""
        lead = " " if match.group(0).startswith(" ") else ""
        return lead + "".join(f"[{n}]" for n in kept)

    cleaned = _CITATION.sub(rewrite, text).strip()
    citations = [
        Citation(final, sources[original - 1], snippet(sources[original - 1]))
        for original, final in sorted(order.items(), key=lambda item: item[1])
    ]
    return cleaned, citations, dropped


def search_detail(sources: list[Retrieved]) -> dict[str, object]:
    """For the trace: which side of hybrid search found each source, and the top ones."""
    keyword = sum(1 for s in sources if s.keyword_rank is not None)
    vector = sum(1 for s in sources if s.vector_rank is not None)
    both = sum(1 for s in sources if s.keyword_rank is not None and s.vector_rank is not None)
    sites: dict[str, int] = {}
    for s in sources:
        sites[s.site_key] = sites.get(s.site_key, 0) + 1
    top = [
        {"title": s.title, "site": s.site_key, "keyword_rank": s.keyword_rank,
         "vector_rank": s.vector_rank, "score": round(s.fused_score, 4)}
        for s in sources[:8]
    ]  # fmt: skip
    return {"keyword": keyword, "vector": vector, "both": both, "sites": sites, "top": top}


def answer_from_sources(
    models: ModelClient,
    question: str,
    sources: list[Retrieved],
    *,
    started: float | None = None,
    trace: Trace | None = None,
) -> Answer:
    started = time.monotonic() if started is None else started
    trace = trace or Trace()

    def done(text: str, refused: bool, reason: RefusalReason | None, **kw: object) -> Answer:
        return Answer(
            question=question,
            text=text,
            refused=refused,
            refusal_reason=reason,
            citations=kw.get("citations", []),  # type: ignore[arg-type]
            sources=sources,
            model=models.model_for("answer"),
            elapsed_ms=round((time.monotonic() - started) * 1000),
            dropped_citations=kw.get("dropped", []),  # type: ignore[arg-type]
        )

    if not sources:
        trace.step("cite", "Nothing was found to answer from", refused=True, kept=0, dropped=0)
        return done(REFUSALS["no_sources"], True, "no_sources")
    formatted = format_sources(sources)
    prompt = load("answer_rag").format(sources=formatted, question=question)
    model = models.model_for("answer")
    trace.step(
        "prompt", f"Numbered {len(sources)} sources for the model",
        sources=len(sources), tokens=count_tokens(prompt), facts_table=FORMAT_NOTE in formatted,
        model=model,
    )  # fmt: skip
    asked = time.monotonic()
    reply = models.complete_json(
        "answer", [{"role": "user", "content": prompt}], ModelAnswer, purpose="answer:rag"
    )
    trace.step("answer", "The model answered", model=model,
               ms=round((time.monotonic() - asked) * 1000), refused=reply.refused)  # fmt: skip
    text, citations, dropped = check_citations(reply.answer, sources)
    trace.step(
        "cite", f"Checked the citations: {len(citations)} kept, {len(dropped)} dropped",
        kept=len(citations), dropped=len(dropped), refused=reply.refused or not citations,
        cited=[c.source.title for c in citations],
    )  # fmt: skip
    if reply.refused:
        return done(text or "The sources do not contain the answer.", True, "not_in_sources",
                    citations=citations, dropped=dropped)  # fmt: skip
    if not citations:
        return done(REFUSALS["uncited"], True, "uncited", dropped=dropped)
    return done(text, False, None, citations=citations, dropped=dropped)


def too_far(stats: dict[str, Any]) -> bool:
    """Nothing passed the distance threshold: no chunk means what the question asks."""
    threshold = stats.get("threshold")
    best = stats.get("best_similarity")
    return threshold is not None and (best is None or best < threshold)


def refuse_too_far(
    models: ModelClient,
    question: str,
    sources: list[Retrieved],
    stats: dict[str, Any],
    *,
    started: float,
    trace: Trace,
) -> Answer:
    """The answer for a question nothing is close to: no model call, so no tokens."""
    trace.step(
        "cite", "Nothing close enough: refused without asking the model", refused=True,
        kept=0, dropped=0, best_similarity=stats.get("best_similarity"),
        threshold=stats.get("threshold"),
    )  # fmt: skip
    return Answer(
        question=question, text=REFUSALS["too_far"], refused=True, refusal_reason="too_far",
        citations=[], sources=[], model=models.model_for("answer"),
        elapsed_ms=round((time.monotonic() - started) * 1000), dropped_citations=[],
    )  # fmt: skip


def site_quota(top_k: int) -> int:
    """At most half the sources from one site (while others have any): room to compare."""
    return max(1, -(-top_k // 2))


def ask(
    session: Session,
    models: ModelClient,
    question: str,
    *,
    setting: str,
    site: str | None = None,
    top_k: int = 8,
    rerank_pool: int | None = None,
    min_similarity: float | None = None,
    trace: Trace | None = None,
) -> Answer:
    """Retrieve, then answer. Runs on a worker (the embedding and the LLM call).

    With ``rerank_pool`` (R8), the fused top ``rerank_pool`` chunks are re-ordered
    by the cross-encoder first, then the per-site quota picks ``top_k`` of them.
    With ``min_similarity`` (C3), a question whose best chunk is less similar
    than that is refused without calling the answer model.
    """
    started = time.monotonic()
    trace = trace or Trace()
    vector = models.embed_query(question)
    trace.step("embed", "Turned the question into a vector",
               dimensions=len(vector), model=models.embedding_model)  # fmt: skip
    quota = site_quota(top_k)
    stats: dict[str, Any] = {}
    if rerank_pool:
        pool = hybrid_search(session, question, vector, setting=setting, site=site,
                             limit=max(rerank_pool, top_k), min_similarity=min_similarity,
                             stats=stats)  # fmt: skip
        sources = cap_per_site(rerank(models, question, pool), top_k, quota)
    else:
        sources = hybrid_search(session, question, vector, setting=setting, site=site,
                                limit=top_k, max_per_site=quota, min_similarity=min_similarity,
                                stats=stats)  # fmt: skip
    detail = search_detail(sources)
    trace.step("search", "Searched the chunks by keywords and by meaning", **detail, **stats)
    if too_far(stats):
        return refuse_too_far(models, question, sources, stats, started=started, trace=trace)
    trace.step(
        "fuse", f"Fused both rankings and kept {len(sources)} sources",
        kept=len(sources), per_site=quota, rrf_k=RRF_K, reranked=bool(rerank_pool),
        sites=detail["sites"],
    )  # fmt: skip
    return answer_from_sources(models, question, sources, started=started, trace=trace)
