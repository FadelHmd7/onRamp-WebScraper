import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { fakeApi, renderAt } from "../test-utils";
import { Ask } from "./Ask";

const SITES = [
  { key: "ann", name: "Anime News Network", base_url: "", role: "static",
    fetch_mode: "http", requests_per_second: 1, max_pages: 700, max_depth: 140 },
];

const CITATION = {
  number: 1, chunk_id: 7, document_id: 42,
  url: "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=243",
  title: "Dragon Ball Z (TV)", site: "ann", heading_path: ["Dragon Ball Z (TV)", "Graph facts"],
  snippet: "Daisuke Nishio worked on Dragon Ball Z as Series Director",
};

function answer(overrides: Record<string, unknown> = {}) {
  return {
    question: "q", mode: "rag", answer: "Daisuke Nishio directed it [1].", refused: false,
    refusal_reason: null, citations: [CITATION], sources: [{ ...CITATION, text: "…" }],
    dropped_citations: [], model: "groq:openai/gpt-oss-120b", elapsed_ms: 4200,
    ...overrides,
  };
}

afterEach(() => vi.unstubAllGlobals());

async function ask(question: string) {
  await userEvent.type(screen.getByLabelText("Question"), question);
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
}

describe("Ask", () => {
  it("shows the answer with numbered citations that open the source and our copy", async () => {
    const api = fakeApi({ "/sites": SITES, "POST /ask": answer() });
    renderAt("/ask", <Ask />);
    await ask("Who directed Dragon Ball Z?");
    const cite = await screen.findByRole("link", { name: "Source 1" });
    expect(cite).toHaveAttribute("href", "#citation-1");
    const citations = screen.getByRole("region", { name: "Citations" });
    expect(within(citations).getByRole("link", { name: "Dragon Ball Z (TV)" })).toHaveAttribute(
      "href", CITATION.url,
    );
    expect(within(citations).getByRole("link", { name: "Our copy" })).toHaveAttribute(
      "href", "/documents/42",
    );
    expect(within(citations).getByText(/Series Director/)).toBeInTheDocument();
    expect(api.calls.find((c) => c.path === "/ask")?.body).toEqual({
      question: "Who directed Dragon Ball Z?", mode: "rag",
    });
  });

  it("says plainly when the sources do not contain the answer", async () => {
    fakeApi({
      "/sites": SITES,
      "POST /ask": answer({
        answer: "No indexed passage matches this question.", refused: true,
        refusal_reason: "no_sources", citations: [], sources: [],
      }),
    });
    renderAt("/ask", <Ask />);
    await ask("What is the airspeed of a swallow?");
    expect(await screen.findByRole("heading", { name: "Not in the sources" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Citations" })).not.toBeInTheDocument();
  });

  it("asks in graph mode without a site, and shows the facts walked", async () => {
    const api = fakeApi({
      "/sites": SITES,
      "POST /ask": answer({
        mode: "graph",
        subgraph: {
          entities: [{ id: 5, type: "Anime", name: "Dragon Ball GT", matched: "dragon ball gt" }],
          edge_types: ["RELATED_TO", "WORKED_ON"], roles: ["director"],
          nodes: [{ id: 5, type: "Anime", name: "Dragon Ball GT", key: "k" },
                  { id: 6, type: "Anime", name: "Dragon Ball Z", key: "k2" }],
          edges: [{ id: 9, type: "RELATED_TO", source: 6, target: 5, qualifier: "sequel", depth: 1 }],
        },
      }),
    });
    renderAt("/ask", <Ask />);
    await screen.findByRole("option", { name: "Anime News Network" });
    await userEvent.selectOptions(screen.getByLabelText("Site"), "ann");
    await userEvent.click(screen.getByRole("radio", { name: "GraphRAG" }));
    expect(screen.getByLabelText("Site")).toBeDisabled();
    await ask("Dragon Ball GT is a sequel to which series?");
    expect(await screen.findByText(/Graph walked: 1 fact from Dragon Ball GT/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Dragon Ball GT in the graph" })).toHaveAttribute(
      "href", "/graph?node=5",
    );
    expect(api.calls.find((c) => c.path === "/ask")?.body).toEqual({
      question: "Dragon Ball GT is a sequel to which series?", mode: "graph",
    });
  });

  it("explains a busy model instead of failing silently", async () => {
    fakeApi({ "/sites": SITES, "POST /ask": [503, { detail: "no worker answered within 180s" }] });
    renderAt("/ask", <Ask />);
    await ask("Who directed One Piece?");
    expect(await screen.findByRole("alert")).toHaveTextContent(/no worker answered within 180s/);
  });
});
