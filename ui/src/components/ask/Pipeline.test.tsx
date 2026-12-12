import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { AskStep } from "../../api";
import { layout } from "./walkLayout";
import { Pipeline } from "./Pipeline";

const ROUTE: AskStep = {
  step: "route",
  label: "Chose GraphRAG",
  at_ms: 800,
  detail: {
    mode: "graph",
    reason: "Two steps: GT continues Z, then Z's director.",
    by: "model",
    model: "groq:openai/gpt-oss-20b",
  },
};
const WALK: AskStep = {
  step: "walk",
  label: "Walked 2 hops",
  at_ms: 1300,
  detail: {
    max_depth: 2,
    edges: 68,
    nodes: 59,
    edge_types: ["RELATED_TO"],
    roles: ["director"],
    hops: [
      {
        depth: 1,
        edges: 12,
        sample: [
          {
            id: 1,
            type: "RELATED_TO",
            source: 10,
            target: 11,
            source_name: "Dragon Ball Z",
            target_name: "Dragon Ball GT",
            fact: "Dragon Ball GT — sequel of — Dragon Ball Z",
          },
        ],
      },
      {
        depth: 2,
        edges: 56,
        sample: [
          {
            id: 2,
            type: "WORKED_ON",
            source: 12,
            target: 10,
            source_name: "Daisuke Nishio",
            target_name: "Dragon Ball Z",
            fact: "Daisuke Nishio — Series Director of — Dragon Ball Z",
          },
        ],
      },
    ],
  },
};

function steps(root: HTMLElement) {
  return within(root)
    .getAllByRole("listitem")
    .filter((li) => li.classList.contains("pipe-step"));
}

describe("Pipeline", () => {
  it("shows the route being chosen before any step arrives", () => {
    render(<Pipeline steps={[]} live startedAt={Date.now()} />);
    expect(screen.getByText(/Choosing RAG or GraphRAG/)).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("lights the steps done so far and marks the next one as current", () => {
    const embed: AskStep = { step: "embed", label: "", at_ms: 1200, detail: { dimensions: 384 } };
    render(<Pipeline steps={[ROUTE, embed]} live startedAt={Date.now()} />);
    const region = screen.getByRole("region", { name: "How this answer is made" });
    expect(within(region).getByText("GraphRAG", { selector: ".route-name" })).toBeInTheDocument();
    expect(within(region).getByText(/Two steps: GT continues Z/)).toBeInTheDocument();
    const items = steps(region);
    expect(items.map((li) => li.className.split(" ")[1])).toEqual([
      "done",
      "active",
      "waiting",
      "waiting",
      "waiting",
      "waiting",
      "waiting",
      "waiting",
    ]);
    expect(items[1]).toHaveAttribute("aria-current", "step");
    expect(within(items[0]!).getByLabelText("384 numbers")).toBeInTheDocument();
  });

  it("draws the walk hop by hop and shows what TOON saved", () => {
    const facts: AskStep = {
      step: "facts",
      label: "",
      at_ms: 1330,
      detail: { pages: 8, facts: 61, sentence_tokens: 2862, toon_tokens: 2263 },
    };
    render(<Pipeline steps={[ROUTE, WALK, facts]} live={false} />);
    expect(
      screen.getByRole("img", { name: /hop 1, 12 facts; hop 2, 56 facts/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("Hop 2: 56 facts")).toBeInTheDocument();
    expect(screen.getByText("21% fewer tokens")).toBeInTheDocument();
    expect(screen.getByText("2,263 tokens")).toBeInTheDocument();
  });

  it("shows RAG's two searches", () => {
    const route = { ...ROUTE, detail: { ...ROUTE.detail, mode: "rag", by: "rule" } };
    const search: AskStep = {
      step: "search",
      label: "",
      at_ms: 900,
      detail: {
        keyword: 1,
        vector: 2,
        both: 1,
        top: [
          { title: "Naruto (TV)", site: "ann", keyword_rank: 1, vector_rank: 2 },
          { title: "Naruto", site: "anisearch", keyword_rank: null, vector_rank: 1 },
        ],
      },
    };
    render(<Pipeline steps={[route, search]} live={false} />);
    expect(screen.getByText("Decided by a rule.")).toBeInTheDocument();
    expect(screen.getByText(/Keywords · 1/)).toBeInTheDocument();
    expect(screen.getByText(/Meaning · 2/)).toBeInTheDocument();
    expect(screen.getByText(/1 found by both/)).toBeInTheDocument();
  });

  it("places each hop's new nodes on their own ring", () => {
    const hops = WALK.detail.hops as Parameters<typeof layout>[1];
    const { nodes, lines } = layout([{ id: 11, name: "Dragon Ball GT" }], hops);
    expect(nodes.map((n) => [n.name, n.depth])).toEqual([
      ["Dragon Ball GT", 0],
      ["Dragon Ball Z", 1],
      ["Daisuke Nishio", 2],
    ]);
    expect(lines.map((l) => [l.from.name, l.to.name])).toEqual([
      ["Dragon Ball GT", "Dragon Ball Z"],
      ["Dragon Ball Z", "Daisuke Nishio"],
    ]);
  });
});
