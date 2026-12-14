// GraphRAG's walk, drawn hop by hop: the question's entities in the middle,
// each hop a ring further out. Lines draw themselves from a node to the node it
// reached, hop 1 first, then hop 2. Only the first few facts of each hop are
// drawn (the worker sends a sample); the counts say how many there were.

import type { CSSProperties } from "react";

import { CX, CY, H, layout, radius, RY, short, W, type WalkHop } from "./walkLayout";

export function HopWalk({
  entities,
  hops,
  edges,
  maxDepth,
}: {
  entities: { id: number; name: string; type?: string }[];
  hops: WalkHop[];
  edges: number;
  maxDepth: number;
}) {
  if (hops.length === 0) {
    return <p className="fig muted small">No relation leads away from these entities.</p>;
  }
  const { nodes, lines } = layout(entities, hops);
  const deepest = Math.max(...hops.map((h) => h.depth));
  return (
    <figure className="fig hop-walk">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`The walk: ${hops.map((h) => `hop ${h.depth}, ${h.edges} facts`).join("; ")}`}
      >
        {Array.from({ length: deepest }, (_, i) => i + 1).map((d) => (
          <g key={`ring-${d}`} className="hop-ring" style={{ "--d": d } as CSSProperties}>
            <ellipse cx={CX} cy={CY} rx={radius(d, deepest)} ry={radius(d, deepest) * RY} />
            <text x={CX + radius(d, deepest) + 8} y={CY + 22} textAnchor="start">
              hop {d}
            </text>
          </g>
        ))}
        {lines.map((l) => (
          <line
            key={`${l.id}-${l.from.id}-${l.to.id}`}
            className="hop-line"
            x1={l.from.x}
            y1={l.from.y}
            x2={l.to.x}
            y2={l.to.y}
            pathLength={1}
            style={{ "--d": l.depth, "--j": l.order } as CSSProperties}
          >
            <title>{l.fact}</title>
          </line>
        ))}
        {nodes.map((n) => (
          <g
            key={n.id}
            className={`hop-node depth-${Math.min(n.depth, 3)}`}
            transform={`translate(${n.x} ${n.y})`}
          >
            <g
              className="hop-node-inner"
              style={{ "--d": n.depth, "--j": n.order } as CSSProperties}
            >
              <circle r={n.depth === 0 ? 9 : 6} />
              <text
                y={n.depth === 0 ? -15 : n.y > CY + 4 ? 17 : -10}
                textAnchor="middle"
              >
                {short(n.name, n.depth === 0 ? 26 : 18)}
              </text>
            </g>
          </g>
        ))}
      </svg>
      <figcaption className="hop-counts small">
        {hops.map((h) => (
          <span key={h.depth} className="chip" style={{ "--d": h.depth } as CSSProperties}>
            Hop {h.depth}: {h.edges} fact{h.edges === 1 ? "" : "s"}
          </span>
        ))}
        <span className="muted">
          {edges} in all, up to {maxDepth} hops
        </span>
      </figcaption>
    </figure>
  );
}
