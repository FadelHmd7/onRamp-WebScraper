"""Per-question results and the per-category table.

- **Recall@5**: an expected source URL is among the first five sources the
  answer was given (the fused, quota-capped order of ``POST /ask``).
- **Correctness**: the judge's verdict; ``score`` counts partial as half.
  A refusal of an answerable question is incorrect.
- **Refusals**: for unanswerable questions, the share correctly refused (the
  spec's metric); for the others, the share wrongly refused.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from onramp_scraper.evaluation.questions import CATEGORIES, Category

RECALL_K = 5
Outcome = Literal["correct", "partial", "incorrect", "refused", "answered", "error"]
SCORES: dict[Outcome, float] = {"correct": 1.0, "partial": 0.5}


@dataclass(frozen=True)
class QuestionResult:
    id: str
    category: Category
    question: str
    expected_answer: str
    answer: str
    refused: bool
    outcome: Outcome  # judge verdict; for unanswerable questions: refused or answered
    recall_at_5: bool | None  # None for unanswerable questions
    source_urls: list[str] = field(default_factory=list)  # in the order the model got them
    cited_urls: list[str] = field(default_factory=list)
    judge_reason: str = ""
    elapsed_ms: int = 0
    error: str = ""
    answer_model: str = ""  # as the API reported it; a cached answer keeps its model

    @property
    def score(self) -> float:
        if self.category == "unanswerable":
            return 1.0 if self.outcome == "refused" else 0.0
        return SCORES.get(self.outcome, 0.0)


def recall_at_k(expected: Sequence[str], retrieved: Sequence[str], k: int = RECALL_K) -> bool:
    return bool(set(expected) & set(retrieved[:k]))


@dataclass(frozen=True)
class CategoryRow:
    category: str
    questions: int
    recall_at_5: float | None
    correct: float
    partial: float
    score: float
    refused: float  # unanswerable: correctly refused; otherwise: wrongly refused
    errors: int
    seconds: float  # mean answer time


def _share(results: Sequence[QuestionResult], outcome: Outcome) -> float:
    return sum(r.outcome == outcome for r in results) / len(results)


def _row(name: str, results: Sequence[QuestionResult]) -> CategoryRow:
    recalls = [r.recall_at_5 for r in results if r.recall_at_5 is not None]
    return CategoryRow(
        category=name,
        questions=len(results),
        recall_at_5=sum(recalls) / len(recalls) if recalls else None,
        correct=_share(results, "correct"),
        partial=_share(results, "partial"),
        score=sum(r.score for r in results) / len(results),
        refused=sum(r.refused for r in results) / len(results),
        errors=sum(r.outcome == "error" for r in results),
        seconds=sum(r.elapsed_ms for r in results) / len(results) / 1000,
    )


def summarize(results: Sequence[QuestionResult]) -> list[CategoryRow]:
    """One row per category present, then the answerable questions together, then all."""
    rows = [
        _row(category, [r for r in results if r.category == category])
        for category in CATEGORIES
        if any(r.category == category for r in results)
    ]
    answerable = [r for r in results if r.category != "unanswerable"]
    if answerable:
        rows.append(_row("answerable", answerable))
    if results:
        rows.append(_row("all", results))
    return rows


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.0%}"


def markdown_table(rows: Sequence[CategoryRow]) -> str:
    lines = [
        "| Category | n | Recall@5 | Correct | Partial | Score | Refused | Errors | Avg s |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in rows:
        lines.append(
            f"| {r.category} | {r.questions} | {_pct(r.recall_at_5)} | {_pct(r.correct)} "
            f"| {_pct(r.partial)} | {_pct(r.score)} | {_pct(r.refused)} | {r.errors} "
            f"| {r.seconds:.1f} |"
        )
    return "\n".join(lines)
