// Ask a question: the answer comes only from the indexed pages, with numbered
// citations. RAG reads the best-matching chunks; GraphRAG starts from the
// knowledge graph's facts around the question's entities. The answer is
// written by a model on a worker, so it can take a while.

import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router";

import { type AskAnswer, type AskCitation, type AskMode, type Site, api, ApiError } from "../api";
import { Icon } from "../components/Icon";
import { Robot } from "../components/Robot";
import { BusyButton } from "../components/Spinner";

const EXAMPLES = [
  "Who was the series director of Dragon Ball Z according to ANN?",
  "Which studio made the series that Naruto: Shippuuden is a sequel to?",
  "The director of Dragon Ball Super: Broly also directed which One Piece movie?",
];

const REFUSALS: Record<string, string> = {
  no_sources: "No indexed passage matches this question.",
  uncited: "The passages found do not support an answer.",
  not_in_sources: "The passages found do not contain the answer.",
};

export function Ask() {
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<AskMode>("rag");
  const [site, setSite] = useState("");
  const [sites, setSites] = useState<Site[]>([]);
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<AskAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.sites().then(setSites).catch(() => setSites([]));
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (text.length < 3 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const body = { question: text, mode, site: mode === "rag" && site ? site : undefined };
      setAnswer(await api.ask(body));
    } catch (err: unknown) {
      setAnswer(null);
      setError(
        err instanceof ApiError && err.status === 503
          ? `No answer this time: ${err.message}. Try again in a minute.`
          : err instanceof Error
            ? err.message
            : String(err),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ask">
      <div className="page-head">
        <h1>
          <Icon name="spark" size={30} /> Ask
        </h1>
        <p className="muted">Answers from the pages the robots have read, and only from them.</p>
      </div>

      <form className="panel ask-form" onSubmit={submit}>
        <label className="ask-question">
          Question
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
            rows={2}
            maxLength={500}
            placeholder="Who directed the series that Boruto is a sequel to?"
          />
        </label>
        <div className="ask-controls">
          <fieldset className="segmented">
            <legend>Retrieval</legend>
            <label className={mode === "rag" ? "on" : ""}>
              <input
                type="radio"
                name="mode"
                value="rag"
                checked={mode === "rag"}
                onChange={() => setMode("rag")}
              />
              RAG
            </label>
            <label className={mode === "graph" ? "on" : ""}>
              <input
                type="radio"
                name="mode"
                value="graph"
                checked={mode === "graph"}
                onChange={() => setMode("graph")}
              />
              GraphRAG
            </label>
          </fieldset>
          <label>
            Site
            <select
              value={mode === "rag" ? site : ""}
              onChange={(e) => setSite(e.target.value)}
              disabled={mode === "graph"}
              aria-describedby={mode === "graph" ? "site-note" : undefined}
            >
              <option value="">All sites</option>
              {sites.map((s) => (
                <option key={s.key} value={s.key}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          <BusyButton
            type="submit"
            className="primary"
            busy={busy}
            busyText="Reading…"
            disabled={question.trim().length < 3}
          >
            Ask
          </BusyButton>
        </div>
        <p className="muted small mode-note" id="site-note">
          {mode === "rag"
            ? "RAG: the chunks that best match the question's words and meaning."
            : "GraphRAG: facts linked to the people and shows the question names, up to two hops away, on every site."}
        </p>
        {!answer && !busy && (
          <div className="examples">
            <span className="muted small">Try:</span>
            {EXAMPLES.map((example) => (
              <button
                type="button"
                className="chip-button"
                key={example}
                onClick={() => setQuestion(example)}
              >
                {example}
              </button>
            ))}
          </div>
        )}
      </form>

      <div aria-live="polite">
        {busy && (
          <div className="panel ask-waiting">
            <Robot mood="working" size={56} />
            <div>
              <strong>A robot is reading the sources…</strong>
              <p className="muted">
                The answer is written by a model on a worker; it usually takes 5 to 30 seconds.
              </p>
            </div>
          </div>
        )}
        {error && !busy && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {answer && !busy && <AnswerView answer={answer} />}
      </div>
    </section>
  );
}

function AnswerView({ answer }: { answer: AskAnswer }) {
  const mode = answer.mode === "graph" ? "GraphRAG" : "RAG";
  return (
    <>
      {answer.refused ? (
        <div className="panel answer refused">
          <Robot mood="waiting" size={52} />
          <div>
            <h2>Not in the sources</h2>
            <p>{answer.answer || REFUSALS[answer.refusal_reason ?? "not_in_sources"]}</p>
            {answer.refusal_reason && answer.answer !== REFUSALS[answer.refusal_reason] && (
              <p className="muted small">{REFUSALS[answer.refusal_reason]}</p>
            )}
          </div>
        </div>
      ) : (
        <div className="panel answer">
          <h2 className="visually-hidden">Answer</h2>
          <p className="answer-text">
            <CitedText text={answer.answer} />
          </p>
        </div>
      )}
      <p className="muted small answer-meta">
        {mode} · {answer.sources.length} source{answer.sources.length === 1 ? "" : "s"} read ·{" "}
        {answer.model} · {(answer.elapsed_ms / 1000).toFixed(1)} s
      </p>
      {answer.citations.length > 0 && (
        <section className="citations" aria-label="Citations">
          <h2>Sources cited</h2>
          <ol>
            {answer.citations.map((c) => (
              <CitationItem key={c.number} citation={c} />
            ))}
          </ol>
        </section>
      )}
      {answer.subgraph && answer.subgraph.edges.length > 0 && (
        <SubgraphFacts answer={answer} />
      )}
    </>
  );
}

/** The answer with each [n] turned into a link to its citation below. */
function CitedText({ text }: { text: string }) {
  const parts = text.split(/(\[\d+\])/);
  return (
    <>
      {parts.map((part, i) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (!match) return <span key={i}>{part}</span>;
        return (
          <a key={i} className="cite" href={`#citation-${match[1]}`} aria-label={`Source ${match[1]}`}>
            {match[1]}
          </a>
        );
      })}
    </>
  );
}

function CitationItem({ citation: c }: { citation: AskCitation }) {
  const section = c.heading_path.slice(1).join(" › ");
  return (
    <li id={`citation-${c.number}`} className="panel citation">
      <span className="cite-number" aria-hidden="true">
        {c.number}
      </span>
      <div>
        <h3>
          <a href={c.url} target="_blank" rel="noreferrer">
            {c.title}
          </a>
        </h3>
        <p className="hit-meta">
          <span className="badge site">{c.site}</span>
          {section && <span className="muted small">{section}</span>}
          <Link className="small" to={`/documents/${c.document_id}`}>
            Our copy
          </Link>
        </p>
        <p className="snippet">{c.snippet}</p>
      </div>
    </li>
  );
}

function SubgraphFacts({ answer }: { answer: AskAnswer }) {
  const graph = answer.subgraph!;
  const names = new Map(graph.nodes.map((n) => [n.id, n.name]));
  const shown = graph.edges.slice(0, 30);
  return (
    <details className="panel subgraph">
      <summary>
        Graph walked: {graph.edges.length} fact{graph.edges.length === 1 ? "" : "s"} from{" "}
        {graph.entities.map((e) => e.name).join(", ") || "no entity"}
      </summary>
      <p className="muted small">
        Edge types: {graph.edge_types.join(", ")}
        {graph.roles.length > 0 && ` · roles: ${graph.roles.join(", ")}`}
      </p>
      <ul className="facts">
        {shown.map((e) => (
          <li key={e.id}>
            <span>{names.get(e.source)}</span>{" "}
            <span className="edge-type">
              {e.type}
              {e.qualifier && ` (${e.qualifier})`}
            </span>{" "}
            <span>{names.get(e.target)}</span>
          </li>
        ))}
      </ul>
      {graph.entities[0] && (
        <Link to={`/graph?node=${graph.entities[0].id}`}>Open {graph.entities[0].name} in the graph</Link>
      )}
    </details>
  );
}
