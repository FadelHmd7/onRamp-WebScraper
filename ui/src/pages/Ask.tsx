// Ask questions as a chat: each answer comes only from the indexed pages, with
// numbered citations. The backend chooses how to answer (RAG: the best-matching
// chunks; GraphRAG: the knowledge graph's facts around the question's
// entities; global: the community reports, for a whole franchise), and the
// page shows that choice and every step as the worker reports it
// (components/ask/Pipeline.tsx). The last few exchanges go with each question,
// so a follow-up ("who directed it?") is rewritten to stand alone before the
// search; the answer model itself sees only the sources. The thread is kept for
// this browser tab only, so it survives a visit to the graph and back.

import { type FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router";

import { type AskAnswer, type AskCitation, type AskStep, type Site, api, ApiError } from "../api";
import { historyOf } from "../components/ask/history";
import { Pipeline } from "../components/ask/Pipeline";
import { MODE_NAMES } from "../components/ask/walkLayout";
import { Icon } from "../components/Icon";
import { Robot } from "../components/Robot";
import { Spinner } from "../components/Spinner";

interface Turn {
  id: number;
  question: string;
  /** The site the question was limited to; "" means every site. */
  site: string;
  status: "pending" | "done" | "error";
  startedAt: number;
  /** Sent with the question; the page polls GET /ask/progress/{id} with it. */
  progressId: string;
  /** The steps reported so far, while pending. */
  steps?: AskStep[];
  /** Answered while this page was open: its steps stay unfolded. */
  fresh?: boolean;
  answer?: AskAnswer;
  error?: string;
}

const STORE = "onramp.ask.thread";
const POLL_MS = 600;

const SUGGESTIONS: { label: string; question: string; hint: string }[] = [
  {
    label: "One fact",
    question: "Who directed Dragon Ball Super: Broly?",
    hint: "one page has it",
  },
  {
    label: "Two sites",
    question: "Compare One Piece's rating on ANN and aniSearch.",
    hint: "a value on each site",
  },
  {
    label: "Two hops",
    question: "Who was the series director of the series Dragon Ball GT is a sequel to?",
    hint: "sequel, then director",
  },
  {
    label: "Big picture",
    question:
      "Besides the four main franchises, what other groups of anime does the collection cover?",
    hint: "community reports",
  },
  {
    label: "Not in the pages",
    question: "When was Akira Toriyama born?",
    hint: "should refuse",
  },
  {
    label: "Off topic",
    question: "What is the capital of France?",
    hint: "too far: no model call",
  },
];

function newProgressId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `p-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const REFUSALS: Record<string, string> = {
  no_sources: "No indexed passage matches this question.",
  uncited: "The passages found do not support an answer.",
  not_in_sources: "The passages found do not contain the answer.",
  too_far: "Nothing in the crawled pages is close enough to this question to answer it.",
};

function loadTurns(): Turn[] {
  try {
    const turns = JSON.parse(sessionStorage.getItem(STORE) ?? "[]") as Turn[];
    return turns.filter((t) => t.status !== "pending").map((t) => ({ ...t, fresh: false }));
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
  const [site, setSite] = useState("");
  const [sites, setSites] = useState<Site[]>([]);
  const input = useRef<HTMLTextAreaElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const busy = turns.some((t) => t.status === "pending");

  useEffect(() => {
    api
      .sites()
      .then(setSites)
      .catch(() => setSites([]));
  }, []);

  useEffect(() => {
    sessionStorage.setItem(STORE, JSON.stringify(turns.filter((t) => t.status !== "pending")));
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    end.current?.scrollIntoView?.({
      behavior: still ? "auto" : "smooth",
      block: "end",
    });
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

  async function send(text: string, askSite: string) {
    const q = text.trim();
    if (q.length < 3 || busy) return;
    const id = sentAt();
    const progressId = newProgressId();
    const history = historyOf(turns);
    setTurns((all) => [
      ...all,
      {
        id,
        question: q,
        site: askSite,
        status: "pending",
        startedAt: id,
        progressId,
        fresh: true,
      },
    ]);
    setQuestion("");
    try {
      const answer = await api.ask({
        question: q,
        mode: "auto",
        site: askSite || undefined,
        progress_id: progressId,
        history: history.length > 0 ? history : undefined,
      });
      update(id, { status: "done", answer, steps: undefined });
    } catch (err: unknown) {
      update(id, { status: "error", error: describe(err) });
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send(question, site);
  }

  function retry(turn: Turn) {
    setTurns((all) => all.filter((t) => t.id !== turn.id));
    void send(turn.question, turn.site);
  }

  function siteName(key: string): string {
    return sites.find((s) => s.key === key)?.name ?? key;
  }

  function tag(turn: Turn): string {
    return turn.site ? `${siteName(turn.site)} only` : "every site";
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
          <Welcome onPick={(s) => void send(s.question, site)} />
        ) : (
          turns.map((turn) => (
            <TurnView
              key={turn.id}
              turn={turn}
              tag={tag(turn)}
              onRetry={() => retry(turn)}
              onSteps={(steps) => update(turn.id, { steps })}
            />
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
          <select
            className="site-select"
            aria-label="Site"
            value={site}
            onChange={(e) => setSite(e.target.value)}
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
            <Icon name="split" size={14} /> The backend chooses RAG, GraphRAG or a global search for
            each question
            {site ? " (one site: always RAG)" : ""}, and shows its steps. A follow-up is read with
            the last few messages.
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
                <span className="suggestion-hint">{s.hint}</span>
              </span>
              <span className="suggestion-text">{s.question}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function TurnView({
  turn,
  tag,
  onRetry,
  onSteps,
}: {
  turn: Turn;
  tag: string;
  onRetry: () => void;
  onSteps: (steps: AskStep[]) => void;
}) {
  const pending = turn.status === "pending";
  const report = useRef(onSteps);
  useEffect(() => {
    report.current = onSteps;
  });
  // While the worker answers, ask for its steps so far.
  useEffect(() => {
    if (!pending) return;
    let stop = false;
    let count = 0;
    const timer = setInterval(() => {
      api
        .askProgress(turn.progressId)
        .then((p) => {
          if (!stop && p.steps.length !== count) {
            count = p.steps.length;
            report.current(p.steps);
          }
        })
        .catch(() => undefined); // live steps are a nicety; the answer still comes
    }, POLL_MS);
    return () => {
      stop = true;
      clearInterval(timer);
    };
  }, [pending, turn.progressId]);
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
          {pending && (
            <>
              <Pipeline
                steps={turn.steps ?? []}
                live
                startedAt={turn.startedAt}
                asked={turn.question}
              />
              <Typing startedAt={turn.startedAt} steps={turn.steps ?? []} />
            </>
          )}
          {turn.status === "error" && (
            <div className="bubble bot-error">
              <p role="alert">{turn.error}</p>
              <button type="button" className="ghost" onClick={onRetry}>
                Try again
              </button>
            </div>
          )}
          {turn.status === "done" && turn.answer && (
            <AnswerView
              answer={turn.answer}
              turnId={turn.id}
              fresh={Boolean(turn.fresh)}
              asked={turn.question}
            />
          )}
        </div>
      </div>
    </article>
  );
}

function Typing({ startedAt, steps }: { startedAt: number; steps: AskStep[] }) {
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
        <strong>
          {steps.length > 0 ? steps[steps.length - 1]!.label : "Sending the question to a worker"}…
        </strong>{" "}
        <span className="muted small">{seconds} s · usually 5 to 30 s in all</span>
      </span>
    </div>
  );
}

function AnswerView({
  answer,
  turnId,
  fresh,
  asked,
}: {
  answer: AskAnswer;
  turnId: number;
  fresh: boolean;
  asked: string;
}) {
  const prefix = `t${turnId}`;
  return (
    <>
      {answer.trace && answer.trace.length > 0 && (
        <Replay answer={answer} open={fresh} asked={asked} />
      )}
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

/** The steps of a finished answer, folded under one line; "Replay" plays them again. */
function Replay({ answer, open, asked }: { answer: AskAnswer; open: boolean; asked: string }) {
  const [run, setRun] = useState(0);
  const steps = answer.trace ?? [];
  const reason = answer.route?.reason;
  return (
    <details className="pipeline-replay" open={open}>
      <summary>
        <Icon name="split" size={15} />
        <span>
          <strong>{MODE_NAMES[answer.mode]}</strong>
          {reason && <span className="muted"> · {reason}</span>}
        </span>
        <span className="muted small replay-count">{steps.length} steps</span>
      </summary>
      <Pipeline key={run} steps={steps} live={false} asked={asked} />
      <button
        type="button"
        className="ghost small replay-button"
        onClick={() => setRun((n) => n + 1)}
      >
        <Icon name="history" size={14} /> Replay
      </button>
    </details>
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
