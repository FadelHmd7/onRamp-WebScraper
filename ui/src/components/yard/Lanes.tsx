// The watched crawl's pages, newest first, in three lanes: finished pages carry
// a book home, pages in the dead-letter queue wait with their letter, and
// failed pages lie where they fell.

import type { Crawl, CrawlUrl, Page, Site } from "../../api";
import { percent } from "../../format";
import { Icon, type IconName } from "../Icon";
import { type Mood, Robot } from "../Robot";
import { describe, siteName } from "./helpers";
import type { Feed } from "./hooks";

export function Lanes({
  feed,
  crawl,
  sites,
}: {
  feed: Feed | null;
  crawl: Crawl | null;
  sites: Site[];
}) {
  if (!crawl) {
    return (
      <div className="lanes-empty">
        <Robot mood="idle" size={48} />
        <p>No crawl yet. When one starts, its pages line up here as they finish, wait or fail.</p>
      </div>
    );
  }
  const done = percent(crawl.done, crawl.total);
  return (
    <div className="lanes">
      <div className="lanes-head">
        <p>
          <strong>{siteName(crawl.site, sites)}</strong>, {crawl.mode} crawl, {crawl.status}
          {crawl.whole_site === false && " (custom seeds)"}
        </p>
        <div
          className="progress"
          role="progressbar"
          aria-valuenow={done}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Watched crawl progress"
        >
          <span style={{ width: `${done}%` }} />
        </div>
        <p className="muted">
          {crawl.done} of {crawl.total} pages done ({done}%), {crawl.counts.queued} still queued
        </p>
      </div>
      <Lane
        tone="done"
        icon="book"
        title="Finished"
        mood="done"
        page={feed?.done ?? null}
        note={
          crawl.counts.skipped > 0
            ? `${crawl.counts.skipped} more skipped by robots.txt or rules`
            : "Stored, or unchanged since last time."
        }
        empty="No page has finished yet."
      />
      <Lane
        tone="dlq"
        icon="mail"
        title="Dead-letter queue"
        mood="waiting"
        page={feed?.dead ?? null}
        note="Failed every attempt. An admin can send them again."
        empty="Nobody is waiting here."
      />
      <Lane
        tone="fail"
        icon="warning"
        title="Failed"
        mood="dead"
        page={feed?.failed ?? null}
        note="Permanent errors, such as a missing page."
        empty="No page has failed."
      />
    </div>
  );
}

function Lane({
  tone,
  icon,
  title,
  mood,
  page,
  note,
  empty,
}: {
  tone: "done" | "dlq" | "fail";
  icon: IconName;
  title: string;
  mood: Mood;
  page: Page<CrawlUrl> | null;
  note: string;
  empty: string;
}) {
  const more = page ? page.total - page.items.length : 0;
  return (
    <div className={`lane lane-${tone}`}>
      <div className="lane-label">
        <span className="lane-icon">
          <Icon name={icon} />
        </span>
        <h3>{title}</h3>
        <span className="lane-count" aria-label={`${title}: ${page ? page.total : "loading"}`}>
          {page ? page.total : "–"}
        </span>
        <p className="muted">{note}</p>
      </div>
      {page === null ? (
        <p className="muted lane-empty">Loading…</p>
      ) : page.items.length === 0 ? (
        <p className="muted lane-empty">{empty}</p>
      ) : (
        <ul className="lane-bots" aria-label={title}>
          {page.items.map((u) => (
            <li key={u.url} className="bot" data-tip={describe(u)}>
              <Robot mood={mood} size={34} />
              <span className="visually-hidden">{describe(u)}</span>
            </li>
          ))}
          {more > 0 && <li className="lane-more">+{more}</li>}
        </ul>
      )}
    </div>
  );
}
