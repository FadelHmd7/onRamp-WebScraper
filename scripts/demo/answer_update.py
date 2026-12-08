"""Demo 6 (Phase 2, H2): a changed page changes the answer.

    uv run python scripts/demo/answer_update.py

The test site's editable pages are crawled and indexed, and the same
question is asked before and after the Pricing page is edited. Expected: the
first answer says $10 and cites the Pricing page; after the edit, an
incremental crawl stores a new version, the index job replaces the page's
chunks, and the answer says $19 with the same citation. The old version's
chunks are gone. (Test-site pages carry no graph facts; that a new version
removes old edges is shown by tests/integration/test_graph_jobs.py.)
Needs the stack running and a query worker with a model key.
"""

import json
import sys
import urllib.parse
import urllib.request
from typing import Any

import _demo as demo

INDEX = f"{demo.TESTSITE}/editable"
PRICING = f"{demo.TESTSITE}/editable/pricing"
OLD_TEXT, NEW_TEXT = "$10", "$19"
QUESTION = "How much does the basic plan cost per month?"
USER = ("admin", "admin-dev-password")  # the dev login (README)


def edit_pricing() -> None:
    url = f"{demo.TESTSITE_HOST}/_admin/editable/pricing"  # a fixed local http URL
    body = json.dumps(
        {"title": "Pricing", "paragraphs": [f"The basic plan now costs {NEW_TEXT} per month."]}
    ).encode()
    request = urllib.request.Request(  # noqa: S310
        url, data=body, method="PUT", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=5):  # noqa: S310
        pass


def ask(question: str) -> dict[str, Any]:
    form = urllib.parse.urlencode({"username": USER[0], "password": USER[1]}).encode()
    with urllib.request.urlopen(f"{demo.API}/auth/token", data=form, timeout=10) as r:  # noqa: S310
        token = json.load(r)["access_token"]
    body = json.dumps({"question": question, "site": "testsite"}).encode()
    request = urllib.request.Request(  # noqa: S310
        f"{demo.API}/ask",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(request, timeout=200) as r:  # noqa: S310
        return dict(json.load(r))


def current_version() -> tuple[str, str]:
    """The Pricing page's current version: (id, number)."""
    rows = demo.sql(
        "SELECT d.id, d.version FROM pages p JOIN document_versions d "
        "ON d.page_id = p.id AND d.version = p.current_version WHERE p.url = :'url'",
        url=PRICING,
    )
    return (rows[0][0], rows[0][1]) if rows else ("", "")


def chunks_of(version_id: str) -> int:
    rows = demo.sql("SELECT count(*) FROM chunks WHERE version_id = :'v'", v=version_id)
    return int(rows[0][0])


def crawl_and_index(*args: str) -> tuple[str, str]:
    crawl = demo.cli("start", "testsite", *args, "--max-depth", "1", "--seed", INDEX)
    demo.wait_crawl(crawl, timeout=180)
    version_id, number = current_version()
    demo.wait_for(lambda: chunks_of(version_id) > 0, 300, "the index job")
    return version_id, number


def show(label: str, answer: dict[str, Any]) -> list[str]:
    cited = [c["url"] for c in answer.get("citations", [])]
    demo.step(f"{label}: {answer.get('answer', '')!r}")
    demo.step(f"  cites {cited or 'nothing'}{'  (refused)' if answer.get('refused') else ''}")
    return cited


def main() -> int:
    demo.title("A changed page changes the answer")
    demo.ensure_workers(1)
    demo.reset_testsite()

    old_id, old_number = crawl_and_index()
    demo.step(f"Pricing crawled and indexed: version {old_number}, {chunks_of(old_id)} chunk(s)")
    before = ask(QUESTION)
    cited_before = show("before", before)

    edit_pricing()
    demo.step(f'edited the Pricing page: "The basic plan now costs {NEW_TEXT} per month."')
    new_id, new_number = crawl_and_index("--mode", "incremental")
    demo.step(f"re-crawled: version {new_number}, {chunks_of(new_id)} chunk(s)")
    after = ask(QUESTION)
    cited_after = show("after", after)
    old_left = chunks_of(old_id)
    demo.step(f"chunks left from version {old_number}: {old_left}")

    return demo.verdict(
        {
            f"the first answer says {OLD_TEXT} and cites Pricing": OLD_TEXT in before["answer"]
            and PRICING in cited_before,
            "the page got a new version": new_id != old_id,
            f"the second answer says {NEW_TEXT} and cites Pricing": NEW_TEXT in after["answer"]
            and PRICING in cited_after,
            "the old version's chunks are gone": old_left == 0,
        }
    )


if __name__ == "__main__":
    sys.exit(main())
