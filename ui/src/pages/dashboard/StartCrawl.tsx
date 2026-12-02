// Admin only: start a full or incremental crawl of one site, from a bar in the yard. The API refuses a
// second whole-site crawl of a busy site and a crawl when the queue is down;
// this panel says why before anyone clicks, and explains a refusal after.

import { type FormEvent, useState } from "react";

import { api, ApiError, type Crawl, type Health, type Site } from "../../api";
import { Icon } from "../../components/Icon";
import { Spinner } from "../../components/Spinner";
import { isActive, siteName } from "../../components/yard/helpers";
import { ago } from "../../format";
import { useToast } from "../../toast";
import { message } from "./shared";

export function StartCrawl({
  sites,
  health,
  crawls,
  onStarted,
}: {
  sites: Site[] | null;
  health: Health | null;
  crawls: Crawl[] | null;
  onStarted: (crawl: Crawl | null) => void;
}) {
  const notify = useToast();
  const [site, setSite] = useState("");
  const [mode, setMode] = useState<"full" | "incremental">("full");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = site || sites?.[0]?.key || "";
  const name = siteName(chosen, sites);

  const running = crawls?.find((c) => c.site === chosen && isActive(c) && c.whole_site !== false);
  const queueDown = health !== null && health.queue === null;
  const blocked = running
    ? `${name} is already being crawled (started ${ago(running.created_at)}). Start another when it finishes.`
    : queueDown
      ? "The job queue is not answering, so a crawl cannot be sent. Check that RabbitMQ is running."
      : null;
  const noWorkers = health?.workers?.active === 0;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (blocked || busy) return;
    setBusy(true);
    setError(null);
    try {
      const crawl = await api.startCrawl({ site: chosen, mode });
      notify("good", `Crawl started: ${siteName(crawl.site, sites)}, ${crawl.mode}.`);
      onStarted(crawl);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setError(`${name} is already being crawled. Start another when it finishes.`);
        onStarted(null); // show the crawl that is running
      } else {
        setError(`The crawl did not start: ${message(err)}`);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="yard-start">
      <h3>
        <Icon name="star" /> Start a crawl <span className="chip">admin only</span>
      </h3>
      <form onSubmit={submit}>
        <label>
          Site
          <select
            value={chosen}
            onChange={(e) => {
              setSite(e.target.value);
              setError(null);
            }}
            disabled={!sites || busy}
          >
            {sites?.map((s) => (
              <option key={s.key} value={s.key}>
                {s.name} ({s.key})
              </option>
            ))}
          </select>
        </label>
        <label>
          Mode
          <select value={mode} onChange={(e) => setMode(e.target.value as typeof mode)} disabled={busy}>
            <option value="full">Full: download every page</option>
            <option value="incremental">Incremental: only what changed</option>
          </select>
        </label>
        <button
          type="submit"
          className="primary"
          disabled={busy || !chosen || blocked !== null || crawls === null}
          aria-describedby={blocked ? "start-blocked" : undefined}
          aria-busy={busy}
        >
          {busy ? (
            <>
              <Spinner /> Starting…
            </>
          ) : (
            "Start crawl"
          )}
        </button>
      </form>
      {blocked && (
        <p id="start-blocked" className="note warn">
          <Icon name="warning" /> <span>{blocked}</span>
        </p>
      )}
      {!blocked && noWorkers && (
        <p className="note warn">
          <Icon name="warning" />{" "}
          <span>No workers are running. The crawl will wait in the queue until one starts.</span>
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
