"""Phase 2 retrieval: hybrid search over chunks, and cited answers.

Model work runs on a worker (the ``query`` queue) and the API waits for it:
for ``/search/hybrid`` only the query's embedding (both searches then run
here, in PostgreSQL); for ``/ask`` the whole retrieve-and-answer. 503 when no
worker answers in time or the model fails.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from onramp_scraper.api.deps import CurrentUser, SessionDep, SettingsDep, get_query_runner
from onramp_scraper.rag.chunker import SETTINGS
from onramp_scraper.rag.retrieval import hybrid_search
from onramp_scraper.rag.service import QueryRunner, QueryUnavailable

router = APIRouter(tags=["retrieval"])

RunnerDep = Annotated[QueryRunner, Depends(get_query_runner)]


class HybridHit(BaseModel):
    chunk_id: int
    document_id: int = Field(description="Open it with GET /documents/{id}")
    version: int
    url: str
    site: str
    title: str
    heading_path: list[str] = Field(description="Page title, section, sub-section")
    text: str = Field(description="The chunk, its heading path on the first line")
    fused_score: float = Field(description="Reciprocal rank fusion: sum of 1 / (60 + rank)")
    keyword_rank: int | None = Field(description="Rank in the keyword list; null if absent")
    keyword_score: float | None = Field(
        description="Question words matched, plus (title share + density) / 2"
    )
    vector_rank: int | None = Field(description="Rank in the vector list; null if absent")
    vector_score: float | None = Field(description="Cosine similarity to the query")


class HybridResults(BaseModel):
    query: str
    setting: str
    site: str | None
    items: list[HybridHit]


def unavailable(exc: QueryUnavailable) -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@router.get("/search/hybrid", response_model=HybridResults)
def search_hybrid(
    _: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    runner: RunnerDep,
    q: Annotated[str, Query(min_length=1, max_length=500, description="A question or keywords")],
    site: str | None = None,
    setting: Annotated[
        str | None, Query(description=f"Chunking setting: {', '.join(SETTINGS)}")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    max_per_site: Annotated[
        int | None,
        Query(ge=1, description="At most this many results per site while other sites match"),
    ] = None,
) -> HybridResults:
    """Keyword and vector search over chunks, fused by rank; each side's score is shown."""
    site = site or None  # "?site=" (a cleared filter) means every site
    chosen = setting or settings.retrieval_setting
    if chosen not in SETTINGS:
        raise HTTPException(status_code=422, detail=f"unknown setting {chosen!r}")
    try:
        vector = runner.embed_query(q)
    except QueryUnavailable as exc:
        raise unavailable(exc) from None
    results = hybrid_search(
        session, q, vector, setting=chosen, site=site, limit=limit, max_per_site=max_per_site
    )
    items = [
        HybridHit(
            chunk_id=r.chunk_id,
            document_id=r.page_id,
            version=r.version,
            url=r.url,
            site=r.site_key,
            title=r.title,
            heading_path=list(r.heading_path),
            text=r.text,
            fused_score=r.fused_score,
            keyword_rank=r.keyword_rank,
            keyword_score=r.keyword_score,
            vector_rank=r.vector_rank,
            vector_score=r.vector_score,
        )
        for r in results
    ]
    return HybridResults(query=q, setting=chosen, site=site, items=items)


# ---------------------------------------------------------------- /ask


class AskTurn(BaseModel):
    """An earlier exchange of the conversation, so a follow-up can be read in context."""

    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    mode: Literal["auto", "rag", "graph", "global"] = Field(
        "auto",
        description="auto: a model chooses from the question (the response's `route` says "
        "which and why); rag: hybrid retrieval over chunks; graph: the knowledge graph's facts "
        "around the question's entities, with their evidence, then hybrid retrieval; global: "
        "the reports of the graph's communities, for big-picture questions",
    )
    history: list[AskTurn] = Field(
        default_factory=list,
        max_length=10,
        description="Earlier turns, oldest first: a follow-up question is rewritten to stand "
        "alone before the search (the last 3 turns are used)",
    )
    progress_id: str | None = Field(
        None,
        pattern=r"^[A-Za-z0-9-]{8,64}$",
        description="A new random id (a UUID) chosen by the caller: while the answer is being "
        "made, GET /ask/progress/{progress_id} returns its steps so far",
    )
    site: str | None = Field(None, description="Only this site's pages (rag mode)")
    setting: str | None = Field(None, description=f"Chunking setting: {', '.join(SETTINGS)}")
    top_k: int = Field(8, ge=1, le=20, description="How many chunks the model is given")
    rerank: bool = Field(
        False, description="Re-order the fused top 30 with a cross-encoder before choosing top_k"
    )
    depth: int = Field(2, ge=1, le=3, description="Graph mode: hops from the question's entities")
    links: bool = Field(
        False, description="Graph mode: also walk LINKS_TO edges (links between stored pages)"
    )


class AskCitation(BaseModel):
    number: int = Field(description="The [n] in the answer")
    chunk_id: int
    document_id: int
    url: str
    title: str
    site: str
    heading_path: list[str]
    snippet: str


class AskSource(BaseModel):
    number: int = Field(description="Its number in the prompt (not the answer's)")
    chunk_id: int
    document_id: int
    version: int
    url: str
    title: str
    site: str
    heading_path: list[str]
    text: str
    fused_score: float
    keyword_rank: int | None
    keyword_score: float | None
    vector_rank: int | None
    vector_score: float | None
    rerank_score: float | None = Field(None, description="Cross-encoder score, when re-ranked")


class SubgraphEntity(BaseModel):
    id: int
    type: str
    name: str
    matched: str = Field(description="The question's words that named it, or 'embedding'")


class SubgraphNode(BaseModel):
    id: int
    type: str
    name: str
    key: str


class SubgraphEdge(BaseModel):
    id: int
    type: str
    source: int
    target: int
    qualifier: str = Field(description="RELATED_TO kind or WORKED_ON role")
    depth: int = Field(description="Hops from the nearest entity")


class Subgraph(BaseModel):
    entities: list[SubgraphEntity]
    edge_types: list[str] = Field(description="Edge types the walk followed")
    roles: list[str] = Field(description="WORKED_ON roles the walk kept (all when empty)")
    nodes: list[SubgraphNode]
    edges: list[SubgraphEdge]


class AskRoute(BaseModel):
    mode: Literal["rag", "graph", "global"] = Field(description="The way it was answered")
    reason: str = Field(description="Why, in one sentence")
    question: str = Field(
        "", description="The question as searched: a follow-up rewritten to stand alone"
    )
    by: Literal["model", "rule", "request"] = Field(
        description="model: the route model chose; rule: the fallback rule (no route model, "
        "it failed, or a site filter); request: the request named the mode"
    )
    model: str | None = Field(None, description="The route model, when it chose")


class AskStep(BaseModel):
    step: str = Field(
        description="route, embed, search, fuse, entities, walk, facts, prompt, answer or cite"
    )
    label: str
    at_ms: int = Field(description="Milliseconds since the question arrived at the worker")
    detail: dict[str, Any] = Field(description="The step's own figures")


class AskProgress(BaseModel):
    progress_id: str
    steps: list[AskStep]


class AskResponse(BaseModel):
    question: str
    mode: str = Field(description="rag, graph or global: the way it was answered")
    answer: str
    refused: bool = Field(description="True when the sources do not contain the answer")
    refusal_reason: Literal["no_sources", "not_in_sources", "uncited", "too_far"] | None
    citations: list[AskCitation]
    sources: list[AskSource] = Field(description="Every chunk the model was given")
    dropped_citations: list[int] = Field(description="Cited numbers that matched no source")
    model: str
    elapsed_ms: int
    subgraph: Subgraph | None = Field(None, description="Graph mode: the facts walked")
    route: AskRoute | None = Field(None, description="How rag or graph was chosen")
    trace: list[AskStep] = Field(
        default_factory=list, description="Every step of the answer, in order"
    )


@router.post("/ask", response_model=AskResponse)
def ask(_: CurrentUser, runner: RunnerDep, body: AskRequest) -> AskResponse:
    """Answer from the indexed pages only, citing each fact's source (URL and snippet)."""
    if body.setting is not None and body.setting not in SETTINGS:
        raise HTTPException(status_code=422, detail=f"unknown setting {body.setting!r}")
    request = body.model_dump()
    request["site"] = body.site or None
    try:
        return AskResponse.model_validate(runner.ask(request))
    except QueryUnavailable as exc:
        raise unavailable(exc) from None


@router.get("/ask/progress/{progress_id}", response_model=AskProgress)
def ask_progress(
    _: CurrentUser,
    runner: RunnerDep,
    progress_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9-]{8,64}$")],
) -> AskProgress:
    """The steps of an answer still being made (POST /ask with this progress_id).

    Empty until the worker starts; kept for 10 minutes. Poll it while waiting.
    """
    try:
        steps = runner.progress(progress_id)
    except QueryUnavailable as exc:
        raise unavailable(exc) from None
    return AskProgress(progress_id=progress_id, steps=[AskStep.model_validate(s) for s in steps])
