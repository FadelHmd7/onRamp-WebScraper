"""Demo 5: an incremental re-crawl stores a new version of the one page that changed.

    uv run python scripts/demo/versions.py

Not a failure: the versioning demo. The test site's editable pages are crawled,
the Pricing page is edited, and an incremental crawl runs. Expected: the
unchanged pages answer 304 Not Modified (nothing is downloaded, no new
version), the edited page is fetched and gets a new version, and the old
version is still there.
"""

import json
import sys
import urllib.request

import _demo as demo

INDEX = f"{demo.TESTSITE}/editable"
PRICING = f"{demo.TESTSITE}/editable/pricing"
NEW_TEXT = "The basic plan now costs $19 per month."


def edit_pricing() -> None:
    url = f"{demo.TESTSITE_HOST}/_admin/editable/pricing"  # a fixed local http URL
    body = json.dumps({"title": "Pricing", "paragraphs": [NEW_TEXT]}).encode()
    request = urllib.request.Request(  # noqa: S310
        url, data=body, method="PUT", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=5):  # noqa: S310
        pass


def versions_of(url: str) -> int:
    rows = demo.sql(
        "SELECT count(*) FROM document_versions v JOIN pages p ON p.id = v.page_id "
        "WHERE p.url = :'url'",
        url=url,
    )
    return int(rows[0][0])


def counts(crawl_id: str) -> dict[str, int]:
    rows = demo.sql(
        "SELECT status, count(*) FROM crawl_urls WHERE crawl_id = :'crawl' GROUP BY status",
        crawl=crawl_id,
    )
    return {status: int(n) for status, n in rows}


def main() -> int:
    demo.title("Incremental re-crawl and versions")
    demo.ensure_workers(1)
    demo.reset_testsite()

    first = demo.start_crawl(INDEX, max_depth=1)
    demo.wait_crawl(first, timeout=120)
    before = versions_of(PRICING)
    demo.step(f"crawled the editable pages: {counts(first)}; Pricing has {before} version(s)")

    edit_pricing()
    demo.step(f'edited the Pricing page on the test site: "{NEW_TEXT}"')

    second = demo.cli(
        "start", "testsite", "--mode", "incremental", "--max-depth", "1", "--seed", INDEX
    )
    state = demo.wait_crawl(second, timeout=120)
    result = counts(second)
    row = demo.url_row(second, PRICING)
    after = versions_of(PRICING)
    demo.step(f"incremental crawl {state['status']}: {result}")
    demo.step(f"Pricing: {row.get('status')}, now {after} version(s)")

    return demo.verdict(
        {
            "the edited page was fetched again": row.get("status") == "fetched",
            "it got exactly one new version": after == before + 1,
            "every other page was unchanged (304, no new version)": result.get("fetched") == 1
            and result.get("unchanged", 0) >= 1,
            "nothing failed": not result.get("failed") and not result.get("dead"),
        }
    )


if __name__ == "__main__":
    sys.exit(main())
