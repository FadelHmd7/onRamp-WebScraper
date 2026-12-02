"""Fill in the cover image of pages stored before covers were recorded.

    docker compose exec worker python -m onramp_scraper.storage.covers

Workers save a page's cover as they crawl it (``writes.store_page``). Pages
stored earlier get theirs from the HTML already saved in ``fetches``: nothing
is downloaded and no version changes. Safe to run again: it only looks at
pages that still have no cover.
"""

import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from onramp_scraper.parsing import parse_html
from onramp_scraper.processing.fields import extract_cover
from onramp_scraper.sites import SiteConfig, load_sites
from onramp_scraper.storage.db import session_scope
from onramp_scraper.storage.models import Fetch, Page


def backfill(session: Session, sites: dict[str, SiteConfig]) -> tuple[int, int]:
    """Set ``cover_url`` from each page's latest saved HTML. Returns (checked, found)."""
    keys = [key for key, site in sites.items() if site.cover is not None]
    if not keys:
        return 0, 0
    pages = session.scalars(
        select(Page).where(Page.site_key.in_(keys), Page.cover_url.is_(None)).order_by(Page.id)
    ).all()
    found = 0
    for page in pages:
        html = session.scalar(
            select(Fetch.html)
            .where(Fetch.page_id == page.id, Fetch.html.is_not(None))
            .order_by(Fetch.fetched_at.desc())
            .limit(1)
        )
        if html is None:
            continue
        page.cover_url = extract_cover(parse_html(html), sites[page.site_key].cover, page.url)
        found += page.cover_url is not None
    return len(pages), found


def main() -> int:
    with session_scope() as session:
        checked, found = backfill(session, load_sites())
    print(f"checked {checked} pages without a cover; found {found}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
