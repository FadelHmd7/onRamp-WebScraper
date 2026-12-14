// A node's neighbourhood drawn with Cytoscape.js. Colours come from the
// stylesheet's tokens (read when drawn, and again when the theme changes), so
// the graph follows light and dark like the rest of the page.
//
// The canvas is for looking; the graph page also lists every fact as a
// button, which is how a keyboard or a screen reader uses it.

import cytoscape, { type Core, type ElementDefinition } from "cytoscape";
import { useEffect, useRef } from "react";

import type { GraphNode, SubgraphEdge } from "../api";
import { TYPE_TOKENS } from "./graphTypes";

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

function styles(): cytoscape.StylesheetJson {
  const ink = token("--ink");
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        "background-color": "data(color)",
        color: ink,
        "font-size": 10,
        "font-family": "Atkinson Hyperlegible, system-ui, sans-serif",
        "text-valign": "bottom",
        "text-margin-y": 4,
        "text-wrap": "ellipsis",
        "text-max-width": "110px",
        "text-background-color": token("--surface"),
        "text-background-opacity": 0.75,
        "text-background-padding": "1px",
        width: 18,
        height: 18,
        "border-width": 2,
        "border-color": token("--surface"),
      },
    },
    {
      selector: "node.center",
      style: { width: 30, height: 30, "font-weight": "bold", "border-color": ink },
    },
    {
      selector: "edge",
      style: {
        width: 1.5,
        "line-color": token("--line"),
        "target-arrow-color": token("--ink-soft"),
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.8,
        "curve-style": "bezier",
        "font-size": 9,
        color: token("--ink-soft"),
        "text-rotation": "autorotate",
        "text-background-color": token("--surface"),
        "text-background-opacity": 0.85,
        "text-background-padding": "1px",
      },
    },
    {
      selector: "edge.selected",
      style: {
        width: 3.5,
        "line-color": token("--focus"),
        "target-arrow-color": token("--focus"),
        label: "data(label)",
        "z-index": 10,
      },
    },
  ];
}

export function GraphCanvas({
  center,
  nodes,
  edges,
  selectedEdge,
  onNode,
  onEdge,
}: {
  center: GraphNode;
  nodes: GraphNode[];
  edges: SubgraphEdge[];
  selectedEdge: number | null;
  onNode: (id: number) => void;
  onEdge: (id: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const graph = useRef<Core | null>(null);
  const handlers = useRef({ onNode, onEdge });
  useEffect(() => {
    handlers.current = { onNode, onEdge };
  }, [onNode, onEdge]);

  useEffect(() => {
    if (!box.current) return;
    const all = [center, ...nodes.filter((n) => n.id !== center.id)];
    const elements: ElementDefinition[] = [
      ...all.map((n) => ({
        data: { id: `n${n.id}`, label: n.name, color: token(TYPE_TOKENS[n.type] ?? "--ink-soft") },
        classes: n.id === center.id ? "center" : "",
      })),
      ...edges.map((e) => ({
        data: {
          id: `e${e.id}`,
          source: `n${e.source}`,
          target: `n${e.target}`,
          label: e.qualifier ? `${e.type} (${e.qualifier})` : e.type,
        },
      })),
    ];
    const cy = cytoscape({ container: box.current, elements, style: styles(), minZoom: 0.2, maxZoom: 3 });
    // Rings by hops from the centre: the neighbours around it, theirs further out.
    // Not animated: an animation's frames outlive stop() and touch a destroyed
    // graph when the page is left mid-layout (Cytoscape 3.35).
    const hops = distances(center.id, edges);
    const outer = Math.max(0, ...hops.values());
    const layout = cy.layout({
      name: "concentric",
      animate: false,
      padding: 24,
      minNodeSpacing: 34,
      concentric: (node) => outer - (hops.get(Number(node.id().slice(1))) ?? outer),
      levelWidth: () => 1,
    });
    layout.run();
    cy.on("tap", "node", (event) => handlers.current.onNode(Number(event.target.id().slice(1))));
    cy.on("tap", "edge", (event) => handlers.current.onEdge(Number(event.target.id().slice(1))));
    graph.current = cy;
    // The theme is an attribute on <html>: restyle when it changes.
    const observer = new MutationObserver(() => {
      cy.style(styles());
      cy.nodes().forEach((node) => {
        const type = all.find((n) => `n${n.id}` === node.id())?.type ?? "";
        node.data("color", token(TYPE_TOKENS[type] ?? "--ink-soft"));
      });
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      observer.disconnect();
      layout.stop();
      cy.destroy();
      graph.current = null;
    };
  }, [center, nodes, edges]);

  useEffect(() => {
    const cy = graph.current;
    if (!cy) return;
    cy.edges().removeClass("selected");
    if (selectedEdge !== null) cy.getElementById(`e${selectedEdge}`).addClass("selected");
  }, [selectedEdge, edges]);

  return <div ref={box} className="graph-canvas" role="img" aria-label={`Graph around ${center.name}`} />;
}

/** Hops from the centre to every node the edges reach (breadth first). */
function distances(center: number, edges: SubgraphEdge[]): Map<number, number> {
  const next = new Map<number, number[]>();
  for (const e of edges) {
    next.set(e.source, [...(next.get(e.source) ?? []), e.target]);
    next.set(e.target, [...(next.get(e.target) ?? []), e.source]);
  }
  const hops = new Map([[center, 0]]);
  const queue = [center];
  while (queue.length > 0) {
    const node = queue.shift()!;
    for (const other of next.get(node) ?? []) {
      if (!hops.has(other)) {
        hops.set(other, hops.get(node)! + 1);
        queue.push(other);
      }
    }
  }
  return hops;
}
