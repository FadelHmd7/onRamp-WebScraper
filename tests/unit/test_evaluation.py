"""B2: the evaluation runner with a fake API and a fake judge."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelUnavailable
from onramp_scraper.ai.fake import FakeChat, FakeEmbedder
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.evaluation.judge import JudgeVerdict, judge_answer
from onramp_scraper.evaluation.questions import Question, load_questions
from onramp_scraper.evaluation.runner import (
    AskFailed,
    Cache,
    HttpAskClient,
    RunConfig,
    evaluate,
    write_results,
)
from onramp_scraper.evaluation.scoring import recall_at_k, summarize

GOOD = "https://site/good"


def question(id: str, category: str = "single_fact", sources: list[str] | None = None) -> Question:
    return Question(
        id=id,
        category=category,  # type: ignore[arg-type]
        question=f"question {id}?",
        expected_answer="the reference",
        sources=[GOOD] if sources is None else sources,
        checked="checked against the stored page",
    )


def response(answer: str = "an answer [1]", refused: bool = False, urls: list[str] | None = None,
             cited: list[str] | None = None) -> dict[str, Any]:  # fmt: skip
    urls = urls if urls is not None else [GOOD]
    return {
        "answer": answer,
        "refused": refused,
        "sources": [{"url": u} for u in urls],
        "citations": [{"url": u} for u in (cited if cited is not None else urls[:1])],
        "elapsed_ms": 1500,
        "model": "fake:answer",
    }


class FakeApi:
    def __init__(self, replies: dict[str, dict[str, Any] | Exception]) -> None:
        self.replies = replies
        self.calls: list[dict[str, Any]] = []

    def ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(payload)
        reply = self.replies[payload["question"]]
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeJudge:
    def __init__(self, verdict: str = "correct") -> None:
        self.verdict = verdict
        self.calls = 0

    def __call__(self, question: str, expected: str, answer: str) -> JudgeVerdict:
        self.calls += 1
        return JudgeVerdict(verdict=self.verdict, reason="because")  # type: ignore[arg-type]


def run(questions: list[Question], api: FakeApi, judge: FakeJudge, tmp_path: Path,
        **kw: Any) -> list[Any]:  # fmt: skip
    return evaluate(questions, api, judge, "fake:judge", RunConfig(), Cache(tmp_path),
                    log=lambda line: None, **kw)  # fmt: skip


def test_recall_at_5_looks_at_the_first_five_sources_only() -> None:
    assert recall_at_k([GOOD], ["a", "b", "c", "d", GOOD])
    assert not recall_at_k([GOOD], ["a", "b", "c", "d", "e", GOOD])
    assert recall_at_k(["x", GOOD], [GOOD])  # any expected source counts


def test_answers_are_judged_and_unanswerable_ones_scored_by_refusal(tmp_path: Path) -> None:
    qs = [question("S1"), question("U1", "unanswerable", []), question("U2", "unanswerable", [])]
    api = FakeApi({
        "question S1?": response(),
        "question U1?": response("not in the sources", refused=True, urls=[]),
        "question U2?": response("made up [1]"),
    })  # fmt: skip
    judge = FakeJudge()
    results = {r.id: r for r in run(qs, api, judge, tmp_path)}
    assert (results["S1"].outcome, results["S1"].recall_at_5, results["S1"].score) == (
        "correct", True, 1.0)  # fmt: skip
    assert (results["U1"].outcome, results["U1"].score, results["U1"].recall_at_5) == (
        "refused", 1.0, None)  # fmt: skip
    assert (results["U2"].outcome, results["U2"].score) == ("answered", 0.0)
    assert judge.calls == 1  # unanswerable questions are not judged


def test_a_refused_answerable_question_is_wrong_without_asking_the_judge(tmp_path: Path) -> None:
    judge = FakeJudge()
    [result] = run([question("S1")], FakeApi({"question S1?": response(refused=True)}), judge,
                   tmp_path)  # fmt: skip
    assert (result.outcome, result.score, judge.calls) == ("refused", 0.0, 0)


def test_a_rerun_uses_the_cache_and_refresh_asks_again(tmp_path: Path) -> None:
    qs = [question("S1")]
    api, judge = FakeApi({"question S1?": response()}), FakeJudge()
    first = run(qs, api, judge, tmp_path)
    second = run(qs, api, judge, tmp_path)
    assert first == second and len(api.calls) == 1 and judge.calls == 1
    run(qs, api, judge, tmp_path, refresh=True)
    assert len(api.calls) == 2 and judge.calls == 1  # same answer: the verdict is cached


def test_failures_are_recorded_and_not_cached(tmp_path: Path) -> None:
    qs = [question("S1")]
    api = FakeApi({"question S1?": AskFailed("503: no worker")})
    [result] = run(qs, api, FakeJudge(), tmp_path)
    assert result.outcome == "error" and "no worker" in result.error
    api.replies["question S1?"] = response()
    [again] = run(qs, api, FakeJudge(), tmp_path)
    assert again.outcome == "correct"


def test_a_failing_judge_is_an_error_and_retried_next_run(tmp_path: Path) -> None:
    class Down(FakeJudge):
        def __call__(self, question: str, expected: str, answer: str) -> JudgeVerdict:
            raise ModelUnavailable("judge down")

    qs = [question("S1")]
    api = FakeApi({"question S1?": response()})
    [result] = run(qs, api, Down(), tmp_path)
    assert result.outcome == "error" and "judge down" in result.error
    [again] = run(qs, api, FakeJudge("partial"), tmp_path)
    assert (again.outcome, again.score, len(api.calls)) == ("partial", 0.5, 1)


def test_summary_rows_and_written_files(tmp_path: Path) -> None:
    qs = [question("S1"), question("S2", sources=["https://other"]),
          question("U1", "unanswerable", [])]  # fmt: skip
    api = FakeApi({
        "question S1?": response(),
        "question S2?": response(),
        "question U1?": response("no", refused=True, urls=[]),
    })  # fmt: skip
    results = run(qs, api, FakeJudge("partial"), tmp_path)
    rows = {r.category: r for r in summarize(results)}
    assert rows["single_fact"].recall_at_5 == 0.5 and rows["single_fact"].score == 0.5
    assert rows["unanswerable"].refused == 1.0 and rows["unanswerable"].recall_at_5 is None
    assert rows["all"].questions == 3 and rows["all"].score == pytest.approx(2 / 3)

    json_path, md_path = write_results(results, RunConfig(), "fake:judge", tmp_path / "out")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["label"] == "rag-default-k8" and len(data["results"]) == 3
    assert data["answer_models"] == ["fake:answer"]
    table = md_path.read_text(encoding="utf-8")
    assert "| single_fact | 2 | 50% |" in table and "| S1 | partial |" in table


def test_config_payload_sends_only_what_is_set() -> None:
    assert RunConfig().payload("q?") == {"question": "q?", "mode": "rag", "top_k": 8}
    config = RunConfig(setting="large", rerank=True)
    assert config.payload("q?")["setting"] == "large" and config.payload("q?")["rerank"] is True
    assert config.label == "rag-large-k8-rerank"


def test_http_client_logs_in_and_retries_a_busy_api() -> None:
    statuses = iter([503, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return httpx.Response(200, json={"access_token": "t"})
        assert request.headers["Authorization"] == "Bearer t"
        status = next(statuses)
        return httpx.Response(
            status, json={"answer": "ok"} if status == 200 else {"detail": "busy"}
        )

    waits: list[float] = []
    client = HttpAskClient("http://api", "viewer", "pw", wait=1, sleep=waits.append)
    client._http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))
    assert client.ask({"question": "q?"}) == {"answer": "ok"}
    assert waits == [1]


def test_http_client_gives_up_on_a_client_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/token":
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(422, json={"detail": "bad"})

    client = HttpAskClient("http://api", "viewer", "pw", sleep=lambda s: None)
    client._http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))
    with pytest.raises(AskFailed, match="422"):
        client.ask({"question": "q?"})


def test_the_judge_prompt_carries_the_reference_and_parses_the_verdict() -> None:
    chat = FakeChat([json.dumps({"verdict": "partial", "reason": "one site missing"})])
    models = ModelClient({"judge": chat}, FakeEmbedder(), MemoryLedger())
    verdict = judge_answer(models, "Compare?", "ANN 7.9; aniSearch 4.18", "ANN 7.9 [1]")
    assert verdict.verdict == "partial"
    prompt = chat.calls[0][0][0]["content"]
    assert "REFERENCE ANSWER: ANN 7.9; aniSearch 4.18" in prompt
    assert "SYSTEM ANSWER: ANN 7.9 [1]" in prompt


def test_the_real_question_file_loads() -> None:
    assert len(load_questions(Path(__file__).parents[2] / "eval" / "questions.json")) == 30


def test_a_new_judge_prompt_judges_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import onramp_scraper.evaluation.runner as runner

    qs = [question("S1")]
    api, judge = FakeApi({"question S1?": response()}), FakeJudge()
    run(qs, api, judge, tmp_path)
    monkeypatch.setattr(runner, "JUDGE_PROMPT", "a revised prompt")
    run(qs, api, judge, tmp_path)
    assert judge.calls == 2 and len(api.calls) == 1  # the answer still comes from the cache
