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

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
});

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
    expect(cite.getAttribute("href")).toMatch(/^#t\d+-citation-1$/);
    expect(document.querySelector(cite.getAttribute("href")!)).toHaveTextContent("Dragon Ball Z (TV)");
    const citations = screen.getByRole("region", { name: "Citations" });
    expect(within(citations).getByRole("link", { name: "Dragon Ball Z (TV)" })).toHaveAttribute(
      "href", CITATION.url,
    );
    expect(within(citations).getByRole("link", { name: "Our copy" })).toHaveAttribute(
      "href", "/documents/42",
    );
    expect(within(citations).getByText(/Series Director/)).toBeInTheDocument();
    expect(api.calls.find((c) => c.path === "/ask")?.body).toEqual({
      question: "Who directed Dragon Ball Z?", mode: "auto", progress_id: expect.any(String),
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

  it("shows the way the backend chose and the facts walked", async () => {
    const api = fakeApi({
      "/sites": SITES,
      "POST /ask": answer({
        mode: "graph",
        route: { mode: "graph", reason: "Two steps: the sequel, then its director.", by: "model",
                 model: "groq:openai/gpt-oss-20b" },
        trace: [
          { step: "route", label: "Chose GraphRAG", at_ms: 700,
            detail: { mode: "graph", reason: "Two steps: the sequel, then its director.",
                      by: "model", model: "groq:openai/gpt-oss-20b" } },
          { step: "embed", label: "Turned the question into a vector", at_ms: 900,
            detail: { dimensions: 384 } },
        ],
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
    expect(screen.queryByRole("radio")).not.toBeInTheDocument(); // the user does not choose
    await ask("Dragon Ball GT is a sequel to which series?");
    expect(await screen.findByText(/Graph walked: 1 fact from Dragon Ball GT/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Dragon Ball GT in the graph" })).toHaveAttribute(
      "href", "/graph?node=5",
    );
    const steps = screen.getByRole("region", { name: "How this answer is made" });
    expect(within(steps).getByText("Answered with")).toBeInTheDocument();
    expect(within(steps).getByText(/Decided by groq:openai\/gpt-oss-20b/)).toBeInTheDocument();
    expect(within(steps).getByText("Embed the question")).toBeInTheDocument();
    expect(api.calls.find((c) => c.path === "/ask")?.body).toMatchObject({ mode: "auto" });
  });

  it("sends a chosen site with the question", async () => {
    const api = fakeApi({ "/sites": SITES, "POST /ask": answer() });
    renderAt("/ask", <Ask />);
    await screen.findByRole("option", { name: "Anime News Network" });
    await userEvent.selectOptions(screen.getByLabelText("Site"), "ann");
    expect(screen.getByText(/one site: always RAG/)).toBeInTheDocument();
    await ask("Who directed Dragon Ball Z?");
    await screen.findByRole("link", { name: "Source 1" });
    expect(api.calls.find((c) => c.path === "/ask")?.body).toMatchObject({ site: "ann" });
  });

  it("explains a busy model instead of failing silently", async () => {
    fakeApi({ "/sites": SITES, "POST /ask": [503, { detail: "no worker answered within 180s" }] });
    renderAt("/ask", <Ask />);
    await ask("Who directed One Piece?");
    expect(await screen.findByRole("alert")).toHaveTextContent(/no worker answered within 180s/);
  });

  it("keeps earlier questions in the thread, each with its own answer", async () => {
    let n = 0;
    fakeApi({
      "/sites": SITES,
      "POST /ask": () => {
        n += 1;
        return [200, answer({ answer: `Answer number ${n} [1].` })];
      },
    });
    renderAt("/ask", <Ask />);
    await ask("First question?");
    await screen.findByText(/Answer number 1/);
    await ask("Second question?");
    await screen.findByText(/Answer number 2/);
    expect(screen.getByText("First question?")).toBeInTheDocument();
    expect(screen.getByText(/Answer number 1/)).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "Source 1" }).map((a) => a.getAttribute("href"));
    expect(new Set(links).size).toBe(2);
    await userEvent.click(screen.getByRole("button", { name: /New chat/ }));
    expect(screen.queryByText("First question?")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "What would you like to know?" })).toBeInTheDocument();
  });

  it("sends a suggestion at once and lets the backend choose the way", async () => {
    const api = fakeApi({ "/sites": SITES, "POST /ask": answer({ mode: "graph" }) });
    renderAt("/ask", <Ask />);
    await userEvent.click(screen.getByRole("button", { name: /Two hops/ }));
    await screen.findByRole("link", { name: "Source 1" });
    expect(api.calls.find((c) => c.path === "/ask")?.body).toMatchObject({
      question: "Who was the series director of the series Dragon Ball GT is a sequel to?",
      mode: "auto",
    });
  });

  it("asks a failed question again from the thread", async () => {
    let calls = 0;
    fakeApi({
      "/sites": SITES,
      "POST /ask": () => {
        calls += 1;
        return calls === 1 ? [503, { detail: "rate limited" }] : [200, answer()];
      },
    });
    renderAt("/ask", <Ask />);
    await ask("Who directed Dragon Ball Z?");
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Source 1" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getAllByText("Who directed Dragon Ball Z?")).toHaveLength(1);
  });

  it("keeps the thread when the page is opened again in the same tab", async () => {
    fakeApi({ "/sites": SITES, "POST /ask": answer() });
    const first = renderAt("/ask", <Ask />);
    await ask("Who directed Dragon Ball Z?");
    await screen.findByRole("link", { name: "Source 1" });
    first.unmount();
    renderAt("/ask", <Ask />);
    expect(screen.getByText("Who directed Dragon Ball Z?")).toBeInTheDocument();
    expect(screen.getByText(/Daisuke Nishio directed it/)).toBeInTheDocument();
  });

  it("sends the last exchanges so a follow-up is read in context", async () => {
    let n = 0;
    const api = fakeApi({
      "/sites": SITES,
      "POST /ask": () => {
        n += 1;
        if (n === 1) return [200, answer({ question: "Who directed Dragon Ball Z?" })];
        const read = "Who composed the music of Dragon Ball Z?";
        return [200, answer({
          question: read, answer: "Shunsuke Kikuchi [1].",
          route: { mode: "rag", reason: "One fact.", by: "model", model: "m", question: read },
          trace: [{ step: "route", label: "Chose RAG", at_ms: 500,
                    detail: { mode: "rag", reason: "One fact.", by: "model", model: "m",
                              question: read } }],
        })];
      },
    });
    renderAt("/ask", <Ask />);
    await ask("Who directed Dragon Ball Z?");
    await screen.findByText(/Daisuke Nishio directed it/);
    await ask("And the music?");
    await screen.findByText(/Shunsuke Kikuchi/);
    const bodies = api.calls.filter((c) => c.path === "/ask").map((c) => c.body as Record<string, unknown>);
    expect(bodies[0]).not.toHaveProperty("history");
    expect(bodies[1]!.history).toEqual([
      { question: "Who directed Dragon Ball Z?", answer: "Daisuke Nishio directed it [1]." },
    ]);
    expect(screen.getByText("Who composed the music of Dragon Ball Z?")).toBeInTheDocument();
  });

  it("explains a question too far from every page", async () => {
    fakeApi({
      "/sites": SITES,
      "POST /ask": answer({
        answer: "Nothing in the crawled pages is close enough to this question to answer it.",
        refused: true, refusal_reason: "too_far", citations: [], sources: [],
      }),
    });
    renderAt("/ask", <Ask />);
    await ask("What is the capital of France?");
    expect(await screen.findByRole("heading", { name: "Not in the sources" })).toBeInTheDocument();
    expect(screen.getByText(/close enough to this question/)).toBeInTheDocument();
  });
});
