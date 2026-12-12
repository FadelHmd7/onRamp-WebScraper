"""Which way to answer a question: plain retrieval (RAG) or the graph (A2).

The user does not choose. A small, fast model (role ``route``, Groq
``openai/gpt-oss-20b`` by default, a different model from the one that
answers, so it does not use up the answer model's per-minute tokens) reads the
question and picks ``rag`` or ``graph`` with a one-sentence reason
(``prompts/route_question.md``). The prompt states what the evaluation measured
(Phase 2 report, section 7): the graph wins on questions that chain relations
(multi-hop 62% against 38%), plain retrieval on comparing a value across sites
(58% against 42%).

When there is no route model (tests), or it fails, a rule decides instead:
words that chain a relation ("sequel", "also directed", "the series that ...")
choose the graph, everything else RAG. A site filter always means RAG: the walk
does not filter by site.
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelError
from onramp_scraper.prompts import load

Mode = Literal["rag", "graph"]
DecidedBy = Literal["model", "rule", "request"]


class RouteChoice(BaseModel):
    """What the route model must return (sent to it as a JSON Schema)."""

    mode: Mode = Field(description='"rag" or "graph"')
    reason: str = Field(description="One short sentence: why this way")


@dataclass(frozen=True)
class Route:
    mode: Mode
    reason: str
    by: DecidedBy
    model: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {"mode": self.mode, "reason": self.reason, "by": self.by, "model": self.model}


# A relation followed to reach another work or person: the graph's strength.
_CHAIN = re.compile(
    r"\b(sequel|prequel|spin-?off|side story|follow-?up|predecessor|successor|"
    r"based on|adapted from|also (directed|composed|wrote|made|produced|worked)|"
    r"same (director|studio|composer|author|creator)|"
    r"(series|show|anime|movie|film|work) (that|which|whose)|"
    r"(directed|composed|written|created|produced) by the)\b",
    re.IGNORECASE,
)
_LIST = re.compile(r"\b(list|all|every|which (movies|films|series|works))\b", re.IGNORECASE)
_PERSON = re.compile(r"\b(directed|composed|created|by)\b", re.IGNORECASE)
# Comparing one value across the sites: the values sit in each page's text.
_COMPARE = re.compile(
    r"\b(compare|comparison|differ|versus|vs\.?|each site|which site|both sites|"
    r"rating|score|rated|ranked)\b",
    re.IGNORECASE,
)


def route_by_rule(question: str) -> Route:
    if _COMPARE.search(question) and not _CHAIN.search(question):
        reason = "It compares a value across the sites: each page's text has it."
        return Route("rag", reason, "rule")
    if _CHAIN.search(question):
        return Route("graph", "It follows a relation from one work to another.", "rule")
    if _LIST.search(question) and _PERSON.search(question):
        return Route("graph", "It lists the works linked to a person.", "rule")
    return Route("rag", "One fact that a work's own page states.", "rule")


def choose_route(
    models: ModelClient, question: str, *, mode: str = "auto", site: str | None = None
) -> Route:
    """``mode`` "rag" or "graph" is kept (the API and the evaluation can force one)."""
    if mode in ("rag", "graph"):
        return Route(mode, "Chosen in the request.", "request")  # type: ignore[arg-type]
    if site:
        return Route("rag", "Only one site's pages were asked for; the graph covers all.", "rule")
    if not models.has_role("route"):
        return route_by_rule(question)
    prompt = load("route_question").format(question=question)
    try:
        reply = models.complete_json(
            "route", [{"role": "user", "content": prompt}], RouteChoice, purpose="route",
            max_tokens=600,
        )  # fmt: skip
    except ModelError:
        fallback = route_by_rule(question)
        return Route(fallback.mode, fallback.reason, "rule")
    reason = reply.reason.strip() or "No reason given."
    return Route(reply.mode, reason, "model", models.model_for("route"))
