"""Which questions' graph-mode sources exceed the token budget (no chat model calls).

docker compose exec worker python scripts/eval/graph_budget.py
"""

import json
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import Settings
from onramp_scraper.graph.retrieval import (
    CONTEXT_TOKENS,
    GRAPH_TOKENS,
    graph_sources,
    subgraph,
)
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import hybrid_search
from onramp_scraper.storage.db import get_engine

QUESTIONS = Path(__file__).resolve().parents[2] / "eval" / "questions.json"


def main() -> None:
    models = build_client(Settings())
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    with sessionmaker(bind=get_engine())() as session:
        for q in questions:
            vector = models.embed_query(q["question"])
            graph = subgraph(session, q["question"], vector)
            found = graph_sources(session, graph, setting="small", max_pages=8)[:16]
            extra = hybrid_search(session, q["question"], vector, setting="small", limit=8)
            graph_cost = sum(count_tokens(s.text) for s in found)
            extra_cost = sum(count_tokens(s.text) for s in extra)
            over = graph_cost > GRAPH_TOKENS or graph_cost + extra_cost > CONTEXT_TOKENS
            print(f"{q['id']}\t{graph_cost}\t{extra_cost}\t{'OVER' if over else ''}")


if __name__ == "__main__":
    main()
