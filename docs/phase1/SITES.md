# Theme and sites

**Theme: anime.** All three sites describe anime series, movies and specials (title, studio, season, episodes, genres, ratings). Every crawl starts from the same four franchises: **Dragon Ball, One Piece, Naruto and Detective Conan**. Phase 2 can then answer questions that combine sites, for example: "Which of these franchises' TV series aired in Fall 1999, which studio made it, and how do ANN's and aniSearch's ratings compare?"

Checked on 2026-11-29 with our own User-Agent. The `robots.txt` rules, terms and rate limits are in [COMPLIANCE.md](COMPLIANCE.md).

## Chosen sites

| Site | Role | Why it fits | Key evidence |
| --- | --- | --- | --- |
| **A** [Anime News Network encyclopedia](https://www.animenewsnetwork.com/encyclopedia/) | Mostly static HTML | Server-rendered entries with genres, themes, plot, episodes, air dates, ratings, staff, and a releases table (our extra content type). Each series links to its movies and specials. | `robots.txt` allows `anime.php?id=N`, with `Crawl-delay: 2`. No rule against crawling in its policies. |
| **B** [AniChart](https://anichart.net) | Rendered by JavaScript | One page per season; each show is a card with studio, air date, source, score, genres and description. | The raw HTML is an empty app shell, even for crawlers; only a browser sees the shows. Cards appear as they scroll into view. |
| **C** [aniSearch](https://www.anisearch.com) | Pagination, 500+ pages | An anime index of **537 pages** of about 40 shows each, linked by `rel="next"`, plus a page per show with type, episodes, studio, season, genres and rating. | `robots.txt` disallows only redirect and account paths for us. Its FAQ allows reuse of descriptions with credit and a link. |

None of the three is a scraping sandbox.

## The four franchises on each site

| | ANN | AniChart | aniSearch |
| --- | --- | --- | --- |
| Dragon Ball | `anime.php?id=243` | Winter 1986 | `anime/468,dragon-ball` |
| One Piece | `anime.php?id=836` | Fall 1999 | `anime/2227,one-piece` |
| Naruto | `anime.php?id=1825` | Fall 2002 | `anime/2788,naruto` |
| Detective Conan | `anime.php?id=454` | Winter 1996 | `anime/1721,meitantei-conan` ("Case Closed") |

Overlap for Phase 2: the same shows appear on all three sites with matching facts. One Piece, for example, is 1999, Toei Animation and Fall 1999 on both AniChart and aniSearch. Matching needs care:

- **Many entries per franchise:** one franchise has many entries (seasons, movies, OVAs).
- **Different titles:** they differ between sites, e.g. "Detective Conan", "Case Closed" and "Meitantei Conan".
- **Season labels:** aniSearch labels a season that spans the new year as "Winter 1985/86".

## Rejected candidates

See [COMPLIANCE.md](COMPLIANCE.md#rejected-candidates-checked-the-same-day):

- **Terms forbid scraping:** MyAnimeList, Kitsu, LiveChart.
- **Behind bot challenges:** AniDB, Anime-Planet.
- **Pre-renders for crawlers:** AniList.

The football and museum themes were checked too and had no compliant set of three.

The first version of the project crawled books (books.toscrape.com, Inventaire and Standard Ebooks). It was a starting point and has been replaced by this theme.

## Rate limits we apply

| Site | Limit | Reason |
| --- | --- | --- |
| Anime News Network | 1 request every 2 seconds | Its `Crawl-delay: 2`. |
| AniChart | 1 page every 4 seconds | Each page load is a full app render with API calls. |
| aniSearch | 1 request per second | No stated limit; a conservative rate. |

All three are enforced by the shared per-domain rate limiter, so adding workers never raises the request rate to a site.
