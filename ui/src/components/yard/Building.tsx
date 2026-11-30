// One building per site. Same construction for all (gabled roof, name sign,
// corrugated wall, lit doorway where its workers stand), with its own colours
// and emblem by role: static, javascript, paginated or test.

import type { Crawl, Site } from "../../api";
import { percent } from "../../format";
import { Icon, type IconName } from "../Icon";
import { compact, rate, signOf, type Worker } from "./helpers";
import { WorkerBot } from "./WorkerBot";

const EMBLEM: Record<string, IconName> = {
  static: "book",
  javascript: "code",
  paginated: "list",
  test: "spark",
};

export function Building({
  site,
  crew,
  crawl,
  names,
}: {
  site: Site;
  crew: Worker[];
  crawl: Crawl | null;
  names: Map<string, string>;
}) {
  const done = crawl ? percent(crawl.done, crawl.total) : 0;
  return (
    <article
      className={`building building-${site.role} ${crew.length > 0 ? "busy" : ""}`}
      aria-label={site.name}
    >
      <div className="b-roof" aria-hidden="true">
        <svg viewBox="0 0 200 64" preserveAspectRatio="none" focusable="false">
          <path className="b-roof-shape" d="M100 3 197 52v10H3V52z" />
          <path className="b-roof-edge" d="M100 3 197 52M100 3 3 52" />
        </svg>
        <span className="b-emblem">
          <Icon name={EMBLEM[site.role] ?? "spark"} size={15} />
        </span>
      </div>
      <div className="b-wall">
        <h3 className="b-sign" title={site.name}>
          {signOf(site)}
        </h3>
        <p className="b-mode">
          {site.fetch_mode === "browser" ? "Opens a real browser" : "Reads plain HTML"}
          <span>{rate(site.requests_per_second)}</span>
        </p>
        {crawl ? (
          <div className="b-crawl">
            <span className="b-count">
              {compact(crawl.done)} / {compact(crawl.total)}
            </span>
            <div className="progress slim" aria-hidden="true">
              <span style={{ width: `${done}%` }} />
            </div>
            <span className="visually-hidden">
              {crawl.done} of {crawl.total} pages
            </span>
          </div>
        ) : (
          <p className="b-quiet">No crawl running</p>
        )}
        <div className="b-door">
          <ul className="crew" aria-label={`Workers at ${site.name}`}>
            {crew.map((w) => (
              <WorkerBot key={w.name} worker={w} nickname={names.get(w.name) ?? w.name} />
            ))}
          </ul>
        </div>
      </div>
    </article>
  );
}
