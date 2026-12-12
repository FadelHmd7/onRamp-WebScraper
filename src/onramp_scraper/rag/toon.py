"""TOON (Token-Oriented Object Notation) for the structured parts of a prompt.

A list of objects that share their fields is written as a table: the field
names once, then one line per object, the values separated by commas::

    facts[2]{subject,relation,object,evidence}:
      Dragon Ball GT,sequel of,Dragon Ball Z,Sequel to Dragon Ball Z
      Daisuke Nishio,Series Director of,Dragon Ball Z,"Series Director: Daisuke Nishio"

The same facts as sentences or JSON repeat the field names or the joining words
on every line. Prose (the page chunks) gains nothing from TOON and stays as it
is; only GraphRAG's facts, a uniform list, are encoded this way
(``graph/retrieval.py: graph_sources``). The measured saving is in the Phase 2
report and ``scripts/eval/toon_tokens.py``.

Uses ``toon-format``, the official Python implementation (MIT).
"""

import re
from collections.abc import Mapping, Sequence

from toon_format import decode, encode

FACT_FIELDS = ("subject", "relation", "object", "evidence")
# Told to the answer model once per prompt, only when a facts table is in it.
FORMAT_NOTE = (
    'A "Graph facts" source is a table: facts[N]{subject,relation,object,evidence} '
    "names the columns, then each line is one fact, its values separated by commas "
    "(a value with a comma is in double quotes). The evidence is what the page's text adds "
    'to the fact, "" when the fact says it all. Cite the source number as for any other.'
)
_WORD = re.compile(r"\w+")
# Joining words that alone add nothing to a fact ("Sequel to", "Directed by").
_FILLER = frozenset(
    ["a", "an", "and", "as", "at", "by", "for", "from", "in", "is", "of", "on", "the", "to", "with"]
)


def table(name: str, rows: Sequence[Mapping[str, str]]) -> str:
    """``rows`` (one dict per row, the same keys in the same order) as one TOON table."""
    return encode({name: [dict(row) for row in rows]})


def rows_of(text: str, name: str) -> list[dict[str, str]]:
    """The rows of the table ``name`` in ``text`` (as written by ``table``)."""
    value = decode(text)
    if not isinstance(value, dict) or not isinstance(value.get(name), list):
        raise ValueError(f"not a TOON table named {name!r}")
    return [{str(k): str(v) for k, v in row.items()} for row in value[name]]


def rest_of(evidence: str, said: Sequence[str]) -> str:
    """``evidence`` without the words the row already says, or "" when nothing is left.

    A fact read from a page field quotes it ("Series Director: Osamu Kasai"); its
    row already says all of that. A relation's quote often adds something (its
    dates, its format), and only that part is kept: "(TV) (1996-02-07 to
    1997-11-19, sequel)".
    """
    out = evidence
    for value in sorted(said, key=len, reverse=True):
        if value:
            out = re.sub(re.escape(value), " ", out, flags=re.IGNORECASE)
    known = {w.lower() for value in said for w in _WORD.findall(value)} | _FILLER
    if all(w.lower() in known for w in _WORD.findall(out)):
        return ""
    out = re.sub(r"\s+", " ", out).strip(" :;,-\u2013")
    return re.sub(r"^\(\s*\)\s*", "", out)
