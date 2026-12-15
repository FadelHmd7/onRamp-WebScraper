"""The knowledge graph (Part C): find a node, walk its neighbourhood.

Both routes only read PostgreSQL, so they run here, not on a query worker.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from onramp_scraper.api.deps import CurrentUser, SessionDep
from onramp_scraper.api.schemas import RowId
from onramp_scraper.graph.identity import normalize
from onramp_scraper.graph.retrieval import MAX_DEPTH, load_nodes, traverse
from onramp_scraper.storage.models import KG_EDGE_TYPES, KG_NODE_TYPES

router = APIRouter(prefix="/graph", tags=["graph"])


class NodeHit(BaseModel):
    id: int
    type: str
    name: str
    key: str = Field(description="Identity key (graph/ontology.md)")
    matched: str = Field(description="The name or alias that matched")
    degree: int = Field(description="Edges touching the node")


class NodeSearch(BaseModel):
    query: str
    items: list[NodeHit]


class GraphNode(BaseModel):
    id: int
    type: str
    name: str
    key: str


class GraphEdge(BaseModel):
    id: int
    type: str
    source: int
    target: int
    qualifier: str = Field(description="RELATED_TO kind or WORKED_ON role")
    depth: int = Field(description="Hops from the node asked for")
    evidence: int = Field(description="Evidence rows (pages, chunks) that support the edge")
    urls: list[str] = Field(description="Up to three pages the edge was found on")


class Neighbours(BaseModel):
    node: GraphNode
    aliases: list[str]
    depth: int
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    truncated: bool = Field(description="True when the walk hit its edge limit")


_SEARCH = text(
    """
SELECT n.id, n.type, n.name, n.key, min(a.alias) AS matched,
       (SELECT count(*) FROM kg_edge e WHERE e.source_id = n.id OR e.target_id = n.id) AS degree
FROM kg_alias a JOIN kg_node n ON n.id = a.node_id
WHERE a.normalized LIKE :pattern AND (CAST(:type AS text) IS NULL OR n.type = :type)
GROUP BY n.id
ORDER BY bool_or(a.normalized = :exact) DESC, degree DESC, n.id
LIMIT :limit
"""
)


@router.get("/nodes", response_model=NodeSearch)
def search_nodes(
    _: CurrentUser,
    session: SessionDep,
    q: Annotated[str, Query(min_length=1, max_length=200, description="A name or its start")],
    type: Annotated[str | None, Query(description=f"One of {', '.join(KG_NODE_TYPES)}")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> NodeSearch:
    """Nodes by name or alias (accents, case and punctuation ignored); exact names first."""
    if type is not None and type not in KG_NODE_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown node type {type!r}")
    name = normalize(q)
    if not name:
        return NodeSearch(query=q, items=[])
    pattern = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = session.execute(
        _SEARCH, {"pattern": pattern, "exact": name, "type": type, "limit": limit}
    ).all()
    return NodeSearch(
        query=q,
        items=[
            NodeHit(id=i, type=t, name=n, key=k, matched=m, degree=d) for i, t, n, k, m, d in rows
        ],
    )


_EVIDENCE = text(
    """
SELECT edge_id, count(*), (array_agg(DISTINCT url))[1:3]
FROM kg_evidence WHERE edge_id = ANY(:edges) GROUP BY edge_id
"""
)


@router.get("/nodes/{node_id}/neighbors", response_model=Neighbours)
def neighbours(
    _: CurrentUser,
    session: SessionDep,
    node_id: RowId,
    depth: Annotated[int, Query(ge=1, le=MAX_DEPTH)] = 1,
    types: Annotated[
        list[str] | None, Query(description=f"Edge types to follow: {', '.join(KG_EDGE_TYPES)}")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=1000, description="At most this many edges")] = 200,
) -> Neighbours:
    """The edges within ``depth`` hops (no node twice on a path; hubs are not walked through)."""
    for edge_type in types or []:
        if edge_type not in KG_EDGE_TYPES:
            raise HTTPException(status_code=422, detail=f"unknown edge type {edge_type!r}")
    center = load_nodes(session, {node_id}).get(node_id)
    if center is None:
        raise HTTPException(status_code=404, detail="node not found")
    edges = traverse(
        session, [node_id], depth=depth, types=types, fanout=limit + 1, max_edges=limit + 1
    )
    truncated = len(edges) > limit
    edges = edges[:limit]
    nodes = load_nodes(session, {n for e in edges for n in (e.source, e.target)} - {node_id})
    rows = session.execute(_EVIDENCE, {"edges": [e.id for e in edges]}).all()
    support = {edge: (int(count), list(urls)) for edge, count, urls in rows}
    aliases = session.execute(
        text("SELECT DISTINCT alias FROM kg_alias WHERE node_id = :i ORDER BY alias"),
        {"i": node_id},
    ).scalars()
    return Neighbours(
        node=GraphNode(id=node_id, **center),
        aliases=list(aliases),
        depth=depth,
        nodes=[GraphNode(id=i, **n) for i, n in sorted(nodes.items())],
        edges=[
            GraphEdge(
                **e.__dict__,
                evidence=support.get(e.id, (0, []))[0],
                urls=support.get(e.id, (0, []))[1],
            )
            for e in edges
        ],
        truncated=truncated,
    )


class Evidence(BaseModel):
    url: str
    document_id: int = Field(description="Open it with GET /documents/{id}")
    title: str
    site: str
    version: int
    source: str = Field(description="selector (a Phase 1 field) or llm")
    extractor: str = Field(description="'selector', or the model as provider:model")
    field: str | None = Field(description="The selector field, for selector facts")
    span: str = Field(description="The supporting text, as found on the page")
    chunk_id: int | None
    chunk_text: str | None = Field(description="The chunk the fact was extracted from")


class EdgeDetail(BaseModel):
    id: int
    type: str
    qualifier: str
    source: GraphNode
    target: GraphNode
    evidence: list[Evidence]


_EDGE_EVIDENCE = text(
    """
SELECT v.url, v.page_id, coalesce(d.title, v.url), p.site_key, d.version, v.source,
       v.extractor, v.field, v.span, v.chunk_id, c.text
FROM kg_evidence v
JOIN pages p ON p.id = v.page_id
JOIN document_versions d ON d.id = v.version_id
LEFT JOIN chunks c ON c.id = v.chunk_id
WHERE v.edge_id = :edge
ORDER BY v.source DESC, v.url, v.id
LIMIT 50
"""
)


@router.get("/edges/{edge_id}", response_model=EdgeDetail)
def edge(_: CurrentUser, session: SessionDep, edge_id: RowId) -> EdgeDetail:
    """An edge with every piece of evidence for it (at most 50): page, span and chunk."""
    row = session.execute(
        text("SELECT type, qualifier, source_id, target_id FROM kg_edge WHERE id = :i"),
        {"i": edge_id},
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="edge not found")
    type_, qualifier, source_id, target_id = row
    nodes = load_nodes(session, {source_id, target_id})
    evidence = [
        Evidence(
            url=url, document_id=page_id, title=title, site=site, version=version,
            source=source, extractor=extractor, field=field_, span=span, chunk_id=chunk_id,
            chunk_text=chunk_text,
        )
        for url, page_id, title, site, version, source, extractor, field_, span, chunk_id,
        chunk_text in session.execute(_EDGE_EVIDENCE, {"edge": edge_id})
    ]  # fmt: skip
    return EdgeDetail(
        id=edge_id,
        type=type_,
        qualifier=qualifier,
        source=GraphNode(id=source_id, **nodes[source_id]),
        target=GraphNode(id=target_id, **nodes[target_id]),
        evidence=evidence,
    )
