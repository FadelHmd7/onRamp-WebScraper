"""Phase 2 retrieval: hybrid search over chunks (and, from R6, cited answers).

The query's embedding is computed by a worker (the ``query`` queue); the API
waits for it, then runs both searches in PostgreSQL. 503 when no worker
answers in time.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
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
    keyword_score: float | None = Field(description="ts_rank_cd of the keyword match")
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
    results = hybrid_search(session, q, vector, setting=chosen, site=site, limit=limit)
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
