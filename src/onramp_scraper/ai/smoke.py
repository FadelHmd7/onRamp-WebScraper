"""Check the configured models end to end: one embedding and one JSON answer per role.

Run in the worker container, where the embedding model is built in and the
calls are recorded in ``model_calls``:

    docker compose exec worker python -m onramp_scraper.ai.smoke

Any role can be pointed at another provider for one run, with no code change:

    docker compose exec -e EXTRACT_MODEL=groq:qwen/qwen3.8-27b worker \
        python -m onramp_scraper.ai.smoke --roles extract

``--no-db`` keeps the record in memory (for a run outside compose).
"""

import argparse
import sys

from pydantic import BaseModel
from redis import Redis
from sqlalchemy import func, select

from onramp_scraper.ai.chat import Message
from onramp_scraper.ai.client import ROLES, Role
from onramp_scraper.ai.errors import ModelError
from onramp_scraper.ai.factory import build_client
from onramp_scraper.config import get_settings
from onramp_scraper.storage.db import get_engine
from onramp_scraper.storage.models import ModelCall

SENTENCE = "One Piece (TV) is animated by Toei Animation and began airing in Fall 1999."


class StudioFact(BaseModel):
    title: str
    studio: str
    season: str | None = None


PROMPT: list[Message] = [
    {
        "role": "system",
        "content": "Extract facts as JSON with keys title, studio and season. "
        "Use only the text given. Answer with JSON only.",
    },
    {"role": "user", "content": SENTENCE},
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--roles", nargs="*", choices=ROLES, default=list(ROLES))
    parser.add_argument("--no-db", action="store_true", help="do not record in model_calls")
    args = parser.parse_args(argv)

    settings = get_settings()
    engine = None if args.no_db else get_engine()
    redis = None if args.no_db else Redis.from_url(settings.redis_url)
    client = build_client(settings, engine=engine, redis=redis)

    vector = client.embed([SENTENCE], purpose="smoke")[0]
    print(f"embed   local:{client.embedding_model}  {len(vector)} dimensions")

    failed = False
    roles: list[Role] = args.roles
    for role in roles:
        try:
            fact = client.complete_json(role, PROMPT, StudioFact, purpose="smoke")
            print(f"{role:<7} {client.model_for(role)}  {fact.model_dump_json()}")
            failed = failed or "toei" not in fact.studio.lower()
        except ModelError as exc:
            print(f"{role:<7} {client.model_for(role)}  FAILED: {exc}")
            failed = True

    if engine is not None:
        with engine.connect() as connection:
            row = connection.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(ModelCall.tokens_in), 0),
                    func.coalesce(func.sum(ModelCall.tokens_out), 0),
                    func.coalesce(func.sum(ModelCall.cost_usd), 0),
                ).where(ModelCall.purpose == "smoke")
            ).one()
        print(f"ledger  {row[0]} smoke calls, {row[1]} tokens in, {row[2]} out, ${row[3]:.4f}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
