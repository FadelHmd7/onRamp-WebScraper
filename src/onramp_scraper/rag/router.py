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

Two later additions (M7). A third mode, ``global``, answers big-picture
questions ("what does the Naruto franchise consist of?") from the graph's
community reports (graph/communities.py). And the same call rewrites a
follow-up question into one that stands alone: the Ask page is a chat, and
"who directed it?" after a question about Dragon Ball Z must search for
Dragon Ball Z. The model gets the last few turns after its fixed
instructions (so the instructions stay a cacheable prefix) and may only add
what the conversation already says. Without the model, the question is
searched as asked.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel, Field

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelError
from onramp_scraper.prompts import load

Mode = Literal["rag", "graph", "global"]
DecidedBy = Literal["model", "rule", "request"]
MAX_TURNS = 3  # earlier turns the rewrite sees
MAX_ANSWER_CHARS = 500  # of each earlier answer


class Turn(TypedDict):
    """One earlier exchange of the conversation, as the page sends it."""

    question: str
    answer: str


class RouteChoice(BaseModel):
    """What the route model must return (sent to it as a JSON Schema)."""

    mode: Mode = Field(description='"rag", "graph" or "global"')
    reason: str = Field(description="One short sentence: why this way")
    question: str = Field(
        default="",
        description="The latest question, rewritten to stand alone; unchanged if it already does",
    )


@dataclass(frozen=True)
class Route:
    mode: Mode
    reason: str
    by: DecidedBy
    model: str | None = None
    question: str = ""  # the question to search for and answer: standalone

    def as_dict(self) -> dict[str, str | None]:
        return {
            "mode": self.mode, "reason": self.reason, "by": self.by, "model": self.model,
            "question": self.question,
        }  # fmt: skip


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


# A question about a whole franchise or the corpus, not one fact or one chain.
_GLOBAL = re.compile(
    r"\b(overview|overall|in general|main (themes?|groups?|studios?|people|works)|"
    r"summari[sz]e|big picture|what (does|do) .{1,40} (consist|include|cover)|"
    r"what kinds? of|across (the|all|every)|most common|biggest|key (people|studios|works)|"
    r"(the|whole) collection|groups of)\b",
    re.IGNORECASE,
)


def route_by_rule(question: str) -> Route:
    if _GLOBAL.search(question):
        reason = "It asks about a whole franchise or the whole collection, not one fact."
        return Route("global", reason, "rule", question=question)
    if _COMPARE.search(question) and not _CHAIN.search(question):
        reason = "It compares a value across the sites: each page's text has it."
        return Route("rag", reason, "rule", question=question)
    if _CHAIN.search(question):
        return Route(
            "graph", "It follows a relation from one work to another.", "rule", None, question
        )
    if _LIST.search(question) and _PERSON.search(question):
        return Route("graph", "It lists the works linked to a person.", "rule", None, question)
    return Route("rag", "One fact that a work's own page states.", "rule", question=question)


# A question that points back at the conversation: a pronoun, "the first one",
# "and on aniSearch?", or one too short to stand alone.
_REFERS = re.compile(
    r"\b(it|its|he|him|his|she|her|hers|they|them|their|theirs|that one|this one|those|these|"
    r"the (first|second|last|other|same|former|latter)( one)?|there|then)\b|"
    r"^(and|but|what about|how about|also)\b",
    re.IGNORECASE,
)
SHORT_WORDS = 5


def refers_back(question: str) -> bool:
    """Whether the question can need the conversation to be understood.

    Only such a question may be rewritten: one that names its own subject is
    searched as asked. Without this guard the route model once replaced "the
    series Dragon Ball GT is a sequel to" with a name taken from the previous
    answer, which changes the question and trusts an answer that may be wrong.
    """
    return bool(_REFERS.search(question.strip())) or len(question.split()) <= SHORT_WORDS


def conversation(history: Sequence[Turn]) -> str:
    """The last turns, for the prompt: citations and long answers trimmed."""
    lines = []
    for turn in list(history)[-MAX_TURNS:]:
        answer = re.sub(r"\s*\[\d+\]", "", turn["answer"]).strip()
        if len(answer) > MAX_ANSWER_CHARS:
            answer = answer[:MAX_ANSWER_CHARS].rsplit(" ", 1)[0] + " ..."
        lines += [f"User: {turn['question'].strip()}", f"Assistant: {answer}"]
    return "\n".join(lines) or "(none: this is the first question)"


def choose_route(
    models: ModelClient,
    question: str,
    *,
    mode: str = "auto",
    site: str | None = None,
    history: Sequence[Turn] = (),
) -> Route:
    """``mode`` "rag", "graph" or "global" is kept (the API and the evaluation can
    force one). With ``history``, the question is also rewritten to stand alone."""
    if not refers_back(question):
        # It stands alone: routed exactly as a first question, without the
        # conversation, which would otherwise sway the choice of mode too.
        history = ()
    forced: Route | None = None
    if mode in ("rag", "graph", "global"):
        forced = Route(mode, "Chosen in the request.", "request", question=question)  # type: ignore[arg-type]
    elif site:
        reason = "Only one site's pages were asked for; the graph covers all."
        forced = Route("rag", reason, "rule", question=question)
    if forced is not None and not history:
        return forced
    if not models.has_role("route"):
        return forced or route_by_rule(question)
    prompt = load("route_question").format(conversation=conversation(history), question=question)
    try:
        reply = models.complete_json(
            "route", [{"role": "user", "content": prompt}], RouteChoice, purpose="route",
            max_tokens=700,
        )  # fmt: skip
    except ModelError:
        return forced or route_by_rule(question)
    standalone = (reply.question.strip() if history else "") or question
    if forced is not None:  # the model only rewrote the question
        return Route(forced.mode, forced.reason, forced.by, models.model_for("route"), standalone)
    reason = reply.reason.strip() or "No reason given."
    if reply.mode == "rag" and route_by_rule(standalone).mode == "graph":
        # The small model is not steady on the graph's questions: the same two-hop
        # question came back "rag" on one call and "graph" on the next. When the
        # rule sees a chain of relations or a person's list of works, the graph is
        # used: on the 30 evaluation questions this gave 28 right choices against
        # 27 for the model alone (eval/results/route-auto.md).
        rule = route_by_rule(standalone)
        reason = f"{rule.reason} (the route model said RAG)"
        return Route("graph", reason, "rule", models.model_for("route"), standalone)
    return Route(reply.mode, reason, "model", models.model_for("route"), standalone)
