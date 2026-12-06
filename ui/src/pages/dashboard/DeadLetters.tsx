// Admin only: jobs that failed every attempt. Retry sends one again with fresh
// attempts, once per click; the panel then follows it ("running again",
// "recovered", or back in the list as "failed again").

import { useCallback, useState } from "react";

import { api, ApiError, type DeadLetter, type Health } from "../../api";
import { Icon } from "../../components/Icon";
import { Robot } from "../../components/Robot";
import { BusyButton, Loading, Spinner } from "../../components/Spinner";
import { ago } from "../../format";
import { useToast } from "../../toast";
import { usePolling } from "../../usePolling";
import { message, REFRESH_MS } from "./shared";

interface Letters {
  dead: DeadLetter[];
  total: number;
  retried: DeadLetter[];
  resolved: DeadLetter[];
}

export function DeadLetters({
  health,
  onRetried,
}: {
  health: Health | null;
  onRetried: () => void;
}) {
  const notify = useToast();
  const load = useCallback(async (): Promise<Letters> => {
    const [dead, retried, resolved] = await Promise.all([
      api.deadLetters({ status: "dead", limit: 20 }),
      api.deadLetters({ status: "retried", limit: 10 }),
      api.deadLetters({ status: "resolved", limit: 5 }),
    ]);
    return { dead: dead.items, total: dead.total, retried: retried.items, resolved: resolved.items };
  }, []);
  const dlq = usePolling(load, REFRESH_MS);
  const [sending, setSending] = useState<ReadonlySet<number>>(new Set());
  const [sent, setSent] = useState<ReadonlySet<number>>(new Set()); // retried from this page

  const queueDown = health !== null && health.queue === null;
  const noWorkers = health?.workers?.active === 0;

  async function retry(letter: DeadLetter) {
    if (sending.has(letter.id)) return;
    setSending((s) => new Set(s).add(letter.id));
    try {
      await api.retryDeadLetter(letter.id);
      setSent((s) => new Set(s).add(letter.id));
      notify("info", `Sent again: ${letter.url}`);
      onRetried();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && err.message.includes("cancelled")) {
        notify("bad", "Its crawl was cancelled, so this job cannot run again.");
      } else if (err instanceof ApiError && err.status === 409) {
        notify("info", "That job was already sent again.");
      } else {
        notify("bad", `The retry did not go out: ${message(err)}`);
      }
    } finally {
      setSending((s) => {
        const next = new Set(s);
        next.delete(letter.id);
        return next;
      });
      dlq.refresh();
    }
  }

  const data = dlq.data;
  const stranded = data?.dead.filter((d) => d.retryable === false).length ?? 0;
  const recent = data
    ? [...data.retried, ...data.resolved.filter((r) => sent.has(r.id) || isRecent(r))]
    : [];

  return (
    <div className="panel dlq">
      <div className="dlq-head">
        <Robot mood="waiting" size={46} />
        <div>
          <h2>
            Dead-letter queue {data && <span className="badge violet">{data.total}</span>}
          </h2>
          <p className="muted">
            Jobs that failed every attempt. Retrying sends a job again with fresh attempts.
          </p>
        </div>
      </div>
      {dlq.error && <p className="error">{dlq.error}</p>}
      {queueDown && (
        <p className="note warn">
          <Icon name="warning" /> <span>The job queue is not answering, so retries are paused.</span>
        </p>
      )}
      {!queueDown && noWorkers && (
        <p className="note warn">
          <Icon name="warning" />{" "}
          <span>No workers are running. A retried job waits in the queue until one starts.</span>
        </p>
      )}
      {stranded > 0 && (
        <p className="note">
          {stranded === 1 ? "One job belongs" : `${stranded} jobs belong`} to a cancelled crawl and
          cannot run again. Start a new crawl of the site to fetch {stranded === 1 ? "it" : "them"}.
        </p>
      )}
      {!data ? (
        <Loading />
      ) : data.dead.length === 0 ? (
        <p className="muted empty-state">Empty: no job is waiting for a retry.</p>
      ) : (
        <div className="scroll">
          <table className="data">
            <thead>
              <tr>
                <th>URL</th>
                <th>Last error</th>
                <th>Attempts</th>
                <th>Failed</th>
                <th>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.dead.map((d) => (
                <tr key={d.id}>
                  <td className="url">
                    {d.url}
                    {d.kind === "index" && <span className="badge">indexing</span>}
                    {sent.has(d.id) && <span className="badge bad">failed again</span>}
                    {d.retryable === false && <span className="badge">crawl cancelled</span>}
                  </td>
                  <td>{d.last_error}</td>
                  <td className="num">{d.attempts}</td>
                  <td>{ago(d.failed_at)}</td>
                  <td className="actions">
                    <BusyButton
                      className="violet"
                      busy={sending.has(d.id)}
                      busyText="Sending…"
                      disabled={queueDown || d.retryable === false}
                      title={
                        d.retryable === false
                          ? "Its crawl was cancelled, so this job cannot run again"
                          : queueDown
                            ? "The job queue is not answering"
                            : undefined
                      }
                      onClick={() => void retry(d)}
                    >
                      Retry
                    </BusyButton>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {recent.length > 0 && (
        <>
          <h3>Sent again</h3>
          <ul className="retries">
            {recent.map((r) => (
              <li key={r.id}>
                {r.status === "retried" ? (
                  <span className="badge warn live">
                    <Spinner /> running again
                  </span>
                ) : (
                  <span className="badge good">recovered</span>
                )}{" "}
                <span className="url">{r.url}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** Retried in the last 15 minutes. */
function isRecent(letter: DeadLetter): boolean {
  return letter.retried_at ? Date.now() - new Date(letter.retried_at).getTime() < 15 * 60_000 : false;
}
