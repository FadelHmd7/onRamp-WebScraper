// The top row: queue length, workers, running crawls and the three services.

import type { ReactNode } from "react";

import type { Health } from "../../api";
import { Icon, type IconName } from "../../components/Icon";
import { Loading } from "../../components/Spinner";

export function SystemStats({ health, error }: { health: Health | null; error: string | null }) {
  if (!health) {
    return (
      <div className="stats">
        <div className="stat-card wide">
          {error ? <p className="error">{error}</p> : <Loading>Checking the system…</Loading>}
        </div>
      </div>
    );
  }
  const workers = health.workers;
  return (
    <div className="stats">
      <StatCard
        icon="queue"
        tone="blue"
        title="Queue length"
        value={health.queue ? health.queue.backlog : "–"}
        valueLabel="Queue length"
      >
        {health.queue
          ? `${health.queue.ready} waiting, ${health.queue.unacked} being worked on`
          : "RabbitMQ is not answering"}
      </StatCard>
      <StatCard
        icon="robot"
        tone="yellow"
        title="Workers"
        value={workers ? workers.active : "–"}
        valueLabel="Active workers"
      >
        {workers ? `${workers.busy} busy right now` : "Redis is not answering"}
      </StatCard>
      <StatCard icon="crawl" tone="green" title="Running crawls" value={health.running_crawls ?? "–"}>
        across all sites
      </StatCard>
      <div className="stat-card services-card">
        <h2>Services</h2>
        <ul className="services">
          {Object.entries(health.checks).map(([name, check]) => (
            <li key={name} className={check.ok ? "up" : "down"} title={check.error ?? `${check.ms} ms`}>
              {name} {check.ok ? "up" : "down"}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function StatCard({
  icon,
  tone,
  title,
  value,
  valueLabel,
  children,
}: {
  icon: IconName;
  tone: "blue" | "yellow" | "green";
  title: string;
  value: ReactNode;
  valueLabel?: string;
  children: ReactNode;
}) {
  return (
    <div className="stat-card">
      <span className={`stat-icon tone-${tone}`}>
        <Icon name={icon} size={22} />
      </span>
      <div>
        <h2>{title}</h2>
        <div className="stat" aria-label={valueLabel}>
          {value}
        </div>
        <p className="muted">{children}</p>
      </div>
    </div>
  );
}
