// The dock: where queued jobs wait as parcels, idle workers stand by, and pages
// that are waiting for another attempt wobble until their turn.

import type { CrawlError, Health } from "../../api";
import { Icon } from "../Icon";
import { Robot } from "../Robot";
import type { Worker } from "./helpers";
import { WorkerBot } from "./WorkerBot";

const MAX_PARCELS = 24;

export function Dock({
  health,
  idle,
  retrying,
  names,
}: {
  health: Health | null;
  idle: Worker[];
  retrying: CrawlError[];
  names: Map<string, string>;
}) {
  const backlog = health?.queue?.backlog ?? 0;
  const noWorkers = health !== null && (health.workers?.list.length ?? 0) === 0;
  return (
    <div className="dock">
      <div className="dock-sign">
        <h3>
          <Icon name="box" /> Dock
        </h3>
        <p>
          {health?.queue ? (
            <>
              <strong>{backlog}</strong> {backlog === 1 ? "job waits" : "jobs wait"} in the queue
            </>
          ) : health ? (
            "The queue is not answering"
          ) : (
            "Checking the queue…"
          )}
        </p>
      </div>
      <div className="parcels" aria-hidden="true">
        {Array.from({ length: Math.min(backlog, MAX_PARCELS) }, (_, i) => (
          <span key={i} className="parcel" />
        ))}
        {backlog > MAX_PARCELS && <span className="parcel-more">+{backlog - MAX_PARCELS}</span>}
      </div>
      <ul className="crew" aria-label="Workers at the dock">
        {idle.map((w) => (
          <WorkerBot key={w.name} worker={w} nickname={names.get(w.name) ?? w.name} />
        ))}
        {retrying.map((e) => (
          <li
            key={e.url}
            className="bot"
            data-tip={`Trying again after attempt ${e.attempts}: ${e.last_error ?? ""}\n${e.url}`}
          >
            <Robot mood="retrying" size={36} />
            <span className="bot-tag retry">retry</span>
          </li>
        ))}
        {noWorkers && (
          <li className="crew-empty">No workers are running. Start one with docker compose.</li>
        )}
      </ul>
    </div>
  );
}
