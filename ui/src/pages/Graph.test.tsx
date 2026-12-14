import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { fakeApi, renderAt } from "../test-utils";
import { Graph } from "./Graph";

// Cytoscape needs a real canvas: the tests use the list of facts instead,
// which is also how a keyboard or screen reader uses the page.
vi.mock("../components/GraphCanvas", () => ({
  GraphCanvas: ({ center }: { center: { name: string } }) => (
    <div data-testid="canvas">{center.name}</div>
  ),
}));

const ONE_PIECE = { id: 1, type: "Anime", name: "One Piece", key: "one piece|1999" };
const TOEI = { id: 2, type: "Studio", name: "Toei Animation", key: "toei" };

const NEIGHBOURS = {
  node: ONE_PIECE,
  aliases: ["One Piece", "ONE PIECE", "Wan Pisu"],
  depth: 1,
  nodes: [TOEI],
  edges: [
    { id: 30, type: "PRODUCED_BY", source: 1, target: 2, qualifier: "", depth: 1,
      evidence: 2, urls: ["https://www.anisearch.com/anime/2227,one-piece"] },
  ],
  truncated: false,
};

const EDGE = {
  id: 30, type: "PRODUCED_BY", qualifier: "", source: ONE_PIECE, target: TOEI,
  evidence: [
    { url: "https://www.anisearch.com/anime/2227,one-piece", document_id: 8, title: "One Piece",
      site: "anisearch", version: 1, source: "selector", extractor: "selector", field: "studio",
      span: "Toei Animation Co., Ltd.", chunk_id: null, chunk_text: null },
    { url: "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836", document_id: 9,
      title: "One Piece (TV 1999)", site: "ann", version: 2, source: "llm",
      extractor: "groq:openai/gpt-oss-120b", field: null,
      span: "Animation Production: Toei Animation", chunk_id: 77,
      chunk_text: "Staff\nAnimation Production: Toei Animation" },
  ],
};

function Where() {
  const location = useLocation();
  return <output data-testid="where">{location.pathname + location.search}</output>;
}

function renderGraph(path: string) {
  return renderAt(path, <Routes><Route path="/graph" element={<><Graph /><Where /></>} /></Routes>);
}

afterEach(() => vi.unstubAllGlobals());

describe("Graph", () => {
  it("finds a node by name and opens its neighbourhood", async () => {
    const api = fakeApi({
      "/graph/nodes": { query: "one", items: [{ ...ONE_PIECE, matched: "ONE PIECE", degree: 120 }] },
      "/graph/nodes/1/neighbors": NEIGHBOURS,
    });
    renderGraph("/graph");
    await userEvent.type(screen.getByLabelText("Node name"), "one pie{enter}");
    await userEvent.click(await screen.findByRole("button", { name: /One Piece/ }));
    expect(screen.getByTestId("where")).toHaveTextContent("/graph?node=1&depth=1");
    expect(await screen.findByTestId("canvas")).toHaveTextContent("One Piece");
    expect(screen.getByText(/Also known as: ONE PIECE · Wan Pisu/)).toBeInTheDocument();
    expect(api.calls.find((c) => c.path === "/graph/nodes")).toBeDefined();
  });

  it("changes the depth through the URL", async () => {
    const depths: string[] = [];
    fakeApi({
      "/graph/nodes/1/neighbors": ({ url }: { url: URL }) => {
        depths.push(url.searchParams.get("depth") ?? "");
        return [200, NEIGHBOURS];
      },
    });
    renderGraph("/graph?node=1");
    await screen.findByTestId("canvas");
    await userEvent.selectOptions(screen.getByLabelText("Depth"), "2");
    expect(screen.getByTestId("where")).toHaveTextContent("/graph?node=1&depth=2");
    await vi.waitFor(() => expect(depths).toEqual(["1", "2"]));
  });

  it("shows where a fact was read when it is picked", async () => {
    fakeApi({ "/graph/nodes/1/neighbors": NEIGHBOURS, "/graph/edges/30": EDGE });
    renderGraph("/graph?node=1&depth=1");
    const facts = await screen.findByRole("region", { name: "Facts" });
    await userEvent.click(within(facts).getByRole("button", { name: /PRODUCED_BY/ }));
    const panel = screen.getByRole("complementary", { name: "Edge" });
    expect(await within(panel).findByText("Read on 2 pages")).toBeInTheDocument();
    expect(within(panel).getByText("Toei Animation Co., Ltd.")).toBeInTheDocument();
    expect(within(panel).getByText("field: studio")).toBeInTheDocument();
    expect(within(panel).getByText("LLM: groq:openai/gpt-oss-120b")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "One Piece (TV 1999)" })).toHaveAttribute(
      "href", "https://www.animenewsnetwork.com/encyclopedia/anime.php?id=836",
    );
    expect(within(panel).getAllByRole("link", { name: "Our copy" })[1]).toHaveAttribute(
      "href", "/documents/9",
    );
    expect(within(panel).getByText("The passage it was read from")).toBeInTheDocument();
    // the card closes with its button or with Escape
    await userEvent.click(within(panel).getByRole("button", { name: "Close the evidence" }));
    expect(screen.queryByRole("complementary", { name: "Edge" })).not.toBeInTheDocument();
    await userEvent.click(within(facts).getByRole("button", { name: /PRODUCED_BY/ }));
    await screen.findByText("Read on 2 pages");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("complementary", { name: "Edge" })).not.toBeInTheDocument();
    await userEvent.click(within(facts).getByRole("button", { name: /PRODUCED_BY/ }));
    const again = screen.getByRole("complementary", { name: "Edge" });
    await within(again).findByText("Read on 2 pages");
    // a node in the panel re-centres the graph on it
    await userEvent.click(within(again).getByRole("button", { name: "Toei Animation" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/graph?node=2&depth=1");
  });
});
