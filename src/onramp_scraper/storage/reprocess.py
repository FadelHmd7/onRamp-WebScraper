"""Clean every stored page again from its saved HTML, after a cleaning rule changed.

    docker compose exec worker python -m onramp_scraper.storage.reprocess [--site ann]

Nothing is downloaded: each active page's latest successful fetch is in
``fetches.html``. It goes through the same steps as a crawl (cleaning rules,
fields, links, validation, change detection), so a page whose cleaned content
differs gets a new version and a page that comes out the same does not.
Running it twice changes nothing the second time.

Phase 2 added cleaning rules (``headings``, ``line_lists``, more ``remove``
selectors) and link-following rules; this applies them to the Phase 1 data.
"""

import argparse
import sys
from dataclasses import dataclass, field

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from onramp_scraper.crawler.frontier import extract_links
from onramp_scraper.parsing import parse_html
from onramp_scraper.processing.clean import clean_site_page
from onramp_scraper.processing.document import InvalidDocument
from onramp_scraper.processing.fields import extract_cover, extract_fields
from onramp_scraper.sites import SiteConfig, load_sites
from onramp_scraper.storage.db import get_engine
from onramp_scraper.storage.models import Fetch, Page
from onramp_scraper.storage.versions import save_page
from onramp_scraper.storage.writes import save_links


@dataclass
class Report:
    checked: int = 0
    new_versions: int = 0
    unchanged: int = 0
    no_html: int = 0
    invalid: list[tuple[str, str]] = field(default_factory=list)  # (url, reason)


def reprocess_page(session: Session, site: SiteConfig, page: Page) -> str:
    """One page, in the caller's transaction. Returns new, unchanged or no-html."""
    fetch = session.scalars(
        select(Fetch)
        .where(Fetch.page_id == page.id, Fetch.html.is_not(None), Fetch.status_code == 200)
        .order_by(Fetch.fetched_at.desc())
        .limit(1)
    ).first()
    if fetch is None or not fetch.html:
        return "no-html"
    soup = parse_html(fetch.html)
    version_before = page.current_version
    saved = save_page(
        session,
        site=site,
        url=page.url,
        cleaned=clean_site_page(fetch.html, site),
        fields=extract_fields(soup, site.fields),
        crawled_at=fetch.fetched_at,
        etag=page.etag,
        last_modified=page.last_modified,
        crawl_id=fetch.crawl_id,
        fetch_id=fetch.id,
    )
    page.cover_url = extract_cover(soup, site.cover, page.url)
    # Whether the page moved to a new version, not ``saved.version_id`` or the
    # decision: for unchanged content from the same crawl, save_page takes us
    # for a re-delivered crawl job and reports the version that crawl stored.
    if saved.version_id is None or page.current_version == version_before:
        return "unchanged"
    save_links(session, saved.version_id, extract_links(soup, page.url, site.follow))
    return "new"


def reprocess(
    engine: Engine, sites: dict[str, SiteConfig], only: list[str] | None = None
) -> Report:
    """Every active page of the given sites, one transaction per page."""
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    keys = [key for key in sites if not only or key in only]
    with sessions() as session:
        page_ids = session.scalars(
            select(Page.id)
            .where(Page.site_key.in_(keys), Page.status == "active")
            .order_by(Page.id)
        ).all()
    report = Report()
    for page_id in page_ids:
        report.checked += 1
        try:
            with sessions.begin() as session:
                page = session.get_one(Page, page_id)
                outcome = reprocess_page(session, sites[page.site_key], page)
        except InvalidDocument as exc:
            report.invalid.append((str(page_id), exc.reason))
            continue
        if outcome == "new":
            report.new_versions += 1
        elif outcome == "unchanged":
            report.unchanged += 1
        else:
            report.no_html += 1
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", action="append", help="only this site (repeatable)")
    args = parser.parse_args(argv)
    report = reprocess(get_engine(), load_sites(), args.site)
    print(
        f"checked {report.checked} pages: {report.new_versions} new versions, "
        f"{report.unchanged} unchanged, {report.no_html} without saved HTML, "
        f"{len(report.invalid)} invalid"
    )
    for page_id, reason in report.invalid:
        print(f"  invalid: page {page_id}: {reason}")
    return 1 if report.invalid else 0


if __name__ == "__main__":
    sys.exit(main())
