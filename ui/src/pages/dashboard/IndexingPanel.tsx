// Phase 2 indexing: the index queue, chunks per setting, the knowledge graph
// and what the models have cost so far. Polled like the rest of the dashboard.

import { api, type IndexStats } from "../../api";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Spinner";
import { usePolling } from "../../usePolling";
import { REFRESH_MS } from "./shared";

const number = new Intl.NumberFormat("en");

export function IndexingPanel() {
  const stats = usePolling(api.indexStats, REFRESH_MS);
  return (
    <section className="panel indexing" aria-labelledby="indexing-title">
      <h2 id="indexing-title">
        <Icon name="layers" size={22} /> Indexing
      </h2>
      {stats.error && !stats.data && <p className="error">{stats.error}</p>}
      {!stats.data && !stats.error && <Loading>Counting chunks…</Loading>}
      {stats.data && <Figures stats={stats.data} />}
    </section>
  );
}

function Figures({ stats }: { stats: IndexStats }) {
  const tokens = stats.models.reduce((sum, m) => sum + m.tokens_in + m.tokens_out, 0);
  const calls = stats.models.reduce((sum, m) => sum + m.calls, 0);
  return (
    <>
      <dl className="figures">
        <Figure label="Index queue" value={stats.queue ? stats.queue.backlog : "–"}>
          {stats.queue
            ? `${stats.queue.ready} waiting, ${stats.queue.unacked} running`
            : "RabbitMQ is not answering"}
        </Figure>
        {stats.chunks.map((c) => (
          <Figure key={c.setting} label={`Chunks (${c.setting})`} value={number.format(c.chunks)}>
            {number.format(c.versions)} of {number.format(stats.current_versions)} pages
          </Figure>
        ))}
        <Figure label="Graph" value={`${number.format(stats.graph.nodes)} nodes`}>
          {number.format(stats.graph.edges)} edges, {number.format(stats.graph.evidence)} evidence
          rows ({number.format(stats.graph.llm_evidence)} from the LLM, {stats.graph.rejected}{" "}
          rejected)
        </Figure>
        <Figure label="Model cost" value={`$${stats.cost_usd.toFixed(2)}`}>
          {number.format(calls)} calls, {number.format(tokens)} tokens ({number.format(stats.calls_today)} in the
          last 24 h)
        </Figure>
      </dl>
      {stats.models.length > 0 && (
        <details>
          <summary>Model calls by purpose</summary>
          <div className="scroll">
            <table className="data">
              <thead>
                <tr>
                  <th>Purpose</th>
                  <th>Calls</th>
                  <th>Failed</th>
                  <th>Tokens in</th>
                  <th>Tokens out</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>
                {stats.models.map((m) => (
                  <tr key={m.purpose}>
                    <td>{m.purpose}</td>
                    <td>{number.format(m.calls)}</td>
                    <td>{number.format(m.failed)}</td>
                    <td>{number.format(m.tokens_in)}</td>
                    <td>{number.format(m.tokens_out)}</td>
                    <td>${m.cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </>
  );
}

function Figure({ label, value, children }: { label: string; value: string | number; children: React.ReactNode }) {
  return (
    <div className="figure">
      <dt>{label}</dt>
      <dd>
        <span className="stat">{value}</span>
        <span className="muted small">{children}</span>
      </dd>
    </div>
  );
}
