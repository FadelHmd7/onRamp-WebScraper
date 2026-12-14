"""The distance threshold (C3): what it refuses, and what it costs in recall.

    docker compose exec worker python scripts/eval/threshold.py [--threshold 0.60] [--out FILE]

For the 30 evaluation questions and 10 questions about something else, it
records the best vector similarity of any chunk (bge-small, cosine), and for
the evaluation questions Recall@5: whether one of the question's expected
source pages is in hybrid search's top 5, without and with the threshold.
No chat model is called. A question below the threshold is refused before
the answer model; the table shows that only the off-topic ones are.
"""

import argparse
import json
from pathlib import Path
from typing import Any

from sqlalchemy.orm import sessionmaker

from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import Settings
from onramp_scraper.rag.answer import too_far
from onramp_scraper.rag.retrieval import hybrid_search
from onramp_scraper.storage.db import get_engine

OFF_TOPIC = [
    "What is the capital of France?",
    "How do I bake sourdough bread at home?",
    "Who won the 2018 FIFA World Cup?",
    "What is the boiling point of water at sea level?",
    "Explain quantum entanglement in simple terms.",
    "Which laptop is best for programming?",
    "How tall is Mount Everest?",
    "Who wrote Pride and Prejudice?",
    "What is Apple's stock price today?",
    "How do I fix a flat bicycle tyre?",
]


def recall_at(found: list[str], expected: list[str], k: int = 5) -> float | None:
    if not expected:
        return None
    return 1.0 if set(found[:k]) & set(expected) else 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--questions", default="eval/questions.json")
    parser.add_argument("--threshold", type=float, default=None, help="default: MIN_SIMILARITY")
    parser.add_argument("--out", default="eval/results/threshold.json")
    args = parser.parse_args()
    settings = Settings()
    threshold = args.threshold if args.threshold is not None else settings.min_similarity
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))["questions"]
    cases = [(q["id"], q["category"], q["question"], q.get("sources", [])) for q in questions]
    cases += [(f"O{i:02}", "off_topic", q, []) for i, q in enumerate(OFF_TOPIC, 1)]
    models = build_client(settings)
    sessions = sessionmaker(bind=get_engine())
    rows: list[dict[str, Any]] = []
    with sessions() as session:
        for qid, category, question, expected in cases:
            vector = models.embed_query(question)
            plain = hybrid_search(session, question, vector, setting=settings.retrieval_setting,
                                  limit=8, max_per_site=4)  # fmt: skip
            stats: dict[str, Any] = {}
            gated = hybrid_search(session, question, vector, setting=settings.retrieval_setting,
                                  limit=8, max_per_site=4, min_similarity=threshold,
                                  stats=stats)  # fmt: skip
            refused = too_far(stats)
            row = {
                "id": qid, "category": category, "question": question,
                "best_similarity": stats.get("best_similarity"),
                "refused": refused,
                "recall5": recall_at([r.url for r in plain], expected),
                "recall5_threshold": None if refused and not expected
                else 0.0 if refused else recall_at([r.url for r in gated], expected),
                "dropped": stats.get("below_threshold"),
            }  # fmt: skip
            rows.append(row)
            print(json.dumps(row), flush=True)
    answerable = [r for r in rows if r["category"] != "off_topic"]
    off = [r for r in rows if r["category"] == "off_topic"]

    def mean(key: str) -> float:
        values = [r[key] for r in answerable if r[key] is not None]
        return round(sum(values) / len(values), 3) if values else 0.0

    summary = {
        "threshold": threshold,
        "embedding_model": models.embedding_model,
        "answerable": len(answerable),
        "answerable_refused": sum(r["refused"] for r in answerable),
        "off_topic": len(off),
        "off_topic_refused": sum(r["refused"] for r in off),
        "lowest_answerable": min(r["best_similarity"] or 0 for r in answerable),
        "highest_off_topic": max(r["best_similarity"] or 0 for r in off),
        "recall5": mean("recall5"),
        "recall5_threshold": mean("recall5_threshold"),
    }
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1),
                              encoding="utf-8")  # fmt: skip
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
