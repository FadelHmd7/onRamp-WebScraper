"""Run the Part B questions through POST /ask and write the per-category table.

    uv run python scripts/eval/run.py                       # rag, default setting
    uv run python scripts/eval/run.py --setting large       # the other chunking
    uv run python scripts/eval/run.py --only S01,M02 --refresh
    uv run python scripts/eval/run.py --mode graph [--links]   # GraphRAG (G8, G9)

Needs the stack running (the API, a query-worker) and, for the judge, the
JUDGE_MODEL provider's key in .env. Answers and verdicts are cached under
eval/results/cache/, so a re-run calls nothing unless --refresh is given
(use it after changing ANSWER_MODEL: the report names the model of each run).
Results: eval/results/<label>.json and .md.
"""

import argparse
import sys
from pathlib import Path

from onramp_scraper.config import Settings
from onramp_scraper.evaluation.questions import DEFAULT_PATH, load_questions
from onramp_scraper.evaluation.runner import (
    Cache,
    HttpAskClient,
    RunConfig,
    build_judge,
    evaluate,
    write_results,
)
from onramp_scraper.evaluation.scoring import markdown_table, summarize

RESULTS = Path("eval/results")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--api", default="http://localhost:9060")
    parser.add_argument("--user", default="viewer")
    parser.add_argument("--password", default="viewer-dev-password")
    parser.add_argument("--mode", default="rag")
    parser.add_argument("--setting", default=None, help="chunking setting (default: the API's)")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--rerank", action="store_true", help="ask with re-ranking (R8)")
    parser.add_argument("--links", action="store_true", help="graph mode: walk link edges (G9)")
    parser.add_argument("--only", default="", help="comma-separated question ids")
    parser.add_argument("--refresh", action="store_true", help="ask the API again, not the cache")
    parser.add_argument("--label", default=None, help="results file name (default from options)")
    parser.add_argument("--questions", type=Path, default=DEFAULT_PATH)
    args = parser.parse_args(argv)

    questions = load_questions(args.questions)
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q.id in wanted]
    config = RunConfig(args.mode, args.setting, args.top_k, args.rerank, args.links)
    judge, judge_name = build_judge(Settings())
    client = HttpAskClient(args.api, args.user, args.password)
    results = evaluate(
        questions, client, judge, judge_name, config, Cache(RESULTS / "cache"), refresh=args.refresh
    )
    label = args.label or (config.label + ("-partial" if args.only else ""))
    json_path, md_path = write_results(results, config, judge_name, RESULTS, label)
    print()
    print(markdown_table(summarize(results)))
    print(f"\n{json_path}\n{md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
