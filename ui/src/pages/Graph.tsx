// The knowledge graph: find a show, person or studio, see what it is linked to
// up to three hops away, and open an edge to see where the fact was read.
// The node and depth live in the URL (?node=&depth=), so a view can be shared
// and Back returns to the node before.

import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api, type EdgeDetail, type Neighbours, type NodeHit } from "../api";
import { GraphCanvas } from "../components/GraphCanvas";
import { TYPE_TOKENS } from "../components/graphTypes";
import { Icon } from "../components/Icon";
import { Loading, Spinner } from "../components/Spinner";

export function Graph() {
  const [params, setParams] = useSearchParams();
  const node = Number(params.get("node")) || null;
  const depth = Math.min(3, Math.max(1, Number(params.get("depth")) || 1));

  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<NodeHit[] | null>(null);
  const [searching, setSearching] = useState(false);

  // The neighbourhood, stored with the request it answers (see Search.tsx).
  const key = `${node}:${depth}`;
  const [view, setView] = useState<{ key: string; data: Neighbours | null; error: string | null } | null>(null);
  useEffect(() => {
    if (node === null) return;
    let cancelled = false;
    api
      .neighbours(node, depth)
      .then((data) => !cancelled && setView({ key, data, error: null }))
      .catch((err: unknown) => {
        if (!cancelled) setView({ key, data: null, error: err instanceof Error ? err.message : String(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [key, node, depth]);
  const loading = node !== null && view?.key !== key;
  const data = view?.key === key ? view.data : null;
  const error = view?.key === key ? view.error : null;

  const [edgeId, setEdgeId] = useState<number | null>(null);
  const [edge, setEdge] = useState<{ id: number; detail: EdgeDetail | null; error: string | null } | null>(null);
  useEffect(() => {
    if (edgeId === null) return;
    let cancelled = false;
    api
      .edge(edgeId)
      .then((detail) => !cancelled && setEdge({ id: edgeId, detail, error: null }))
      .catch((err: unknown) => {
        if (!cancelled) setEdge({ id: edgeId, detail: null, error: err instanceof Error ? err.message : String(err) });
      });
    return () => {
      cancelled = true;
    };
  }, [edgeId]);

  // The evidence card opens over the graph: bring the graph into view when a
  // fact is picked from the list below it, and let Escape close the card.
  const box = useRef<HTMLDivElement>(null);
  function pick(id: number) {
    setEdgeId(id);
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    box.current?.scrollIntoView?.({ behavior: still ? "auto" : "smooth", block: "nearest" });
  }
  useEffect(() => {
    if (edgeId === null) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setEdgeId(null);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [edgeId]);

  const go = useCallback(
    (id: number, nextDepth = depth) => {
      setEdgeId(null);
      setParams({ node: String(id), depth: String(nextDepth) });
    },
    [depth, setParams],
  );

  async function search(event: FormEvent) {
    event.preventDefault();
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    try {
      setHits((await api.graphNodes(q)).items);
    } catch {
      setHits([]);
    } finally {
      setSearching(false);
    }
  }

  const names = new Map((data ? [data.node, ...data.nodes] : []).map((n) => [n.id, n]));
  // Works first (sequels, franchise, studio, season), then staff and genres.
  const facts = [...(data?.edges ?? [])].sort(
    (a, b) => a.depth - b.depth || rank(a.type) - rank(b.type) || a.id - b.id,
  );

  return (
    <section className="graph-page">
      <div className="page-head">
        <h1>
          <Icon name="graph" size={30} /> Graph
        </h1>
        <p className="muted">Shows, people, studios and how they are linked, with the page each link came from.</p>
      </div>

      <form className="row panel" role="search" onSubmit={search}>
        <label style={{ flex: "1 1 260px" }}>
          Find a node
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="One Piece, Toei Animation, Akira Toriyama…"
            aria-label="Node name"
          />
        </label>
        <button type="submit" className="primary" disabled={searching}>
          {searching ? <Spinner label="Searching" /> : "Find"}
        </button>
      </form>

      {hits && (
        <div className="panel node-hits" aria-live="polite">
          {hits.length === 0 ? (
            <p className="muted">No node has that name.</p>
          ) : (
            <ul>
              {hits.map((hit) => (
                <li key={hit.id}>
                  <button
                    type="button"
                    className="node-hit"
                    onClick={() => {
                      setHits(null);
                      go(hit.id);
                    }}
                  >
                    <TypeDot type={hit.type} /> {hit.name}
                    <span className="muted small">
                      {hit.type} · {hit.degree} link{hit.degree === 1 ? "" : "s"}
                      {hit.matched !== hit.name && ` · also “${hit.matched}”`}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {node === null && !hits && (
        <p className="muted">Find a node to start, or open one from a GraphRAG answer.</p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {loading && !data && <Loading>Walking the graph…</Loading>}

      {data && (
        <>
          <div className="graph-head">
            <h2>
              <TypeDot type={data.node.type} /> {data.node.name}{" "}
              <span className="badge">{data.node.type}</span>
              {loading && <Spinner label="Updating" />}
            </h2>
            <label className="depth">
              Depth
              <select value={depth} onChange={(e) => go(data.node.id, Number(e.target.value))}>
                <option value={1}>1 hop</option>
                <option value={2}>2 hops</option>
                <option value={3}>3 hops</option>
              </select>
            </label>
          </div>
          {data.aliases.length > 1 && (
            <p className="muted small aliases">Also known as: {data.aliases.filter((a) => a !== data.node.name).slice(0, 12).join(" · ")}</p>
          )}
          {data.edges.length > 0 && (
            <p className="muted small graph-hint">
              <Icon name="eye" size={16} /> Click a node to centre the graph on it, or a link (or a fact
              below) to see the page and the exact text it was read from.
            </p>
          )}
          <div className="panel graph-box" ref={box}>
            {data.edges.length === 0 ? (
              <p className="muted">No links from this node.</p>
            ) : (
              <GraphCanvas
                center={data.node}
                nodes={data.nodes}
                edges={data.edges}
                selectedEdge={edgeId}
                onNode={(id) => id !== data.node.id && go(id)}
                onEdge={setEdgeId}
              />
            )}
            <Legend />
            {edgeId !== null && (
              <aside className="edge-panel" aria-live="polite" aria-label="Edge">
                <button
                  type="button"
                  className="ghost edge-close"
                  onClick={() => setEdgeId(null)}
                  aria-label="Close the evidence"
                >
                  <Icon name="close" />
                </button>
                {edge?.id !== edgeId ? (
                  <Loading>Fetching the evidence…</Loading>
                ) : edge.error ? (
                  <p className="error">{edge.error}</p>
                ) : (
                  edge.detail && <EdgePanel edge={edge.detail} onNode={go} />
                )}
              </aside>
            )}
          </div>
          <section className="panel facts-list" aria-label="Facts">
            <h2>
              {data.edges.length} fact{data.edges.length === 1 ? "" : "s"}
              {data.truncated && <span className="badge warn">first {data.edges.length} only</span>}
            </h2>
            <ul className="facts">
              {facts.map((e) => (
                <li key={e.id} className={e.id === edgeId ? "selected" : ""}>
                  <button type="button" className="fact" onClick={() => pick(e.id)} aria-pressed={e.id === edgeId}>
                    {names.get(e.source)?.name} <span className="edge-type">{e.type}{e.qualifier && ` (${e.qualifier})`}</span>{" "}
                    {names.get(e.target)?.name}
                    <span className="muted small"> · {e.evidence} source{e.evidence === 1 ? "" : "s"}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        </>
      )}
    </section>
  );
}

const ORDER = ["RELATED_TO", "PART_OF", "CREATED", "PRODUCED_BY", "AIRED_IN", "WORKED_ON", "HAS_GENRE"];

function rank(type: string): number {
  const i = ORDER.indexOf(type);
  return i === -1 ? ORDER.length : i;
}

function TypeDot({ type }: { type: string }) {
  return (
    <span
      className="type-dot"
      style={{ background: `var(${TYPE_TOKENS[type] ?? "--ink-soft"})` }}
      aria-hidden="true"
    />
  );
}

function Legend() {
  return (
    <ul className="legend" aria-label="Node types">
      {Object.keys(TYPE_TOKENS).map((type) => (
        <li key={type}>
          <TypeDot type={type} /> {type}
        </li>
      ))}
    </ul>
  );
}

function EdgePanel({ edge, onNode }: { edge: EdgeDetail; onNode: (id: number) => void }) {
  return (
    <>
      <h2 className="edge-title">
        <button type="button" className="link-button" onClick={() => onNode(edge.source.id)}>
          {edge.source.name}
        </button>{" "}
        <span className="edge-type">
          {edge.type}
          {edge.qualifier && ` (${edge.qualifier})`}
        </span>{" "}
        <button type="button" className="link-button" onClick={() => onNode(edge.target.id)}>
          {edge.target.name}
        </button>
      </h2>
      <h3>
        Read on {edge.evidence.length} page{edge.evidence.length === 1 ? "" : "s"}
      </h3>
      <ul className="evidence">
        {edge.evidence.map((ev, i) => (
          <li key={i}>
            <p className="hit-meta">
              <span className="badge site">{ev.site}</span>
              <span className={`badge ${ev.source === "llm" ? "violet" : "good"}`}>
                {ev.source === "llm" ? `LLM: ${ev.extractor}` : `field: ${ev.field ?? "?"}`}
              </span>
            </p>
            <a href={ev.url} target="_blank" rel="noreferrer">
              {ev.title}
            </a>{" "}
            · <Link to={`/documents/${ev.document_id}`}>Our copy</Link>
            <blockquote>{ev.span}</blockquote>
            {ev.chunk_text && (
              <details>
                <summary>The passage it was read from</summary>
                <p className="chunk-text">{ev.chunk_text}</p>
              </details>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
