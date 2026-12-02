// The yard: a live picture of the crawl, as a miniature robot city.
//
// Every yellow robot is a real worker container (from /health). A worker that
// is fetching a page stands in the doorway of that page's site; an idle one
// waits at the dock, where the queue's jobs are stacked as parcels. When a
// worker changes place it walks there (hooks.ts: useWalk).
//
// The lanes below show the watched crawl's pages (Lanes.tsx).

import { type ReactNode, useRef } from "react";

import type { Crawl, Health, Site } from "../../api";
import { ago } from "../../format";
import { Petals, Skyline, Tree } from "../Scenery";
import { Building } from "./Building";
import { Dock } from "./Dock";
import { isActive, nicknames, siteName, siteOf, type Worker } from "./helpers";
import { useFeed, useWalk } from "./hooks";
import { Lanes } from "./Lanes";

export function RobotYard({
  health,
  sites,
  crawls,
  watchId,
  onWatch,
  controls,
}: {
  health: Health | null;
  sites: Site[];
  crawls: Crawl[];
  watchId: string | null;
  onWatch: (id: string) => void;
  /** Shown between the heading and the city: the admin's start-a-crawl bar. */
  controls?: ReactNode;
}) {
  const workers = health?.workers?.list ?? [];
  const names = nicknames(workers);
  const bySite = new Map<string, Worker[]>();
  const atDock: Worker[] = [];
  for (const worker of [...workers].sort((a, b) => a.name.localeCompare(b.name))) {
    const site = siteOf(worker.current_url, sites);
    if (site) bySite.set(site.key, [...(bySite.get(site.key) ?? []), worker]);
    else atDock.push(worker);
  }

  const ground = useRef<HTMLDivElement>(null);
  const placement = workers
    .map((w) => `${w.name}@${siteOf(w.current_url, sites)?.key ?? "dock"}`)
    .sort()
    .join("|");
  useWalk(ground, placement);

  const feed = useFeed(watchId);
  const watched = crawls.find((c) => c.id === watchId) ?? null;
  const retrying = (feed?.detail.recent_errors ?? []).filter((e) => e.status === "queued");

  return (
    <section className="yard" aria-labelledby="yard-title">
      <div className="yard-head">
        <div>
          <h2 id="yard-title">The yard</h2>
          <p className="muted">
            Each yellow robot is one worker container. It walks to the site it is reading and back
            to the dock when it has nothing to do.
          </p>
        </div>
        {crawls.length > 0 && (
          <label className="watch">
            Watching
            <select value={watchId ?? ""} onChange={(e) => onWatch(e.target.value)}>
              {crawls.map((c) => (
                <option key={c.id} value={c.id}>
                  {siteName(c.site, sites)}, {c.mode}, {c.status} ({ago(c.created_at)})
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {controls}

      <div className="yard-scene">
        <div className="yard-sky" aria-hidden="true">
          <span className="orb" />
          <Skyline />
          <Tree className="tree-left" />
          <Tree className="tree-right" />
          <Petals />
        </div>
        <div className="yard-ground" ref={ground}>
          <Dock health={health} idle={atDock} retrying={retrying} names={names} />
          <div className="buildings">
            {sites.map((site) => (
              <Building
                key={site.key}
                site={site}
                crew={bySite.get(site.key) ?? []}
                crawl={crawls.find((c) => c.site === site.key && isActive(c)) ?? null}
                names={names}
              />
            ))}
          </div>
        </div>
      </div>

      <Lanes feed={feed} crawl={watched} sites={sites} />
    </section>
  );
}
