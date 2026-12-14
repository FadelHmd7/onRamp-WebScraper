"""Big-picture questions answered three ways: RAG, GraphRAG and global search (C4).

    uv run python scripts/eval/global_compare.py [--api http://localhost:9060] [--out FILE]

Each question asks about a whole franchise or the collection, which no single
page states. Every question is asked once per mode through POST /ask (mode
forced), and the answer, its sources, citations and time are kept, to be read
side by side: there is no reference answer to judge against. Needs the stack,
a Groq key, and the community reports (``graph.cli communities``).
"""

import argparse
import json
import time
from pathlib import Path

from onramp_scraper.evaluation.runner import HttpAskClient

QUESTIONS = [
    ("B1", "What does the Naruto franchise consist of?"),
    ("B2", "Who are the key people behind Detective Conan overall?"),
    ("B3", "Besides the four main franchises, what other groups of anime does the collection "
           "cover, and which studios made them?"),
]  # fmt: skip
MODES = ("rag", "graph", "global")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--api", default="http://localhost:9060")
    parser.add_argument("--user", default="viewer")
    parser.add_argument("--password", default="viewer-dev-password")
    parser.add_argument("--pause", type=float, default=45.0, help="seconds between questions")
    parser.add_argument("--out", default="eval/results/global-compare.json")
    args = parser.parse_args()
    client = HttpAskClient(args.api, args.user, args.password, wait=60.0)
    rows = []
    for qid, question in QUESTIONS:
        for mode in MODES:
            started = time.monotonic()
            body = client.ask({"question": question, "mode": mode})
            row = {
                "id": qid, "question": question, "mode": mode,
                "answer": body["answer"], "refused": body["refused"],
                "refusal_reason": body["refusal_reason"],
                "sources": len(body["sources"]), "citations": len(body["citations"]),
                "cited_titles": [c["title"] for c in body["citations"]],
                "seconds": round(time.monotonic() - started, 1),
            }  # fmt: skip
            rows.append(row)
            print(json.dumps(row)[:400], flush=True)
            time.sleep(args.pause)  # the free tier's tokens a minute
    Path(args.out).write_text(json.dumps({"rows": rows}, indent=1, ensure_ascii=False),
                              encoding="utf-8")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
