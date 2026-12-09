// Ask questions as a chat: each answer comes only from the indexed pages, with
// numbered citations. RAG reads the best-matching chunks; GraphRAG starts from
// the knowledge graph's facts around the question's entities. Each question is
// answered on its own (the model gets no earlier messages); the thread is kept
// for this browser tab only, so it survives a visit to the graph and back.

import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { type AskAnswer, type AskCitation, type AskMode, type Site, api, ApiError } from "../api";
import { Icon } from "../components/Icon";
import { Robot } from "../components/Robot";
import { Spinner } from "../components/Spinner";

interface Turn {
  id: number;
  question: string;
  mode: AskMode;
  /** The site the question was limited to; "" means every site. */
  site: string;
  status: "pending" | "done" | "error";
  startedAt: number;
  answer?: AskAnswer;
  error?: string;
}

const STORE = "onramp.ask.thread";

const SUGGESTIONS: { label: string; question: string; mode: AskMode }[] = [
  { label: "One fact", question: "Who directed Dragon Ball Super: Broly?", mode: "rag" },
  { label: "Two sites", question: "Compare One Piece's rating on ANN and aniSearch.", mode: "rag" },
  {
    label: "Two hops",
    question: "Who was the series director of the series Dragon Ball GT is a sequel to?",
    mode: "graph",
  },
  { label: "Not in the pages", question: "When was Akira Toriyama born?", mode: "rag" },
];

const REFUSALS: Record<string, string> = {
  no_sources: "No indexed passage matches this question.",
  uncited: "The passages found do not support an answer.",
  not_in_sources: "The passages found do not contain the answer.",
};

const MODE_NAMES: Record<AskMode, string> = { rag: "RAG", graph: "GraphRAG" };

function loadTurns(): Turn[] {
  try {
    const turns = JSON.parse(sessionStorage.getItem(STORE) ?? "[]") as Turn[];
    return turns.filter((t) => t.status !== "pending");
  } catch {
    return [];
  }
}

/** When a question is sent; also its id in the thread (one question runs at a time). */
function sentAt(): number {
  return Date.now();
}

function describe(err: unknown): string {
  if (err instanceof ApiError && err.status === 503) {
    return `No answer this time: ${err.message}. The free model allows a few questions a minute; try again shortly.`;
  }
  return err instanceof Error ? err.message : String(err);
}

export function Ask() {
  const [turns, setTurns] = useState<Turn[]>(loadTurns);
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<AskMode>("rag");
  const [site, setSite] = useState("");
  const [sites, setSites] = useState<Site[]>([]);
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.status === "pending");

  useEffect(() => {
    api.sites().then(setSites).catch(() => setSites([]));
  }, []);

  useEffect(() => {
    sessionStorage.setItem(STORE, JSON.stringify(turns.filter((t) => t.status !== "pending")));
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    end.current?.scrollIntoView?.({ behavior: still ? "auto" : "smooth", block: "end" });
  }, [turns]);

  // The box grows with the question, up to a limit.
  useEffect(() => {
    const box = input.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 200)}px`;
  }, [question]);

  function update(id: number, change: Partial<Turn>) {
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...change } : t)));
  }

  async function send(text: string, askMode: AskMode, askSite: string) {
    const q = text.trim();
    if (q.length < 3 || busy) return;
    const id = sentAt();
    const turnSite = askMode === "rag" ? askSite : "";
    setTurns((all) => [
      ...all,
      { id, question: q, mode: askMode, site: turnSite, status: "pending", startedAt: id },
    ]);
    setQuestion("");
    try {
      const answer = await api.ask({ question: q, mode: askMode, site: turnSite || undefined });
      update(id, { status: "done", answer });
    } catch (err: unknown) {
      update(id, { status: "error", error: describe(err) });
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(question, mode, site);
  }

  function retry(turn: Turn) {
    setTurns((all) => all.filter((t) => t.id !== turn.id));
    void send(turn.question, turn.mode, turn.site);
  }

  function siteName(key: string): string {
    return sites.find((s) => s.key === key)?.name ?? key;
  }

  function tag(turn: Turn): string {
    if (turn.mode === "graph") return "GraphRAG · every site";
    return `RAG · ${turn.site ? siteName(turn.site) : "every site"}`;
  }

  return (
    <section className="chat">
      <div className="chat-head">
        <h1>
          <Icon name="spark" size={26} /> Ask
        </h1>
        <p className="muted">Answers from the pages the robots have read, and only from them.</p>
        {turns.length > 0 && (
          <button
            type="button"
            className="ghost chat-new"
            onClick={() => setTurns([])}
            disabled={busy}
          >
            <Icon name="plus" /> New chat
          </button>
        )}
      </div>

      <div className="chat-thread" aria-live="polite">
        {turns.length === 0 ? (
          <Welcome
            onPick={(s) => {
              setMode(s.mode);
              void send(s.question, s.mode, site);
            }}
          />
        ) : (
          turns.map((turn) => (
            <TurnView key={turn.id} turn={turn} tag={tag(turn)} onRetry={() => retry(turn)} />
          ))
        )}
        <div ref={end} />
      </div>

      <form className="composer" onSubmit={submit}>
        <div className="composer-box">
          <textarea
            ref={input}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
            rows={1}
            maxLength={500}
            aria-label="Question"
            placeholder="Ask about Dragon Ball, One Piece, Naruto or Detective Conan…"
          />
          <button
            type="submit"
            className="send"
            aria-label="Ask"
            disabled={busy || question.trim().length < 3}
          >
            {busy ? <Spinner /> : <Icon name="send" size={20} />}
          </button>
        </div>
        <div className="composer-tools">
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
          <select
            className="site-select"
            aria-label="Site"
            value={mode === "rag" ? site : ""}
            onChange={(e) => setSite(e.target.value)}
            disabled={mode === "graph"}
            aria-describedby="mode-note"
          >
            <option value="">All sites</option>
            {sites.map((s) => (
              <option key={s.key} value={s.key}>
                {s.name}
              </option>
            ))}
          </select>
          <p className="muted small composer-note" id="mode-note">
            {mode === "rag"
              ? "Best-matching passages by words and meaning."
              : "Facts linked to the shows and people named, up to two hops, on every site."}{" "}
            Each question is answered on its own.
          </p>
        </div>
      </form>
    </section>
  );
}

function Welcome({ onPick }: { onPick: (s: (typeof SUGGESTIONS)[number]) => void }) {
  return (
    <div className="chat-welcome">
      <Robot mood="idle" size={78} />
      <h2>What would you like to know?</h2>
      <p className="muted">
        The robots have read Anime News Network, AniChart and aniSearch. Every answer cites the
        pages it came from, and says so when they do not have it.
      </p>
      <ul className="suggestions">
        {SUGGESTIONS.map((s) => (
          <li key={s.question}>
            <button type="button" className="suggestion" onClick={() => onPick(s)}>
              <span className="suggestion-label">
                {s.label}
                <span className="badge">{MODE_NAMES[s.mode]}</span>
              </span>
              <span className="suggestion-text">{s.question}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TurnView({ turn, tag, onRetry }: { turn: Turn; tag: string; onRetry: () => void }) {
  const mood =
    turn.status === "pending"
      ? "working"
      : turn.status === "error"
        ? "retrying"
        : turn.answer?.refused
          ? "waiting"
          : "idle";
  return (
    <article className="turn" aria-label={turn.question}>
      <div className="msg msg-user">
        <p className="bubble">{turn.question}</p>
        <span className="msg-tag">{tag}</span>
      </div>
      <div className="msg msg-bot">
        <span className="avatar" aria-hidden="true">
          <Robot mood={mood} size={30} />
        </span>
        <div className="msg-body">
          {turn.status === "pending" && <Typing startedAt={turn.startedAt} />}
          {turn.status === "error" && (
            <div className="bubble bot-error">
              <p role="alert">{turn.error}</p>
              <button type="button" className="ghost" onClick={onRetry}>
                Try again
              </button>
            </div>
          )}
          {turn.status === "done" && turn.answer && <AnswerView answer={turn.answer} turnId={turn.id} />}
        </div>
      </div>
    </article>
  );
}

function Typing({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(startedAt);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000));
  return (
    <div className="bubble typing">
      <span className="dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <span>
        <strong>Reading the sources…</strong>{" "}
        <span className="muted small">
          {seconds} s · a model on a worker writes the answer, usually in 5 to 30 s
        </span>
      </span>
    </div>
  );
}

function AnswerView({ answer, turnId }: { answer: AskAnswer; turnId: number }) {
  const prefix = `t${turnId}`;
  return (
    <>
      {answer.refused ? (
        <div className="bubble bot-answer refused">
          <h3>Not in the sources</h3>
          <p>{answer.answer || REFUSALS[answer.refusal_reason ?? "not_in_sources"]}</p>
          {answer.refusal_reason && answer.answer !== REFUSALS[answer.refusal_reason] && (
            <p className="muted small">{REFUSALS[answer.refusal_reason]}</p>
          )}
        </div>
      ) : (
        <div className="bubble bot-answer">
          <p className="answer-text">
            <CitedText text={answer.answer} prefix={prefix} />
          </p>
        </div>
      )}
      <p className="msg-meta muted small">
        <span className="badge">{MODE_NAMES[answer.mode]}</span> {answer.sources.length} source
        {answer.sources.length === 1 ? "" : "s"} read · {answer.model} ·{" "}
        {(answer.elapsed_ms / 1000).toFixed(1)} s
      </p>
      {answer.citations.length > 0 && (
        <section className="citations" aria-label="Citations">
          <h3 className="visually-hidden">Sources cited</h3>
          <ol className="source-cards">
            {answer.citations.map((c) => (
              <CitationCard key={c.number} citation={c} id={`${prefix}-citation-${c.number}`} />
            ))}
          </ol>
        </section>
      )}
      {answer.subgraph && answer.subgraph.edges.length > 0 && <SubgraphFacts answer={answer} />}
    </>
  );
}

/** The answer with each [n] turned into a link to its source card. */
function CitedText({ text, prefix }: { text: string; prefix: string }) {
  const parts = text.split(/(\[\d+\])/);
  return (
    <>
      {parts.map((part, i) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (!match) return <span key={i}>{part}</span>;
        return (
          <a
            key={i}
            className="cite"
            href={`#${prefix}-citation-${match[1]}`}
            aria-label={`Source ${match[1]}`}
          >
            {match[1]}
          </a>
        );
      })}
    </>
  );
}

function CitationCard({ citation: c, id }: { citation: AskCitation; id: string }) {
  const section = c.heading_path.slice(1).join(" › ");
  return (
    <li id={id} className="source-card">
      <span className="cite-number" aria-hidden="true">
        {c.number}
      </span>
      <div>
        <a className="source-title" href={c.url} target="_blank" rel="noreferrer">
          {c.title}
        </a>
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
    <details className="subgraph">
      <summary>
        <Icon name="graph" /> Graph walked: {graph.edges.length} fact
        {graph.edges.length === 1 ? "" : "s"} from{" "}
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
        <Link to={`/graph?node=${graph.entities[0].id}`}>
          Open {graph.entities[0].name} in the graph
        </Link>
      )}
    </details>
  );
}
