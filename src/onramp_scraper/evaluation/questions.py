"""The Part B question set (``eval/questions.json``)."""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Category = Literal["single_fact", "multi_source", "multi_hop", "listing", "unanswerable"]
CATEGORIES: tuple[Category, ...] = (
    "single_fact",
    "multi_source",
    "multi_hop",
    "listing",
    "unanswerable",
)
DEFAULT_PATH = Path("eval/questions.json")


class Question(BaseModel):
    id: str
    category: Category
    question: str
    expected_answer: str
    sources: list[str]
    checked: str

    @property
    def answerable(self) -> bool:
        return self.category != "unanswerable"


def load_questions(path: Path = DEFAULT_PATH) -> list[Question]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Question.model_validate(q) for q in data["questions"]]
