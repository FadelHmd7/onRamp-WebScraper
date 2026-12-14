"""Tokens GraphRAG's prompt spends on graph facts, as sentences and as TOON (A1).

    docker compose exec worker python scripts/eval/toon_tokens.py [--out FILE]

For each of the 30 evaluation questions, the walk and its evidence pages are
built once (no chat model calls), and the facts written both ways:

- ``lines``: one sentence per fact, how the prompt read before TOON;
- ``toon``: one TOON table per page (``rag/toon.py``).

It reports the tokens of every facts source, and how many facts fit in the
graph budget (``GRAPH_TOKENS``) each way: what TOON saves is spent on more
facts, since the budget, not the facts, is what limits a graph prompt.
Tokens are counted with tiktoken's ``o200k_base`` (the tokenizer of the answer
model, gpt-oss) when it is installed, and with the project's estimate
(``count_tokens``) always.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy.orm import sessionmaker

from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import Settings
from onramp_scraper.graph.retrieval import GRAPH_TOKENS, fit_budget, graph_sources, subgraph
from onramp_scraper.rag.answer import format_sources
from onramp_scraper.rag.chunker import count_tokens
from onramp_scraper.rag.retrieval import Retrieved
from onramp_scraper.storage.db import get_engine

QUESTIONS = Path(__file__).resolve().parents[2] / "eval" / "questions.json"


def tokenizer() -> tuple[str, Callable[[str], int]]:
    try:
        import tiktoken
    except ImportError:
        return "estimate", count_tokens
    enc = tiktoken.get_encoding("o200k_base")
    return "o200k_base", lambda text: len(enc.encode(text))


def facts_in(sources: list[Retrieved]) -> int:
    """Facts in the facts sources: table rows or sentence lines."""
    total = 0
    for s in sources:
        if s.chunk_id != 0:
            continue
        lines = s.text.split("\n")[1:]
        total += sum(1 for line in lines if line.startswith("- ") or line.startswith("  "))
    return total


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, help="write the rows as JSON too")
    args = parser.parse_args()
    name, tokens = tokenizer()
    models = build_client(Settings())
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    rows: list[dict[str, Any]] = []
    with sessionmaker(bind=get_engine())() as session:
        for q in questions:
            vector = models.embed_query(q["question"])
            graph = subgraph(session, q["question"], vector)
            row: dict[str, Any] = {"id": q["id"], "category": q["category"]}
            for way in ("lines", "toon"):
                found = graph_sources(session, graph, setting="small", max_pages=8, facts=way)
                facts = [s for s in found[:16] if s.chunk_id == 0]
                kept = fit_budget(found[:16], GRAPH_TOKENS)
                row[f"{way}_tokens"] = sum(tokens(s.text) for s in facts)
                row[f"{way}_estimate"] = sum(count_tokens(s.text) for s in facts)
                row[f"{way}_facts"] = facts_in(facts)
                row[f"{way}_facts_in_budget"] = facts_in(kept)
                row[f"{way}_prompt_tokens"] = tokens(format_sources(kept))
            rows.append(row)
            print(
                f"{q['id']}\tfacts {row['lines_facts']}\t"
                f"lines {row['lines_tokens']}\ttoon {row['toon_tokens']}\t"
                f"in budget {row['lines_facts_in_budget']} -> {row['toon_facts_in_budget']}"
            )
    with_facts = [r for r in rows if r["lines_facts"]]
    lines_total = sum(int(r["lines_tokens"]) for r in with_facts)
    toon_total = sum(int(r["toon_tokens"]) for r in with_facts)
    fit_lines = sum(int(r["lines_facts_in_budget"]) for r in with_facts)
    fit_toon = sum(int(r["toon_facts_in_budget"]) for r in with_facts)
    print(f"\ntokenizer: {name}; {len(with_facts)} of {len(rows)} questions have graph facts")
    print(
        f"facts sources: {lines_total} tokens as sentences, {toon_total} as TOON "
        f"({100 * (lines_total - toon_total) / max(lines_total, 1):.0f}% fewer)"
    )
    print(
        f"facts within the {GRAPH_TOKENS}-token graph budget: {fit_lines} as sentences, "
        f"{fit_toon} as TOON"
    )
    if args.out:
        args.out.write_text(
            json.dumps({"tokenizer": name, "rows": rows}, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
