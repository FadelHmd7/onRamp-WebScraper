"""Indexing progress for the dashboard (U3): the index queue, chunks, the graph
and what the models have cost.

Counts are exact (``count(*)``); on this corpus (a few hundred thousand rows)
each takes milliseconds, so the dashboard can poll them.
"""

from collections.abc import Callable
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from onramp_scraper.api.deps import CurrentUser, SessionDep
from onramp_scraper.config import get_settings
from onramp_scraper.queue_stats import QueueDepth, queue_depth

router = APIRouter(prefix="/stats", tags=["stats"])


def get_index_queue_probe() -> Callable[[], QueueDepth]:
    settings = get_settings()
    return lambda: queue_depth(settings, "index")


class IndexQueue(BaseModel):
    ready: int = Field(description="Index jobs waiting for a worker")
    unacked: int = Field(description="Index jobs being worked on")
    backlog: int
    consumers: int


class ChunkCount(BaseModel):
    setting: str
    chunks: int
    versions: int = Field(description="Document versions chunked with this setting")


class GraphSize(BaseModel):
    nodes: int
    edges: int
    evidence: int
    llm_evidence: int = Field(description="Evidence rows written by the extraction model")
    rejected: int = Field(description="LLM answers or facts rejected by validation")


class ModelUse(BaseModel):
    purpose: str = Field(description="embed:chunks, extract:graph, answer:rag, ...")
    calls: int
    failed: int
    tokens_in: int
    tokens_out: int
    cost_usd: float


class IndexStats(BaseModel):
    queue: IndexQueue | None = Field(description="Null when RabbitMQ cannot be asked")
    current_versions: int = Field(description="Active pages: one current version each")
    chunks: list[ChunkCount]
    graph: GraphSize
    models: list[ModelUse] = Field(description="Every model call so far, by purpose")
    cost_usd: float = Field(description="Total cost of every call (0 on free tiers)")
    calls_today: int = Field(description="Model calls in the last 24 hours")


@router.get("/index", response_model=IndexStats)
def index_stats(
    _: CurrentUser,
    session: SessionDep,
    probe: Annotated[Callable[[], QueueDepth], Depends(get_index_queue_probe)],
) -> IndexStats:
    """How far indexing has come: queue, chunks per setting, graph size, model use."""
    try:
        depth: QueueDepth | None = probe()
    except Exception:  # RabbitMQ down or unreachable: the rest still answers
        depth = None
    current = session.scalar(text("SELECT count(*) FROM pages WHERE status = 'active'")) or 0
    chunks = session.execute(
        text(
            "SELECT setting, count(*), count(DISTINCT version_id) FROM chunks "
            "GROUP BY setting ORDER BY setting"
        )
    ).all()
    graph = session.execute(
        text(
            "SELECT (SELECT count(*) FROM kg_node), (SELECT count(*) FROM kg_edge), "
            "(SELECT count(*) FROM kg_evidence), "
            "(SELECT count(*) FROM kg_evidence WHERE source = 'llm'), "
            "(SELECT count(*) FROM kg_rejections)"
        )
    ).one()
    models = session.execute(
        text(
            "SELECT purpose, count(*), count(*) FILTER (WHERE NOT ok), "
            "coalesce(sum(tokens_in), 0), coalesce(sum(tokens_out), 0), "
            "coalesce(sum(cost_usd), 0) FROM model_calls GROUP BY purpose ORDER BY purpose"
        )
    ).all()
    today = session.scalar(
        text("SELECT count(*) FROM model_calls WHERE called_at > now() - interval '24 hours'")
    )
    uses = [
        ModelUse(
            purpose=p, calls=c, failed=f, tokens_in=int(i), tokens_out=int(o),
            cost_usd=float(Decimal(cost)),
        )
        for p, c, f, i, o, cost in models
    ]  # fmt: skip
    return IndexStats(
        queue=IndexQueue(
            ready=depth.ready,
            unacked=depth.unacked,
            backlog=depth.backlog,
            consumers=depth.consumers,
        )
        if depth is not None
        else None,
        current_versions=int(current),
        chunks=[ChunkCount(setting=s, chunks=c, versions=v) for s, c, v in chunks],
        graph=GraphSize(
            nodes=graph[0],
            edges=graph[1],
            evidence=graph[2],
            llm_evidence=graph[3],
            rejected=graph[4],
        ),
        models=uses,
        cost_usd=round(sum(u.cost_usd for u in uses), 6),
        calls_today=int(today or 0),
    )
