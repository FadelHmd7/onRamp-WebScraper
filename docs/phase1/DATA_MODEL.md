# Data model

PostgreSQL 16, created by Alembic migrations that the `migrate` service runs on every `docker compose up`. This is report section 4.

```mermaid
erDiagram
    sites ||--o{ crawls : "crawled by"
    sites ||--o{ pages : has
    crawls ||--o{ crawl_urls : "tracks each URL"
    crawls ||--o{ fetches : "fetched in"
    pages ||--o{ fetches : "raw HTML per crawl"
    pages ||--o{ document_versions : "versions"
    fetches ||--o| document_versions : "cleaned into"
    document_versions ||--o{ links : contains
    crawls ||--o{ dead_letters : "failed in"
    users ||--o{ crawls : starts

    sites {
        text key PK "ann, anichart, anisearch, ..."
        text name
        text base_url
    }
    crawls {
        uuid id PK
        text site_key FK
        text mode "full | incremental"
        text status "queued | running | finished | failed"
        int created_by FK
        jsonb seeds "custom seeds, NULL for the configured ones"
        int max_depth "lower than the site's, or NULL"
        timestamptz created_at
        timestamptz started_at
        timestamptz finished_at
    }
    crawl_urls {
        uuid crawl_id PK
        text url PK
        int depth
        text status "queued | fetched | unchanged | skipped | failed | dead"
        int attempts
        text last_error
        timestamptz updated_at
    }
    pages {
        bigint id PK
        text site_key FK
        text url UK
        text status "active | removed"
        int current_version
        char content_hash "of the current version"
        text etag
        text last_modified
        text cover_url "not versioned"
        timestamptz first_seen_at
        timestamptz last_seen_at
        timestamptz removed_at
    }
    fetches {
        bigint id PK
        uuid crawl_id FK
        bigint page_id FK
        timestamptz fetched_at
        int status_code
        text outcome
        text html "raw, as fetched"
        jsonb headers
        int elapsed_ms
        text error
    }
    document_versions {
        bigint id PK
        bigint page_id FK
        int version
        char content_hash
        text title
        jsonb blocks "headings, paragraphs, lists, tables"
        jsonb fields "site-specific: price, authors, ..."
        text text_content "plain text of the blocks"
        tsvector search "generated, GIN index"
        uuid crawl_id FK
        bigint fetch_id FK
        timestamptz crawled_at
    }
    links {
        bigint version_id PK
        int position PK
        text target_url
        text text
        bool nofollow
        bool followable
    }
    dead_letters {
        bigint id PK
        uuid crawl_id FK
        text url
        int depth
        int attempts
        text last_error
        int last_status
        text status "dead | retried | resolved"
        timestamptz failed_at
        timestamptz retried_at
    }
    users {
        int id PK
        text username UK
        text password_hash "Argon2"
        text role "admin | viewer"
    }
```

## Tables

| Table | One row is | Unique key (what makes a repeated job harmless) |
| --- | --- | --- |
| `sites` | A configured site, synced from `config/sites.yaml` | `key` |
| `crawls` | One crawl run of one site, full or incremental | `id` |
| `crawl_urls` | One URL's state inside one crawl | `(crawl_id, url)` |
| `pages` | A URL we have ever stored | `url` |
| `fetches` | The raw result of fetching a page in a crawl: HTML, status code, time | `(crawl_id, page_id)` |
| `document_versions` | One cleaned, validated version of a page | `(page_id, version)` |
| `links` | One link on one version: source, target URL, link text | `(version_id, position)` |
| `dead_letters` | A URL that failed N times in a crawl | `(crawl_id, url)` |
| `users` | A login with role `admin` or `viewer` | `username` |

## Why it looks like this

**Progress is counted, not incremented.** `GET /crawls/{id}` reports progress as `SELECT status, count(*) FROM crawl_urls WHERE crawl_id = … GROUP BY status`. A counter column would count a page twice if its job ran twice (jobs may run more than once). One row per URL, written with an upsert, cannot.

**Every write has a natural key.** Workers write with `INSERT … ON CONFLICT`, so running a job a second time finds the rows already there and changes nothing (task D7).

**Versioning.** A fetched page is cleaned and hashed. If the hash equals `pages.content_hash` (the current version), nothing new is stored: the crawl records `unchanged`. Otherwise a new `document_versions` row gets `version = current_version + 1`, and `pages` points at it. Old versions are never changed or deleted. The hash is deliberately *not* unique per page: content can go A → B → A, and that third state is a real new version.

**Conditional requests first.** `pages.etag` and `pages.last_modified` come from the last successful fetch. An incremental crawl sends them back; a `304 Not Modified` means `unchanged` without downloading or hashing anything (the local test site). Sites without these headers fall back to the content hash: none of the three anime sites sends them on its pages.

**Removed pages stay.** A page that answers 404 or 410, or that a finished full crawl did not reach, gets `status = removed` and `removed_at`. Its versions remain readable, and it becomes `active` again if it reappears. "Did not reach" is only trusted when the crawl started from the site's configured seeds (`crawls.seeds` is NULL; a demo crawl of chosen URLs records them there) and did not run out of page budget. A page that was reached but failed (a 503, the dead-letter queue) stays active: it may only be down for a while.

**Cover images are page metadata.** `pages.cover_url` is the show's cover on the site (ANN's picture box, aniSearch's `og:image`), taken from the latest fetch like the ETag. It is not part of the hashed content, so a new or moved cover never makes a new version. Pages stored before it existed are filled from their saved HTML by `python -m onramp_scraper.storage.covers`.

**Links belong to a version.** A page's links change with its content. The links of the current version are "what this page links to now"; Phase 2 can follow `links.target_url` to `pages.url` to walk the graph. `links.followable` is false for a link outside the site's `follow` selectors (for example an aniSearch show's recommendations): stored, but not crawled. Re-processing saved HTML (`python -m onramp_scraper.storage.reprocess`) reapplies the same rule, so a 304 and a re-process follow exactly what the crawl followed.

**Search.** `document_versions.search` is a generated column: `setweight(to_tsvector('english', title), 'A') || setweight(to_tsvector('english', text_content), 'B')`, with a GIN index. PostgreSQL keeps it in sync automatically, and `ts_headline` builds highlighted snippets from `text_content`. This is a real inverted index, not `LIKE '%term%'`.

**Phase 2: chunks.** `chunks` holds the retrievable pieces of each document version: one row per `(version_id, setting, position)`, where `setting` names the chunking setting, so a version can be chunked two ways for the comparison. Each row copies its source (page, version number, site, URL, heading path) so a search result cites without a join, and carries its embedding (`vector(384)`, HNSW index, cosine) and a generated `tsvector` (GIN index) for hybrid search. Deleting a version deletes its chunks. `embedding_cache` keeps every vector computed, keyed on `(model, content_hash)`, so a text seen before is never embedded again. Needs the pgvector extension (image `pgvector/pgvector:0.8.7-pg16`; migration 0008 creates it).

**Raw HTML size.** About 1,000 pages of 20–200 KB each. PostgreSQL compresses large text values (TOAST) automatically, so no separate file store is needed.
