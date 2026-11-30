// Small pure helpers shared by the yard's parts and the workers table.

import type { Crawl, CrawlUrl, Health, Site } from "../../api";

export type Worker = NonNullable<Health["workers"]>["list"][number];

export function hostOf(url: string): string | null {
  try {
    return new URL(url).host;
  } catch {
    return null;
  }
}

/** The configured site a URL belongs to, by host. */
export function siteOf(url: string | null, sites: Site[]): Site | undefined {
  if (!url) return undefined;
  const host = hostOf(url);
  return sites.find((s) => hostOf(s.base_url) === host);
}

export function siteName(key: string, sites: Site[] | null): string {
  return sites?.find((s) => s.key === key)?.name ?? key;
}

/** What fits on a building's sign. */
const SIGNS: Record<string, string> = {
  ann: "ANN",
  anichart: "AniChart",
  anisearch: "aniSearch",
  testsite: "Test Site",
};

export function signOf(site: Site): string {
  return SIGNS[site.key] ?? site.name;
}

export function isActive(crawl: Crawl): boolean {
  return crawl.status === "running" || crawl.status === "queued";
}

export function rate(perSecond: number): string {
  if (perSecond >= 1) return `${perSecond} ${perSecond === 1 ? "page" : "pages"} a second`;
  return `one page every ${Math.round(1 / perSecond)} s`;
}

/** 1234 -> "1.2k": counts on a building's sign stay short. */
export function compact(n: number): string {
  return n >= 1000 ? `${(n / 1000).toFixed(n >= 10_000 ? 0 : 1)}k` : String(n);
}

/**
 * Friendly, stable names: workers sorted by container id are Robo-1, Robo-2, ...
 * The real id stays in the tooltip and the workers table.
 */
export function nicknames(workers: Worker[]): Map<string, string> {
  const sorted = [...workers].sort((a, b) => a.name.localeCompare(b.name));
  return new Map(sorted.map((w, i) => [w.name, `Robo-${i + 1}`]));
}

export function describe(u: CrawlUrl): string {
  const error = u.last_error ? `: ${u.last_error}` : "";
  const tries = u.attempts > 1 ? ` after ${u.attempts} attempts` : "";
  return `${u.url}${error}${tries}`;
}
