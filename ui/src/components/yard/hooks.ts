// The yard's two hooks: the watched crawl's live feed, and the walk animation.

import { type RefObject, useCallback, useLayoutEffect, useRef } from "react";

import { api, type CrawlDetail, type CrawlUrl, type Page } from "../../api";
import { usePolling } from "../../usePolling";

const REFRESH_MS = 3000;
export const LANE_SIZE = 16;

export interface Feed {
  id: string;
  detail: CrawlDetail;
  done: Page<CrawlUrl>;
  dead: Page<CrawlUrl>;
  failed: Page<CrawlUrl>;
}

/** The watched crawl and its newest finished, dead and failed URLs, refreshed every 3 s. */
export function useFeed(id: string | null): Feed | null {
  const load = useCallback(async (): Promise<Feed | null> => {
    if (!id) return null;
    const [detail, done, dead, failed] = await Promise.all([
      api.crawl(id),
      api.crawlUrls(id, ["fetched", "unchanged"], LANE_SIZE),
      api.crawlUrls(id, ["dead"], LANE_SIZE),
      api.crawlUrls(id, ["failed"], LANE_SIZE),
    ]);
    return { id, detail, done, dead, failed };
  }, [id]);
  const { data } = usePolling(load, REFRESH_MS);
  return data && data.id === id ? data : null; // never show another crawl's pages
}

/**
 * Walk: when an element marked data-walker changes place between renders, it
 * slides from the old place to the new one instead of jumping (FLIP). Skipped
 * when the reader prefers reduced motion.
 */
export function useWalk(container: RefObject<HTMLElement | null>, placement: string) {
  const last = useRef(new Map<string, DOMRect>());
  useLayoutEffect(() => {
    const root = container.current;
    if (!root) return;
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ?? false;
    const now = new Map<string, DOMRect>();
    root.querySelectorAll<HTMLElement>("[data-walker]").forEach((el) => {
      const key = el.dataset.walker ?? "";
      const rect = el.getBoundingClientRect();
      now.set(key, rect);
      const before = last.current.get(key);
      if (still || !before || typeof el.animate !== "function") return;
      const dx = before.left - rect.left;
      const dy = before.top - rect.top;
      if (Math.abs(dx) + Math.abs(dy) < 4) return;
      el.classList.add("walking");
      el.classList.toggle("facing-left", dx > 0);
      const walk = el.animate(
        [{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "translate(0, 0)" }],
        { duration: 1400, easing: "cubic-bezier(.45, 0, .25, 1)" },
      );
      const stop = () => el.classList.remove("walking", "facing-left");
      walk.onfinish = stop;
      walk.oncancel = stop;
    });
    last.current = now;
  }, [container, placement]);
}
