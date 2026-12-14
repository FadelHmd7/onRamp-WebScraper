"""Run the question set through the API, judge the answers, save the results.

Every API answer and every judge verdict is cached on disk, keyed by what
produced it (the request, or the question, answer and judge model), so a
re-run is free and gives the same table; ``refresh`` asks the API again.
Failures are not cached: a re-run retries them.
"""

import hashlib
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.ai.errors import ModelError, ModelRateLimited
from onramp_scraper.ai.factory import build_chat
from onramp_scraper.ai.ledger import MemoryLedger
from onramp_scraper.config import Settings
from onramp_scraper.evaluation.judge import JudgeVerdict, judge_answer
from onramp_scraper.evaluation.questions import Question
from onramp_scraper.evaluation.scoring import (
    Outcome,
    QuestionResult,
    markdown_table,
    recall_at_k,
    summarize,
)
from onramp_scraper.prompts import load

RETRY_STATUSES = {502, 503, 504}
JUDGE_PROMPT = load("judge_answer")  # in the verdict cache key: a new prompt re-judges
Judge = Callable[[str, str, str], JudgeVerdict]


class AskFailed(Exception):
    """The API gave no answer, even after retries."""


class AskClient(Protocol):
    def ask(self, payload: dict[str, Any]) -> dict[str, Any]: ...


class HttpAskClient:
    """POST /ask as a logged-in user; a 503 (model busy or no worker) is retried."""

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        timeout: float = 300.0,
        retries: int = 3,
        wait: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(base_url=base_url, timeout=timeout)
        self._credentials = {"username": username, "password": password}
        self._retries = retries
        self._wait = wait
        self._sleep = sleep
        self._token: str | None = None

    def _login(self) -> str:
        response = self._http.post("/auth/token", data=self._credentials)
        response.raise_for_status()
        self._token = str(response.json()["access_token"])
        return self._token

    def ask(self, payload: dict[str, Any]) -> dict[str, Any]:
        last = ""
        for attempt in range(self._retries + 1):
            token = self._token or self._login()
            response = self._http.post(
                "/ask", json=payload, headers={"Authorization": f"Bearer {token}"}
            )
            if response.status_code == 401:  # the token expired during a long run
                self._token = None
                continue
            if response.status_code == 200:
                return dict(response.json())
            last = f"{response.status_code}: {response.text[:300]}"
            if response.status_code not in RETRY_STATUSES or attempt == self._retries:
                break
            self._sleep(self._wait * (attempt + 1))
        raise AskFailed(last)


@dataclass(frozen=True)
class RunConfig:
    mode: str = "rag"
    setting: str | None = None  # None: the API's RETRIEVAL_SETTING
    top_k: int = 8
    rerank: bool = False
    links: bool = False  # graph mode: also walk link-table edges (G9)

    def payload(self, question: str) -> dict[str, Any]:
        body: dict[str, Any] = {"question": question, "mode": self.mode, "top_k": self.top_k}
        if self.setting:
            body["setting"] = self.setting
        if self.rerank:
            body["rerank"] = True
        if self.links:
            body["links"] = True
        return body

    @property
    def label(self) -> str:
        return (
            f"{self.mode}-{self.setting or 'default'}-k{self.top_k}"
            + ("-rerank" if self.rerank else "")
            + ("-links" if self.links else "")
        )


class Cache:
    """JSON files under ``root/kind/key.json``."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def get(self, kind: str, key: str) -> dict[str, Any] | None:
        path = self._root / kind / f"{key}.json"
        return dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None

    def put(self, kind: str, key: str, value: dict[str, Any]) -> None:
        path = self._root / kind / f"{key}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def digest(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))


def evaluate(
    questions: Sequence[Question],
    client: AskClient,
    judge: Judge,
    judge_name: str,
    config: RunConfig,
    cache: Cache,
    *,
    refresh: bool = False,
    log: Callable[[str], None] = print,
) -> list[QuestionResult]:
    results: list[QuestionResult] = []
    for q in questions:
        payload = config.payload(q.question)
        key = f"{q.id}-{digest(payload)}"
        response = None if refresh else cache.get("answers", key)
        if response is None:
            try:
                response = client.ask(payload)
            except (AskFailed, httpx.HTTPError) as exc:
                log(f"{q.id} error: {exc}")
                results.append(_failed(q, f"ask: {exc}"))
                continue
            cache.put("answers", key, response)
        result = _grade(q, response, judge, judge_name, cache)
        log(f"{q.id} {result.outcome:9} recall@5={result.recall_at_5} {result.elapsed_ms}ms")
        results.append(result)
    return results


def _failed(q: Question, error: str) -> QuestionResult:
    return QuestionResult(
        id=q.id,
        category=q.category,
        question=q.question,
        expected_answer=q.expected_answer,
        answer="",
        refused=False,
        outcome="error",
        recall_at_5=None if not q.answerable else False,
        error=error,
    )


def _grade(
    q: Question, response: dict[str, Any], judge: Judge, judge_name: str, cache: Cache
) -> QuestionResult:
    answer = str(response["answer"])
    refused = bool(response["refused"])
    sources = [str(s["url"]) for s in response["sources"]]
    reason, error = "", ""
    outcome: Outcome
    if not q.answerable:
        outcome = "refused" if refused else "answered"
    elif refused:
        outcome = "refused"
    else:
        key = f"{q.id}-{digest(q.question, q.expected_answer, answer, judge_name, JUDGE_PROMPT)}"
        verdict = cache.get("judge", key)
        if verdict is None:
            try:
                verdict = judge(q.question, q.expected_answer, answer).model_dump()
                cache.put("judge", key, verdict)
            except ModelError as exc:
                outcome, error = "error", f"judge: {exc}"
        if verdict is not None:
            outcome, reason = verdict["verdict"], str(verdict["reason"])
    return QuestionResult(
        id=q.id,
        category=q.category,
        question=q.question,
        expected_answer=q.expected_answer,
        answer=answer,
        refused=refused,
        outcome=outcome,
        recall_at_5=recall_at_k(q.sources, sources) if q.answerable else None,
        source_urls=sources,
        cited_urls=unique([str(c["url"]) for c in response["citations"]]),
        judge_reason=reason,
        elapsed_ms=int(response.get("elapsed_ms", 0)),
        error=error,
        answer_model=str(response.get("model", "")),
    )


# ---------------------------------------------------------------- judge model


class NoEmbedder:
    """The judge client never embeds; this keeps the model from being loaded."""

    model = "none"
    dim = 0

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise RuntimeError("the evaluation judge does not embed")


def build_judge(settings: Settings, *, retries: int = 3, wait: float = 20.0) -> tuple[Judge, str]:
    """The configured ``judge`` model, waiting and retrying when rate-limited."""
    chat = build_chat(settings, settings.judge_model)
    models = ModelClient({"judge": chat}, NoEmbedder(), MemoryLedger())

    def judge(question: str, expected: str, answer: str) -> JudgeVerdict:
        for attempt in range(retries + 1):
            try:
                return judge_answer(models, question, expected, answer)
            except ModelRateLimited:
                if attempt == retries:
                    raise
                time.sleep(wait * (attempt + 1))
        raise AssertionError("unreachable")

    return judge, models.model_for("judge")


# ---------------------------------------------------------------- output


def write_results(
    results: Sequence[QuestionResult],
    config: RunConfig,
    judge_name: str,
    out_dir: Path,
    label: str | None = None,
) -> tuple[Path, Path]:
    """``<label>.json`` (every question) and ``<label>.md`` (the table, then failures)."""
    name = label or config.label
    rows = summarize(results)
    answer_models = sorted({r.answer_model for r in results if r.answer_model})
    meta = {
        "label": name,
        "config": asdict(config),
        "answer_models": answer_models,
        "judge": judge_name,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out_dir / f"{name}.json", out_dir / f"{name}.md"
    json_path.write_text(
        json.dumps(
            {**meta, "summary": [asdict(r) for r in rows], "results": [asdict(r) for r in results]},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    misses = [r for r in results if r.score < 1]
    lines = [
        f"# Evaluation: {name}",
        "",
        f"Mode `{config.mode}`, setting `{config.setting or 'default'}`, top {config.top_k} "
        f"sources, re-ranking {'on' if config.rerank else 'off'}; answers by "
        f"`{', '.join(answer_models) or '?'}`, judge `{judge_name}`; "
        f"{meta['finished_at']}.",
        "",
        markdown_table(rows),
        "",
        "Score counts a partial answer as half. Refused: for unanswerable questions the share "
        "correctly refused, for the others the share wrongly refused.",
        "",
        "## Questions not fully correct",
        "",
        "| Id | Outcome | Recall@5 | Judge's reason |",
        "| --- | --- | --- | --- |",
    ]
    for r in misses:
        why = (r.error or r.judge_reason or "").replace("|", "/").replace("\n", " ")
        lines.append(f"| {r.id} | {r.outcome} | {r.recall_at_5} | {why} |")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, md_path
