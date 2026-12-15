"""The dead-letter queue: crawl and indexing jobs that failed every attempt (admin only)."""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from onramp_scraper.api.deps import AdminUser, SessionDep, crawl_context
from onramp_scraper.api.schemas import Page, SmallRowId
from onramp_scraper.storage import crawls as crawl_store
from onramp_scraper.storage import dead_letters as store
from onramp_scraper.storage.models import Crawl
from onramp_scraper.storage.models import DeadLetter as DeadLetterRow
from onramp_scraper.worker.pipeline import CrawlContext
from onramp_scraper.worker.runs import CrawlCancelled, retry_dead_letter

router = APIRouter(prefix="/dlq", tags=["dead-letter queue"])

Status = Literal["dead", "retried", "resolved"]
Kind = Literal["crawl", "index"]


class DeadLetter(BaseModel):
    id: int
    kind: Kind = Field(
        description="crawl: a URL in a crawl; index: chunking and embedding a document version"
    )
    crawl_id: uuid.UUID | None = Field(description="The crawl, for a crawl job")
    version_id: int | None = Field(description="The document version, for an indexing job")
    site: str
    url: str
    depth: int
    attempts: int = Field(description="Attempts made before it was given up")
    last_error: str
    last_status: int | None = Field(description="The last HTTP status, if a response came")
    status: Status = Field(
        description="dead: waiting for an admin; retried: sent again; resolved: the retry worked"
    )
    failed_at: datetime
    retried_at: datetime | None
    crawl_status: str | None = Field(
        description="Its crawl's status (a cancelled crawl is 'failed'); none for an indexing job"
    )
    retryable: bool = Field(description="dead, and its crawl (if any) was not cancelled")


def _out(row: DeadLetterRow, crawl_status: str | None) -> DeadLetter:
    return DeadLetter(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]  # checked by a database constraint
        crawl_id=row.crawl_id,
        version_id=row.version_id,
        site=row.site_key,
        url=row.url,
        depth=row.depth,
        attempts=row.attempts,
        last_error=row.last_error,
        last_status=row.last_status,
        status=row.status,  # type: ignore[arg-type]  # checked by a database constraint
        failed_at=row.failed_at,
        retried_at=row.retried_at,
        crawl_status=crawl_status,
        retryable=row.status == "dead" and crawl_status != crawl_store.CANCELLED,
    )


def _crawl_statuses(session: Session, rows: list[DeadLetterRow]) -> dict[uuid.UUID, str]:
    ids = {r.crawl_id for r in rows if r.crawl_id is not None}
    if not ids:
        return {}
    found = session.execute(select(Crawl.id, Crawl.status).where(Crawl.id.in_(ids)))
    return {crawl_id: crawl_status for crawl_id, crawl_status in found}


@router.get("", response_model=Page[DeadLetter])
def list_dead_letters(
    _: AdminUser,
    session: SessionDep,
    dlq_status: Annotated[Status, Query(alias="status")] = "dead",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[DeadLetter]:
    """Failed jobs, most recent first. By default only those waiting for a retry."""
    rows, total = store.list_dead(session, dlq_status, limit, offset)
    statuses = _crawl_statuses(session, rows)
    items = [_out(r, statuses.get(r.crawl_id) if r.crawl_id else None) for r in rows]
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/{dead_letter_id}/retry", status_code=status.HTTP_202_ACCEPTED, response_model=DeadLetter
)
def retry(
    dead_letter_id: SmallRowId,
    _: AdminUser,
    session: SessionDep,
    ctx: Annotated[CrawlContext, Depends(crawl_context)],
) -> DeadLetter:
    """Send a failed job again, with fresh attempts: a crawl job in its original
    crawl, an indexing job for its document version.

    On success its status becomes "resolved"; if it fails every attempt again,
    it returns to "dead". 409 if it is not waiting (already retried or resolved),
    or if its crawl was cancelled (the job would be dropped without running).
    """
    row = session.get(DeadLetterRow, dead_letter_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such dead letter")
    try:
        sent = retry_dead_letter(ctx, dead_letter_id)
    except CrawlCancelled as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Not in the queue: its status is {row.status!r}",
        )
    session.expire_all()  # the retry committed in its own transaction
    refreshed = session.get(DeadLetterRow, dead_letter_id)
    if refreshed is None:  # cannot happen: rows are never deleted
        raise HTTPException(status_code=404, detail="No such dead letter")
    crawl_id = refreshed.crawl_id
    return _out(
        refreshed, _crawl_statuses(session, [refreshed]).get(crawl_id) if crawl_id else None
    )
