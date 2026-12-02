# Compliance

How the crawler follows each site's `robots.txt`, terms of service and rate limits. Checked on 2026-11-29, with our own User-Agent and robots.txt parser. This is report section 7.

## Rules for every site

- **robots.txt is checked before every request** (task S2), and the result is cached per host. Our `include` / `exclude` patterns in `config/sites.yaml` only narrow the crawl further; they never override robots.txt.
- **Descriptive User-Agent with a contact**, set by `USER_AGENT` in `.env`. The crawls used `onRamp-WebScraper/0.1 (+https://github.com/FadelHmd7/onRamp-WebScraper)`: the project's repository, where a site owner can reach the maintainer.
- **One shared rate limit per host**, enforced across all workers through Redis (task S3). Adding workers never raises the request rate to a site.
- **Backoff on 429 and 503**, honouring `Retry-After` (task W3).
- **Rendered pages contact only the hosts we list** (`browser_hosts`): the site's app and its data API. Ad networks and trackers are cut off, so the browser never makes requests that their own robots.txt files disallow.
- **No logins, paywalls or CAPTCHAs, and no bot-detection bypass.** A 401 or 403 response, or a CAPTCHA page, is treated as a permanent failure: the URL is not retried.
- **Page-level `nofollow`** (`<meta name="robots" content="nofollow">`) and link-level `rel="nofollow"` are honoured: such links are stored but never crawled. On aniSearch this keeps us off the per-star rating links.
- **Conditional requests** (`If-None-Match`, `If-Modified-Since`) on re-crawls where a site supports them. None of the three anime sites sends `ETag` or `Last-Modified` on its pages, so their re-crawls compare content hashes instead; the local test site uses both.
- **Cover images are never downloaded by the crawler.** A worker records only the cover's URL, read from the page it already fetched (`cover` in `sites.yaml`; ANN and aniSearch). The document page shows that image straight from the site's own image server, loaded by the viewer's browser with no referrer, and credits the site under it. No image is copied, stored or sent to anyone else.

## Per site

### A — Anime News Network encyclopedia (www.animenewsnetwork.com)

| | |
| --- | --- |
| Purpose | A news site with a community-edited encyclopedia of anime: titles, genres, themes, staff, episodes, releases. |
| robots.txt | For `User-agent: *`: disallows `/search`, `/encyclopedia/search/`, `/encyclopedia/anime-` (list pages), `/encyclopedia/reports`, sorted `releases.php` views and account pages. `Crawl-delay: 2` (it sits after a blank line, still inside the `*` group; the robots tests check we read it). One named bot is blocked entirely. Encyclopedia entries (`/encyclopedia/anime.php?id=N`) are allowed. |
| What we crawl | Only `^/encyclopedia/anime\.php\?id=\d+$`: the four franchises' TV series and the movies, specials and sequels they link to, to depth 2. |
| Terms | Its policy and copyright pages set no rule against crawling or automated access. The content stays ANN's: we store it for our own system and show it only to logged-in users. |
| Our rate | 1 request every 2 seconds (its `Crawl-delay: 2`), shared by all workers. |
| Crawl scope | At most 150 pages, about 5 minutes. |
| Page size | The per-episode staff and cast table is 2.2 million characters for One Piece, over our document limit, so it is removed from the content. The role → person pairs are kept in the `staff` field (ANN lists people alphabetically within a role, so this is the first name listed, not necessarily the main one). |

### B — AniChart (anichart.net)

| | |
| --- | --- |
| Purpose | Seasonal anime charts made by the AniList team: one page per season, one card per show. |
| robots.txt | The server answers `/robots.txt` with the app's own HTML page, so there are no rules and everything is allowed. The robots tests check that our parser reads it that way. |
| What we crawl | Season pages only, `^/(Winter\|Spring\|Summer\|Fall)-\d{4}$`. Season pages do not link to each other (the archive picks seasons with dropdowns), so the 164 seasons from Winter 1986 (Dragon Ball) to Fall 2026 are listed as seeds, at depth 0. |
| Rendering | Headless Chromium. The raw HTML is an empty shell for every client, crawlers included. The shows come from AniList's API (`graphql.anilist.co`), whose robots.txt allows the requests the page makes. All other hosts (about 30 ad and tracking networks) are blocked with `browser_hosts`. Cards fill in only when scrolled into view, so each page is scrolled to the end first (`browser_scroll`). |
| Terms | AniChart is covered by AniList's terms (anilist.co/terms), which set no rule against crawling. AniList's robots.txt asks that content not be used to train AI (`ai-train=no`); we do not train models on it. |
| Our rate | 1 page every 4 seconds, shared by all workers. One page load counts as one request. |
| Crawl scope | 164 pages, about 15 minutes with rendering. |

Considered and rejected for this role: **AniList** itself. With a plain browser User-Agent its pages are an empty app shell, but it sends fully pre-rendered HTML to any User-Agent that names a contact, as ours must. For a compliant crawler it is therefore not a JavaScript-rendered site.

### C — aniSearch (www.anisearch.com)

| | |
| --- | --- |
| Purpose | A German-run anime database with an English site. |
| robots.txt | For `User-agent: *`: disallows `/r/`, `/rr/`, `/redirect/`, `/usercp/` and one image folder. No crawl delay. Named AI crawlers (CCBot, OAI-SearchBot and others) are blocked entirely; we are not in those groups, which the robots tests confirm. |
| What we crawl | The anime index (`/anime/index/page-N`, 537 pages of about 40 shows) and show pages (`/anime/<id>,<slug>`), never their sub-pages. Its search and letter filters work only in the browser, so the crawl walks the plain alphabetical index. |
| Terms | Its only terms are community rules for members; "bot usage" is banned there in the context of spam and abusive accounts. The FAQ allows copying its descriptions on other sites if aniSearch is credited with a link to the entry. Every document we store keeps its source URL, and the UI and export show it. |
| Our rate | 1 request per second, shared by all workers. |
| Crawl scope | At most 700 pages, about 12 minutes. |

### Rejected candidates (checked the same day)

| Site | Why |
| --- | --- |
| MyAnimeList, Kitsu, LiveChart | Their terms forbid scraping or automated access. |
| AniDB, Anime-Planet | Cloudflare bot challenge: getting past it is not allowed. |
| AniList | Pre-renders for crawlers (above). |
| Football sites (FBref, worldfootball.net, Transfermarkt, FotMob, TheSportsDB and others) | Bot challenges, terms that forbid scraping, or blank renders. |
| Art museums (Art Institute of Chicago, National Gallery of Art, The Met) | Cloudflare challenges or rate-limit blocks on collection pages. |

### Local test site

`testsite` runs inside our Compose network and is ours, so its rate limit is high (100 requests per second) to let the benchmark measure workers rather than politeness. Its own `robots.txt` disallows `/private/`, which shows the robots check working on a live server.
