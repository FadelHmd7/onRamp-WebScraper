// Where HopWalk draws each node: the entities in the middle, each hop a ring further out.

import type { AskMode } from "../../api";

export const MODE_NAMES: Record<AskMode, string> = {
  rag: "RAG",
  graph: "GraphRAG",
  global: "GraphRAG global",
};

export interface WalkEdge {
  id: number;
  type: string;
  source: number;
  target: number;
  source_name: string;
  target_name: string;
  fact: string;
}

export interface WalkHop {
  depth: number;
  edges: number;
  sample: WalkEdge[];
}

interface Placed {
  id: number;
  name: string;
  x: number;
  y: number;
  depth: number;
  order: number;
}

export const W = 560;
export const H = 300;
export const CX = W / 2;
export const CY = H / 2;
const REACH = 240; // the outermost ring's horizontal radius
export const RY = 0.46; // rings are ellipses: the box is wide

export function short(name: string, max = 20): string {
  return name.length > max ? `${name.slice(0, max - 1)}…` : name;
}

export function radius(depth: number, deepest: number): number {
  return (REACH * depth) / Math.max(deepest, 1);
}

function ringPoint(
  depth: number,
  deepest: number,
  index: number,
  count: number,
): { x: number; y: number } {
  const offset = depth % 2 === 0 ? 0 : Math.PI / Math.max(count, 1);
  const angle = -Math.PI / 2 + offset + (2 * Math.PI * index) / Math.max(count, 1);
  const r = radius(depth, deepest);
  return { x: CX + r * Math.cos(angle), y: CY + r * RY * Math.sin(angle) };
}

export function layout(entities: { id: number; name: string }[], hops: WalkHop[]) {
  const nodes = new Map<number, Placed>();
  entities.forEach((e, i) => {
    const spread = entities.length > 1 ? 34 : 0;
    const angle = (2 * Math.PI * i) / Math.max(entities.length, 1);
    nodes.set(e.id, {
      id: e.id,
      name: e.name,
      x: CX + spread * Math.cos(angle) * 1.6,
      y: CY + spread * Math.sin(angle) * 0.7,
      depth: 0,
      order: 0,
    });
  });
  const lines: {
    id: number;
    from: Placed;
    to: Placed;
    depth: number;
    order: number;
    fact: string;
  }[] = [];
  const deepest = Math.max(1, ...hops.map((h) => h.depth));
  for (const hop of [...hops].sort((a, b) => a.depth - b.depth)) {
    const fresh: { id: number; name: string }[] = [];
    for (const e of hop.sample) {
      for (const [id, name] of [
        [e.source, e.source_name],
        [e.target, e.target_name],
      ] as const) {
        if (!nodes.has(id) && !fresh.some((f) => f.id === id)) fresh.push({ id, name });
      }
    }
    fresh.forEach((f, i) => {
      const p = ringPoint(hop.depth, deepest, i, fresh.length);
      nodes.set(f.id, { ...f, ...p, depth: hop.depth, order: i });
    });
    hop.sample.forEach((e, i) => {
      const a = nodes.get(e.source)!;
      const b = nodes.get(e.target)!;
      // Draw outwards: from the node nearer the middle to the one the hop reached.
      const [from, to] = a.depth <= b.depth ? [a, b] : [b, a];
      lines.push({
        id: e.id,
        from,
        to,
        depth: hop.depth,
        order: i,
        fact: e.fact,
      });
    });
  }
  return { nodes: [...nodes.values()], lines };
}
