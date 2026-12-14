"""The ontology of graph/ontology.md, for code: types, allowed edges, facts.

Selector facts (graph/selectors.py) and LLM facts (graph/extract.py) are
both turned into the ``Mention`` and ``Fact`` values below, and only these
are written (graph/store.py).
"""

from dataclasses import dataclass, field
from typing import Literal, get_args

NodeType = Literal["Anime", "Franchise", "Studio", "Person", "Genre", "Season"]
EdgeType = Literal[
    "RELATED_TO", "PART_OF", "CREATED", "WORKED_ON", "PRODUCED_BY", "AIRED_IN", "HAS_GENRE"
]
NODE_TYPES: tuple[NodeType, ...] = get_args(NodeType)
EDGE_TYPES: tuple[EdgeType, ...] = get_args(EdgeType)

# Allowed (source type, target type) per edge type.
EDGE_ENDS: dict[EdgeType, tuple[NodeType, NodeType]] = {
    "RELATED_TO": ("Anime", "Anime"),
    "PART_OF": ("Anime", "Franchise"),
    "CREATED": ("Person", "Franchise"),
    "WORKED_ON": ("Person", "Anime"),
    "PRODUCED_BY": ("Anime", "Studio"),
    "AIRED_IN": ("Anime", "Season"),
    "HAS_GENRE": ("Anime", "Genre"),
}

# RELATED_TO kinds as stored. "prequel" is accepted from extraction and
# stored as the reversed sequel.
RELATION_KINDS = ("sequel", "side_story", "spin_off", "summary", "remake", "other")
FORMATS = ("tv", "movie", "ova", "special", "web", "other")


@dataclass(frozen=True)
class Mention:
    """A node as one source names it. ``year`` and ``format`` are for Anime;
    the identity rule (graph/identity.py) turns a mention into a node key."""

    type: NodeType
    name: str
    year: int | None = None
    format: str | None = None
    aliases: tuple[str, ...] = ()  # other names the source gives it (ANN's alternative titles)


@dataclass(frozen=True)
class Origin:
    """Where a fact was read: a chunk (LLM) or a field (selectors), and the supporting text."""

    span: str
    chunk_id: int | None = None
    field: str | None = None


@dataclass(frozen=True)
class NodeFact:
    mention: Mention
    origin: Origin


@dataclass(frozen=True)
class Fact:
    """An edge with its evidence. ``qualifier`` is RELATED_TO's kind or WORKED_ON's role."""

    type: EdgeType
    source: Mention
    target: Mention
    origin: Origin
    qualifier: str = ""


@dataclass
class Extraction:
    """Every fact read from one document version by one extractor."""

    nodes: list[NodeFact] = field(default_factory=list)
    edges: list[Fact] = field(default_factory=list)

    def add(self, fact: Fact) -> None:
        """Add an edge; its two ends are recorded as nodes with the same evidence."""
        self.edges.append(fact)
        self.nodes.append(NodeFact(fact.source, fact.origin))
        self.nodes.append(NodeFact(fact.target, fact.origin))

    def extend(self, other: "Extraction") -> None:
        self.nodes.extend(other.nodes)
        self.edges.extend(other.edges)


def ends_allowed(edge: EdgeType, source: NodeType, target: NodeType) -> bool:
    return EDGE_ENDS[edge] == (source, target)
