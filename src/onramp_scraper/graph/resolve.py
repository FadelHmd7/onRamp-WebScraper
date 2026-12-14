"""Entity resolution beyond the identity keys: the looser rules (G5).

The strict rules run while facts are written (graph/store.py: same key; a
year-less title joins the one dated work of that title; an ANN alternative
title joins the work of that name the same year). This pass adds:

- ``looser-title``: two Anime of the same year and the same known format
  whose titles have the same words in the same order once filler words are
  dropped, and that no edge links ("One Piece Film: Strong World - Episode 0"
  and "One Piece: Strong World Episode 0").
- ``person-order``: two people with the same name words in another order
  ("Oda Eiichiro" and "Eiichiro Oda") credited on the same work.
- ``person-initial``: the same surname and a first name that is the other's
  initial or prefix ("K. Tanaka", "Kohei Tanaka") on the same work.

Every merge keeps the loser's names as aliases of the winner, marked with
the rule, so merges can be listed and checked by hand.
"""

from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from onramp_scraper.graph.identity import key_parts
from onramp_scraper.graph.store import lock_graph, merge_nodes

FILLER = frozenset(
    {"the", "a", "film", "movie", "gekijoban", "gekijouban", "theatrical", "version", "ver", "tv"}
)


@dataclass(frozen=True)
class Merge:
    rule: str
    winner: int
    loser: int


def title_words(title: str) -> tuple[str, ...]:
    """The title's words without filler, in order. A repeated word counts twice
    ("Arakawa Under the Bridge x Bridge" is the second season, not the first), and
    the order matters ("Duel Masters Zero" is the sequel of "Zero Duel Masters")."""
    return tuple(w for w in title.split() if w not in FILLER)


def resolve(session: Session) -> list[Merge]:
    """Apply the looser rules to the whole graph, in the caller's transaction."""
    lock_graph(session)
    merges = _looser_titles(session)
    merges += _people(session)
    return merges


def _looser_titles(session: Session) -> list[Merge]:
    rows = session.execute(
        text(
            "SELECT id, key, properties->>'format' FROM kg_node WHERE type = 'Anime' "
            "AND key NOT LIKE '%|?%' AND properties ? 'format' ORDER BY id"
        )
    ).all()
    groups: dict[tuple[int | None, str, tuple[str, ...]], list[int]] = defaultdict(list)
    for node_id, key, fmt in rows:
        title, year, _ = key_parts(key)
        words = title_words(title)
        if len(words) >= 2:  # a one-word title is too weak a match
            groups[(year, fmt, words)].append(node_id)
    linked = _linked(session, [i for ids in groups.values() if len(ids) > 1 for i in ids])
    merges = []
    for ids in groups.values():
        winner, *losers = ids  # the oldest node keeps its id
        for loser in losers:
            if frozenset((winner, loser)) in linked:  # a sequel of itself? two works
                continue
            merge_nodes(session, loser, winner, "looser-title")
            merges.append(Merge("looser-title", winner, loser))
    return merges


def _linked(session: Session, ids: list[int]) -> set[frozenset[int]]:
    """Pairs of these nodes that an edge joins."""
    if not ids:
        return set()
    rows = session.execute(
        text(
            "SELECT source_id, target_id FROM kg_edge "
            "WHERE source_id = ANY(:ids) AND target_id = ANY(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {frozenset(row) for row in rows}


def _people(session: Session) -> list[Merge]:
    """Person pairs credited on the same work that the person rules join."""
    rows = session.execute(
        text(
            "SELECT e.target_id, n.id, n.key FROM kg_edge e JOIN kg_node n ON n.id = e.source_id "
            "WHERE e.type = 'WORKED_ON' ORDER BY n.id"
        )
    ).all()
    by_work: dict[int, dict[int, str]] = defaultdict(dict)
    for work, person, key in rows:
        by_work[work][person] = key
    merged: dict[int, int] = {}
    merges: list[Merge] = []
    for people in by_work.values():
        ids = sorted(people)
        for i, a in enumerate(ids):
            for b in ids[i + 1 :]:
                rule = same_person(people[a], people[b])
                if rule is None:
                    continue
                winner, loser = _root(merged, a), _root(merged, b)
                if winner == loser:
                    continue
                if len(people[b]) > len(people[a]):  # keep the fuller name
                    winner, loser = loser, winner
                merge_nodes(session, loser, winner, rule)
                merged[loser] = winner
                merges.append(Merge(rule, winner, loser))
    return merges


def _root(merged: dict[int, int], node: int) -> int:
    while node in merged:
        node = merged[node]
    return node


def same_person(a: str, b: str) -> str | None:
    """The rule by which two normalized names on the same work are one person."""
    wa, wb = a.split(), b.split()
    if len(wa) < 2 or len(wb) < 2 or a == b:
        return None
    if sorted(wa) == sorted(wb):
        return "person-order"
    if wa[-1] == wb[-1]:
        fa, fb = wa[0], wb[0]
        short, long = sorted((fa, fb), key=len)
        if len(wa) == len(wb) == 2 and short[0] == long[0] and long.startswith(short):
            return "person-initial"
    return None
