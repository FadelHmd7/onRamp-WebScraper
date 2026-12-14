"""B1: eval/questions.json has the Part B shape, counts and checked sources.

The URL check reads the real crawled database, so it runs only when
EVAL_DATABASE_URL points at it (the compose database, read only):
EVAL_DATABASE_URL=postgresql://scraper:scraper@127.0.0.1:5432/scraper
"""

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

QUESTIONS = Path(__file__).parents[2] / "eval" / "questions.json"
COUNTS = {"single_fact": 10, "multi_source": 6, "multi_hop": 8, "listing": 2, "unanswerable": 4}
SITES = (
    "https://www.animenewsnetwork.com/encyclopedia/",
    "https://www.anisearch.com/anime/",
    "https://anichart.net/",
)


def questions() -> list[dict[str, Any]]:
    return list(json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"])


def test_counts_per_category() -> None:
    assert Counter(q["category"] for q in questions()) == COUNTS


def test_every_question_is_complete_and_checked() -> None:
    ids = [q["id"] for q in questions()]
    assert len(ids) == len(set(ids)) == 30
    for q in questions():
        assert set(q) == {"id", "category", "question", "expected_answer", "sources", "checked"}
        assert q["question"].strip() and q["expected_answer"].strip(), q["id"]
        assert len(q["checked"]) > 20, q["id"]  # says where the fact was found


def test_sources_are_our_pages_and_only_unanswerable_has_none() -> None:
    for q in questions():
        if q["category"] == "unanswerable":
            assert q["sources"] == [], q["id"]
            continue
        assert q["sources"], q["id"]
        assert all(url.startswith(SITES) for url in q["sources"]), q["id"]
        if q["category"] in ("multi_source", "multi_hop"):
            assert len(set(q["sources"])) >= 2, q["id"]


@pytest.mark.eval
@pytest.mark.skipif(not os.environ.get("EVAL_DATABASE_URL"), reason="needs EVAL_DATABASE_URL")
def test_every_source_url_is_a_stored_active_page() -> None:
    from sqlalchemy import create_engine, text

    urls = {url for q in questions() for url in q["sources"]}
    engine = create_engine(os.environ["EVAL_DATABASE_URL"])
    with engine.connect() as conn:
        found = set(
            conn.scalars(
                text("SELECT url FROM pages WHERE status = 'active' AND url = ANY(:urls)"),
                {"urls": sorted(urls)},
            )
        )
    assert urls - found == set()
