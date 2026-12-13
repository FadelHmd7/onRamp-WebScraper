// How an answer is made, step by step, as the worker reports it (A3/A4).
//
// While the worker answers, the steps arrive from GET /ask/progress/{id} and
// light up one by one; the next expected step pulses. Afterwards the same
// steps come with the answer (`trace`) and can be replayed. RAG shows its two
// searches merging; GraphRAG shows the walk, hop by hop (HopWalk); global
// search shows the community reports it ranked. A question too far from every
// passage stops after the search: the steps it skipped are greyed out.

import { type CSSProperties, useEffect, useState } from "react";

import type { AskMode, AskStep } from "../../api";
import { Icon, type IconName } from "../Icon";
import { HopWalk } from "./HopWalk";
import { MODE_NAMES, type WalkHop } from "./walkLayout";

const ORDER: Record<AskMode, string[]> = {
  rag: ["embed", "search", "fuse", "prompt", "answer", "cite"],
  graph: ["embed", "entities", "walk", "facts", "search", "prompt", "answer", "cite"],
  global: ["embed", "communities", "prompt", "answer", "cite"],
};

interface StepInfo {
  title: string;
  icon: IconName;
  explain: string;
}

const INFO: Record<string, StepInfo> = {
  embed: {
    title: "Embed the question",
    icon: "vector",
    explain:
      "A local model (bge-small) turns the question into 384 numbers that capture its meaning, on the CPU, for free.",
  },
  search: {
    title: "Search two ways",
    icon: "search",
    explain:
      "Keyword search (PostgreSQL full text) finds the question's words; vector search (an HNSW index over every chunk's vector) finds passages that mean the same thing.",
  },
  fuse: {
    title: "Fuse the two rankings",
    icon: "merge",
    explain:
      "Reciprocal Rank Fusion: a passage scores 1 / (60 + its rank) on each side, so one found by both rises to the top. At most half the sources come from one site.",
  },
  entities: {
    title: "Find the entities",
    icon: "target",
    explain:
      "The question's words are matched against the graph's names and aliases, longest first, and against the names' vectors.",
  },
  walk: {
    title: "Walk the graph",
    icon: "graph",
    explain:
      "One recursive SQL query follows the relations the question points at, hop by hop: hop 1 touches the entities, hop 2 their neighbours. No node twice on a path, never through a hub.",
  },
  facts: {
    title: "Write the facts as TOON",
    icon: "table",
    explain:
      "Each page's facts become one table: the field names once, then one row per fact, with only the part of the quote the row does not already say. Fewer tokens, so more facts fit in the prompt.",
  },
  communities: {
    title: "Rank the community reports",
    icon: "layers",
    explain:
      "Louvain grouped the graph into communities (a franchise, a studio's works), and a model wrote a short report on each, once. The reports closest to the question in meaning become the sources.",
  },
  prompt: {
    title: "Number the sources",
    icon: "list",
    explain: "The model gets only these numbered sources and must cite each fact as [n].",
  },
  answer: {
    title: "The model answers",
    icon: "chat",
    explain:
      "A language model on Groq's free tier writes the answer as JSON, or says the sources do not have it.",
  },
  cite: {
    title: "Check every citation",
    icon: "shield",
    explain:
      "The server keeps only citations of sources it gave the model; an answer with none left is shown as a refusal.",
  },
};

const GRAPH_SEARCH: StepInfo = {
  title: "Add passages",
  icon: "search",
  explain:
    "Hybrid search (keywords and vectors) adds the best passages too, in case a fact is only in a page's text.",
};

function num(value: unknown): number {
  return typeof value === "number" ? value : 0;
}

function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`;
}

export function Pipeline({
  steps,
  live,
  startedAt,
  asked,
}: {
  steps: AskStep[];
  /** True while the worker is still answering: the next step pulses. */
  live: boolean;
  startedAt?: number;
  /** The question as typed, to show when a follow-up was read differently. */
  asked?: string;
}) {
  const route = steps.find((s) => s.step === "route");
  const mode = (route?.detail.mode as AskMode | undefined) ?? null;
  const done = new Map(steps.map((s) => [s.step, s]));
  const order = mode ? ORDER[mode] : [];
  const next = live ? order.find((name) => !done.has(name)) : undefined;
  return (
    <section
      className={`pipeline ${live ? "is-live" : "is-replay"}`}
      aria-label="How this answer is made"
    >
      <RouteCard step={route} live={live} startedAt={startedAt} asked={asked} />
      {mode && (
        <ol className="pipe-steps">
          {order.map((name, i) => {
            const step = done.get(name);
            const state = step ? "done" : !live ? "skipped" : name === next ? "active" : "waiting";
            const info =
              (name === "search" && mode === "graph" ? GRAPH_SEARCH : INFO[name]) ?? INFO.answer!;
            return (
              <li
                key={name}
                className={`pipe-step ${state}`}
                style={{ "--i": i } as CSSProperties}
                aria-current={state === "active" ? "step" : undefined}
              >
                <span className="pipe-dot" aria-hidden="true">
                  <Icon name={step ? "check" : info.icon} size={15} />
                </span>
                <div className="pipe-body">
                  <p className="pipe-title">
                    <strong>{info.title}</strong>
                    {step && <span className="pipe-time">{seconds(step.at_ms)}</span>}
                    {state === "active" && (
                      <span className="pipe-time">
                        <Elapsed startedAt={startedAt} /> working…
                      </span>
                    )}
                    {state === "waiting" && <span className="visually-hidden">waiting</span>}
                    {state === "skipped" && <span className="visually-hidden">not needed</span>}
                  </p>
                  <p className="pipe-explain">{info.explain}</p>
                  {step && <Figure step={step} mode={mode} all={done} />}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}

function Elapsed({ startedAt }: { startedAt?: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, []);
  if (!startedAt) return null;
  return <>{Math.max(0, Math.floor((now - startedAt) / 1000))} s ·</>;
}

function RouteCard({
  step,
  live,
  startedAt,
  asked,
}: {
  step?: AskStep;
  live: boolean;
  startedAt?: number;
  asked?: string;
}) {
  const mode = step?.detail.mode as AskMode | undefined;
  const by = step?.detail.by as string | undefined;
  const model = step?.detail.model as string | null | undefined;
  const readAs = typeof step?.detail.question === "string" ? step.detail.question : "";
  const rewritten = Boolean(asked && readAs && readAs.trim() !== asked.trim());
  return (
    <div className={`route-card ${mode ? `chose-${mode}` : "deciding"}`}>
      <p className="route-title">
        <Icon name="split" size={16} />
        {mode ? (
          <strong>
            Answered with <span className="route-name">{MODE_NAMES[mode]}</span>
          </strong>
        ) : (
          <strong>Choosing RAG or GraphRAG… {live && <Elapsed startedAt={startedAt} />}</strong>
        )}
      </p>
      <div className="route-switch" aria-hidden="true">
        <span className="route-option rag">
          <Icon name="search" size={14} /> RAG
          <small>passages that match</small>
        </span>
        <span className="route-option graph">
          <Icon name="graph" size={14} /> GraphRAG
          <small>facts, hop by hop</small>
        </span>
        <span className="route-option global">
          <Icon name="layers" size={14} /> Global
          <small>community reports</small>
        </span>
        <span className="route-thumb" />
      </div>
      {step && (
        <p className="route-reason">
          {String(step.detail.reason ?? "")}{" "}
          <span className="muted small">
            {by === "model"
              ? `Decided by ${model ?? "the route model"}.`
              : by === "request"
                ? "Chosen in the request."
                : "Decided by a rule."}
          </span>
        </p>
      )}
      {rewritten && (
        <p className="route-read-as">
          <span className="muted">Read with the conversation as:</span> <q>{readAs}</q>
        </p>
      )}
    </div>
  );
}

interface Hit {
  title: string;
  site: string;
  keyword_rank: number | null;
  vector_rank: number | null;
}

function Figure({ step, mode, all }: { step: AskStep; mode: AskMode; all: Map<string, AskStep> }) {
  const d = step.detail;
  switch (step.step) {
    case "embed":
      return (
        <div className="fig fig-vector" aria-label={`${num(d.dimensions)} numbers`}>
          {Array.from({ length: 24 }, (_, i) => (
            <i
              key={i}
              style={
                {
                  "--h": ((i * 37) % 11) / 10 + 0.15,
                  "--j": i,
                } as CSSProperties
              }
            />
          ))}
          <span className="muted small">{num(d.dimensions)} numbers</span>
        </div>
      );
    case "search":
      return (
        <SearchLanes
          hits={(d.top as Hit[] | undefined) ?? []}
          detail={d}
          graph={mode === "graph"}
        />
      );
    case "fuse":
      return (
        <p className="fig fig-line small">
          <span className="chip strong">{num(d.kept)} sources kept</span>
          {Object.entries((d.sites as Record<string, number> | undefined) ?? {}).map(
            ([site, n]) => (
              <span key={site} className="chip">
                <span className="badge site">{site}</span> {n}
              </span>
            ),
          )}
          <span className="muted">at most {num(d.per_site)} per site</span>
        </p>
      );
    case "entities": {
      const entities = (d.entities as { id: number; name: string; type: string }[]) ?? [];
      return (
        <p className="fig fig-line">
          {entities.length === 0 && (
            <span className="muted small">No name from the graph found.</span>
          )}
          {entities.map((e, i) => (
            <span
              key={e.id}
              className={`chip entity type-${e.type}`}
              style={{ "--j": i } as CSSProperties}
            >
              {e.name} <small>{e.type}</small>
            </span>
          ))}
        </p>
      );
    }
    case "walk":
      return (
        <HopWalk
          entities={
            (all.get("entities")?.detail.entities as { id: number; name: string }[] | undefined) ??
            []
          }
          hops={(d.hops as WalkHop[] | undefined) ?? []}
          edges={num(d.edges)}
          maxDepth={num(d.max_depth)}
        />
      );
    case "facts": {
      const before = num(d.sentence_tokens);
      const after = num(d.toon_tokens);
      const saved = before > 0 ? Math.round((100 * (before - after)) / before) : 0;
      return (
        <div className="fig fig-tokens">
          <p className="small">
            <strong>{num(d.facts)}</strong> facts from <strong>{num(d.pages)}</strong> pages ·{" "}
            <span className="saving">{saved}% fewer tokens</span>
          </p>
          <TokenBar label="As sentences" value={before} max={before} />
          <TokenBar label="As TOON" value={after} max={before} accent />
        </div>
      );
    }
    case "prompt":
      return (
        <p className="fig fig-line small">
          <span className="chip strong">{num(d.sources)} sources</span>
          <span className="chip">about {num(d.tokens).toLocaleString()} tokens</span>
          {Boolean(d.facts_table) && <span className="chip">with a TOON facts table</span>}
        </p>
      );
    case "answer":
      return (
        <p className="fig fig-line small">
          <span className="chip">{String(d.model ?? "")}</span>
          <span className="chip">{seconds(num(d.ms))}</span>
          {Boolean(d.refused) && <span className="chip warn">said the sources lack it</span>}
        </p>
      );
    case "communities": {
      const top = (d.top as { title: string; similarity: number }[] | undefined) ?? [];
      return (
        <div className="fig">
          <p className="fig fig-line small">
            <span className="chip strong">
              {num(d.kept)} of {num(d.reports)} reports
            </span>
            {top.slice(0, 5).map((r, i) => (
              <span key={r.title} className="chip" style={{ "--j": i } as CSSProperties}>
                {r.title} <small>{r.similarity.toFixed(2)}</small>
              </span>
            ))}
          </p>
          <Threshold detail={d} />
        </div>
      );
    }
    case "cite":
      return (
        <p className="fig fig-line small">
          <span className="chip ok">{num(d.kept)} citations kept</span>
          {num(d.dropped) > 0 && <span className="chip warn">{num(d.dropped)} dropped</span>}
          {Boolean(d.refused) && <span className="chip warn">shown as not in the sources</span>}
        </p>
      );
    default:
      return null;
  }
}

/** The distance threshold: how close the best passage came, and what was dropped. */
function Threshold({ detail }: { detail: Record<string, unknown> }) {
  if (typeof detail.threshold !== "number") return null;
  const best = typeof detail.best_similarity === "number" ? detail.best_similarity : null;
  const far = best === null || best < detail.threshold;
  return (
    <p className="fig-line small threshold">
      <span className={`chip ${far ? "warn" : "ok"}`}>
        closest {best === null ? "none" : best.toFixed(2)} · threshold {detail.threshold.toFixed(2)}
      </span>
      {far ? (
        <span className="muted">too far from every source: refused without asking the model</span>
      ) : (
        num(detail.below_threshold) > 0 && (
          <span className="muted">{num(detail.below_threshold)} below it dropped</span>
        )
      )}
    </p>
  );
}

function TokenBar({
  label,
  value,
  max,
  accent,
}: {
  label: string;
  value: number;
  max: number;
  accent?: boolean;
}) {
  const share = max > 0 ? value / max : 0;
  return (
    <div className={`token-bar${accent ? " accent" : ""}`}>
      <span className="small">{label}</span>
      <span className="token-track">
        <span className="token-fill" style={{ "--share": share } as CSSProperties} />
      </span>
      <span className="small">{value.toLocaleString()} tokens</span>
    </div>
  );
}

function SearchLanes({
  hits,
  detail,
  graph,
}: {
  hits: Hit[];
  detail: Record<string, unknown>;
  graph: boolean;
}) {
  const keyword = hits.filter((h) => h.keyword_rank !== null);
  const vector = hits.filter((h) => h.vector_rank !== null);
  return (
    <div className="fig fig-lanes">
      <div className="search-lane">
        <p className="lane-title small">
          <Icon name="search" size={13} /> Keywords · {num(detail.keyword)}
        </p>
        <ul>
          {keyword.slice(0, 5).map((h, i) => (
            <li key={`${h.title}-${i}`} style={{ "--j": i } as CSSProperties}>
              <span className="badge site">{h.site}</span> {h.title}
            </li>
          ))}
        </ul>
      </div>
      <div className="search-lane">
        <p className="lane-title small">
          <Icon name="vector" size={13} /> Meaning · {num(detail.vector)}
        </p>
        <ul>
          {vector.slice(0, 5).map((h, i) => (
            <li key={`${h.title}-${i}`} style={{ "--j": i } as CSSProperties}>
              <span className="badge site">{h.site}</span> {h.title}
            </li>
          ))}
        </ul>
      </div>
      <p className="lane-both small muted">
        {num(detail.both)} found by both
        {graph ? ", added after the graph facts" : ""}
      </p>
      <Threshold detail={detail} />
    </div>
  );
}
