// Everyone: system status, the live yard of workers and pages, crawl progress
// and errors. Admins also: start a crawl, and retry jobs from the dead-letter
// queue. Everything refreshes every 3 seconds. The panels are in ./dashboard.

import { useCallback, useState } from "react";

import { api, type Site } from "../api";
import { AdminOnly, useAuth } from "../auth";
import { isActive } from "../components/yard/helpers";
import { RobotYard } from "../components/yard/RobotYard";
import { usePolling } from "../usePolling";
import { CrawlsPanel } from "./dashboard/CrawlsPanel";
import { DeadLetters } from "./dashboard/DeadLetters";
import { REFRESH_MS } from "./dashboard/shared";
import { StartCrawl } from "./dashboard/StartCrawl";
import { SystemStats } from "./dashboard/SystemStats";
import { WorkersPanel } from "./dashboard/WorkersPanel";

export function Dashboard() {
  const { user } = useAuth();
  const health = usePolling(api.health, REFRESH_MS);
  const loadCrawls = useCallback(() => api.crawls({ limit: 10 }), []);
  const crawls = usePolling(loadCrawls, REFRESH_MS);
  const sites = usePolling<Site[]>(api.sites, 60_000);
  const [picked, setPicked] = useState<string | null>(null);

  const list = crawls.data?.items ?? [];
  // Watch the crawl the user picked, else the newest one still running, else the newest.
  const watchId =
    (picked && list.some((c) => c.id === picked) ? picked : null) ??
    (list.find(isActive) ?? list[0])?.id ??
    null;

  return (
    <section className="dashboard">
      <div className="page-head">
        <h1>Dashboard</h1>
        <p className="live">Live: refreshed every {REFRESH_MS / 1000} seconds.</p>
      </div>
      <SystemStats health={health.data} error={health.error} />
      <div className={`dash-main ${user?.role === "admin" ? "with-side" : ""}`}>
        <AdminOnly>
          <StartCrawl
            sites={sites.data}
            health={health.data}
            crawls={crawls.data ? list : null}
            onStarted={(crawl) => {
              if (crawl) setPicked(crawl.id);
              crawls.refresh();
              health.refresh();
            }}
          />
        </AdminOnly>
        <RobotYard
          health={health.data}
          sites={sites.data ?? []}
          crawls={list}
          watchId={watchId}
          onWatch={setPicked}
        />
      </div>
      <CrawlsPanel
        crawls={crawls.data ? list : null}
        error={crawls.error}
        sites={sites.data ?? []}
        watchId={watchId}
        onWatch={setPicked}
      />
      <WorkersPanel health={health.data} />
      <AdminOnly>
        <DeadLetters
          health={health.data}
          onRetried={() => {
            crawls.refresh();
            health.refresh();
          }}
        />
      </AdminOnly>
    </section>
  );
}
