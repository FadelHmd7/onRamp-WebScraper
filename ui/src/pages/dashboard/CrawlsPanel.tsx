// Recent crawls: status, progress, counts and time, with the errors of one
// crawl on demand. "Watch" shows a crawl's pages in the yard's lanes.

import { useCallback, useState } from "react";

import { api, type Crawl, type CrawlDetail, type Site } from "../../api";
import { Icon } from "../../components/Icon";
import { Loading } from "../../components/Spinner";
import { siteName } from "../../components/yard/helpers";
import { ago, duration, percent } from "../../format";
import { usePolling } from "../../usePolling";
import { REFRESH_MS } from "./shared";

const STATUS_TONE: Record<Crawl["status"], string> = {
  queued: "",
  running: "warn live",
  finished: "good",
  failed: "bad",
};

export function CrawlsPanel({
  crawls,
  error,
  sites,
  watchId,
  onWatch,
}: {
  crawls: Crawl[] | null;
  error: string | null;
  sites: Site[];
  watchId: string | null;
  onWatch: (id: string) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="panel">
      <h2>
        <Icon name="history" /> Recent crawls
      </h2>
      {error && <p className="error">{error}</p>}
      {crawls === null ? (
        <Loading />
      ) : crawls.length === 0 ? (
        <p className="muted">No crawls yet.</p>
      ) : (
        <div className="scroll">
          <table className="data">
            <thead>
              <tr>
                <th>Site</th>
                <th>Status</th>
                <th>Progress</th>
                <th>Stored / unchanged</th>
                <th>Errors</th>
                <th>Time</th>
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {crawls.map((c) => (
                <CrawlRow
                  key={c.id}
                  crawl={c}
                  name={siteName(c.site, sites)}
                  open={open === c.id}
                  watched={watchId === c.id}
                  onToggle={() => setOpen(open === c.id ? null : c.id)}
                  onWatch={() => onWatch(c.id)}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function CrawlRow({
  crawl,
  name,
  open,
  watched,
  onToggle,
  onWatch,
}: {
  crawl: Crawl;
  name: string;
  open: boolean;
  watched: boolean;
  onToggle: () => void;
  onWatch: () => void;
}) {
  const done = percent(crawl.done, crawl.total);
  return (
    <>
      <tr className={watched ? "watched" : undefined}>
        <td>
          <strong>{name}</strong>
          <div className="muted small">
            {crawl.mode}
            {crawl.whole_site === false ? ", custom seeds" : ""}, {ago(crawl.created_at)}
          </div>
        </td>
        <td>
          <span className={`badge ${STATUS_TONE[crawl.status]}`}>{crawl.status}</span>
        </td>
        <td>
          <div
            className="progress"
            role="progressbar"
            aria-valuenow={done}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label={`${crawl.site} progress`}
          >
            <span style={{ width: `${done}%` }} />
          </div>
          <span className="muted small">
            {crawl.done} / {crawl.total} ({done}%), {crawl.counts.queued} queued
          </span>
        </td>
        <td className="num">
          {crawl.counts.fetched} / {crawl.counts.unchanged}
        </td>
        <td>
          {crawl.errors > 0 ? (
            <span className="badge bad">{crawl.errors}</span>
          ) : (
            <span className="muted">0</span>
          )}
        </td>
        <td className="num">
          {duration(crawl.seconds)}
          {crawl.pages_per_minute !== null && (
            <div className="muted small">{Math.round(crawl.pages_per_minute)} pages/min</div>
          )}
        </td>
        <td className="actions">
          <button
            type="button"
            className="secondary"
            onClick={onWatch}
            aria-pressed={watched}
            disabled={watched}
          >
            <Icon name="eye" size={16} /> {watched ? "Watching" : "Watch"}
          </button>
          <button type="button" className="secondary" onClick={onToggle} aria-expanded={open}>
            {open ? "Hide" : "Details"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="details-row">
          <td colSpan={7}>
            <CrawlDetails id={crawl.id} />
          </td>
        </tr>
      )}
    </>
  );
}

function CrawlDetails({ id }: { id: string }) {
  const load = useCallback(() => api.crawl(id), [id]);
  const { data, error } = usePolling<CrawlDetail>(load, REFRESH_MS);
  if (error) return <p className="error">{error}</p>;
  if (!data) return <Loading />;
  return (
    <div>
      <ul className="counts">
        {Object.entries(data.counts).map(([status, n]) => (
          <li key={status}>
            <span className="muted">{status}</span> <strong>{n}</strong>
          </li>
        ))}
      </ul>
      {data.recent_errors.length === 0 ? (
        <p className="muted">No errors.</p>
      ) : (
        <table className="data">
          <thead>
            <tr>
              <th>URL</th>
              <th>Status</th>
              <th>Attempts</th>
              <th>Last error</th>
            </tr>
          </thead>
          <tbody>
            {data.recent_errors.map((e) => (
              <tr key={e.url}>
                <td className="url">{e.url}</td>
                <td>{e.status === "queued" ? "retrying" : e.status}</td>
                <td className="num">{e.attempts}</td>
                <td>{e.last_error}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
