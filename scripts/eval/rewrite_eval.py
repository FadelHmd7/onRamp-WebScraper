"""Follow-up questions rewritten from the conversation (C2), against the real route model.

    docker compose exec query-worker python scripts/eval/rewrite_eval.py [--out FILE]

Each case is a short conversation and a follow-up. A case passes when the
rewritten question names what the follow-up left out (``expect``), or, for a
question that already stands alone, when it comes back unchanged. One route
call per case (Groq ``openai/gpt-oss-20b``, a few hundred tokens each).
"""

import argparse
import json
from pathlib import Path
from typing import Any

from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import Settings
from onramp_scraper.rag.router import Turn, choose_route

CASES: list[dict[str, Any]] = [
    {
        "id": "F1", "what": "a pronoun for the work",
        "history": [("When did Dragon Ball Z first air?",
                     "Dragon Ball Z first aired on April 26, 1989 [1].")],
        "question": "Who directed it?", "expect": ["Dragon Ball Z"],
    },
    {
        "id": "F2", "what": "a pronoun for a person",
        "history": [("Who directed Dragon Ball Super: Broly?",
                     "Dragon Ball Super: Broly was directed by Tatsuya Nagamine [1].")],
        "question": "Which One Piece film did he also direct?", "expect": ["Tatsuya Nagamine"],
    },
    {
        "id": "F3", "what": "an elliptical follow-up",
        "history": [("What is One Piece's rating on ANN?",
                     "On Anime News Network One Piece is rated 8.6 (Very good) [1].")],
        "question": "And on aniSearch?", "expect": ["One Piece", "aniSearch"],
    },
    {
        "id": "F4", "what": "a pronoun for a sequel",
        "history": [("Tell me about Naruto Shippuden.",
                     "Naruto Shippuden is the sequel to Naruto; it first aired in 2007 [1].")],
        "question": "How many episodes does it have?", "expect": ["Naruto Shippuden"],
    },
    {
        "id": "F5", "what": "the first of two earlier subjects",
        "history": [("Who created Detective Conan?", "Gosho Aoyama created Detective Conan [1]."),
                    ("And One Piece?", "Eiichiro Oda created One Piece [1].")],
        "question": "Which studio animated the first one?", "expect": ["Detective Conan"],
    },
    {
        "id": "F6", "what": "a franchise-wide follow-up",
        "history": [("What does the Naruto franchise consist of?",
                     "The Naruto franchise includes Naruto (2002), Naruto Shippuden (2007), "
                     "Boruto and several films [1].")],
        "question": "Who are the key people behind it overall?", "expect": ["Naruto"],
    },
    {
        "id": "F7", "what": "a question that stands alone after another topic",
        "history": [("Who created Detective Conan?", "Gosho Aoyama created Detective Conan [1].")],
        "question": "Who composed the music for Dragon Ball Z: Lord Slug?", "unchanged": True,
    },
    {
        "id": "F8", "what": "a first question with nothing to resolve",
        "history": [],
        "question": "When did the Naruto TV series first air?", "unchanged": True,
    },
]  # fmt: skip


def passed(case: dict[str, Any], rewritten: str) -> bool:
    if case.get("unchanged"):
        return rewritten.strip().rstrip("?") == case["question"].strip().rstrip("?")
    return all(term.lower() in rewritten.lower() for term in case["expect"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--out", default="eval/results/rewrite.json")
    args = parser.parse_args()
    models = build_client(Settings())
    rows = []
    for case in CASES:
        history: list[Turn] = [{"question": q, "answer": a} for q, a in case["history"]]
        route = choose_route(models, case["question"], history=history)
        rewritten = route.question or case["question"]
        row = {"id": case["id"], "what": case["what"], "question": case["question"],
               "rewritten": rewritten, "mode": route.mode, "by": route.by,
               "passed": passed(case, rewritten)}  # fmt: skip
        rows.append(row)
        print(json.dumps(row), flush=True)
    summary = {"cases": len(rows), "passed": sum(r["passed"] for r in rows),
               "model": models.model_for("route")}  # fmt: skip
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1),
                              encoding="utf-8")  # fmt: skip
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
