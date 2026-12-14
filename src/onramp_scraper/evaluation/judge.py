"""LLM judge: grades a system answer against the checked reference answer."""

from typing import Literal

from pydantic import BaseModel, Field

from onramp_scraper.ai.client import ModelClient
from onramp_scraper.prompts import load

Verdict = Literal["correct", "partial", "incorrect"]


class JudgeVerdict(BaseModel):
    """What the judge model must return (sent to it as a JSON Schema)."""

    verdict: Verdict
    reason: str = Field(description="One sentence: which key facts are present, missing or wrong")


def judge_answer(models: ModelClient, question: str, expected: str, answer: str) -> JudgeVerdict:
    prompt = load("judge_answer").format(question=question, expected=expected, answer=answer)
    return models.complete_json(
        "judge", [{"role": "user", "content": prompt}], JudgeVerdict, purpose="eval:judge"
    )
