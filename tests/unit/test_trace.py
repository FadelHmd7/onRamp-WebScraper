"""The steps of an answer (rag/trace.py) and the RAG path that records them."""

import json
from typing import Any

import pytest

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.rag.answer import answer_from_sources, search_detail
from onramp_scraper.rag.retrieval import Retrieved
from onramp_scraper.rag.trace import (
    MemoryList,
    RedisProgress,
    Trace,
    read_progress,
    valid_progress_id,
)


def test_steps_are_kept_in_order_with_their_time_and_figures() -> None:
    ticks = iter([10.0, 10.25, 11.0])
    trace = Trace(clock=lambda: next(ticks))
    trace.step("route", "Chose RAG", mode="rag")
    trace.step("embed", "Turned the question into a vector", dimensions=384)
    assert [(s["step"], s["at_ms"]) for s in trace.steps] == [("route", 250), ("embed", 1000)]
    assert trace.steps[1]["detail"] == {"dimensions": 384}


def test_each_step_reaches_the_progress_list_at_once() -> None:
    store = MemoryList()
    trace = Trace(RedisProgress(store, "0b6c8c8e-5d0f-4f4f-9a64-1c4c1f4a7a10"))
    trace.step("route", "Chose GraphRAG", mode="graph")
    got = read_progress(store, "0b6c8c8e-5d0f-4f4f-9a64-1c4c1f4a7a10")
    assert [s["step"] for s in got] == ["route"]
    assert store.ttl == {"ask:progress:0b6c8c8e-5d0f-4f4f-9a64-1c4c1f4a7a10": 600}


def test_a_failing_sink_never_fails_the_answer() -> None:
    def broken(step: dict[str, Any]) -> None:
        raise ConnectionError("redis is down")

    trace = Trace(broken)
    trace.step("route", "Chose RAG")
    trace.step("embed", "Turned the question into a vector")
    assert len(trace.steps) == 2


@pytest.mark.parametrize("bad", ["short", "../../etc", "a" * 65, "id with spaces"])
def test_progress_ids_are_checked(bad: str) -> None:
    assert not valid_progress_id(bad)
    with pytest.raises(ValueError):
        RedisProgress(MemoryList(), bad)


def _source(n: int, site: str, keyword: int | None, vector: int | None) -> Retrieved:
    return Retrieved(
        n, n, 1, f"https://example.test/{n}", site, f"Page {n}", (f"Page {n}",),
        f"Page {n}\nNaruto first aired on 3 October 2002.", 0.03,
        keyword_rank=keyword, vector_rank=vector,
    )  # fmt: skip


def test_the_search_step_says_which_side_found_each_source() -> None:
    detail = search_detail([_source(1, "ann", 1, 2), _source(2, "anisearch", None, 1)])
    assert (detail["keyword"], detail["vector"], detail["both"]) == (1, 2, 1)
    assert detail["sites"] == {"ann": 1, "anisearch": 1}


def test_answering_records_the_prompt_the_answer_and_the_citation_check() -> None:
    chat = FakeChat([json.dumps({"answer": "On 3 October 2002 [1][9].", "refused": False})])
    models = ModelClient({"answer": chat}, FakeEmbedder(), MemoryLedger())
    trace = Trace()
    answer = answer_from_sources(models, "When did Naruto air?", [_source(1, "ann", 1, 1)],
                                 trace=trace)  # fmt: skip
    assert [s["step"] for s in trace.steps] == ["prompt", "answer", "cite"]
    prompt, _, cite = trace.steps
    assert prompt["detail"]["sources"] == 1 and prompt["detail"]["tokens"] > 0
    assert (cite["detail"]["kept"], cite["detail"]["dropped"]) == (1, 1)
    assert not answer.refused
