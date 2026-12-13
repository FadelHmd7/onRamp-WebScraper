// The API client: every request goes through `request`, which adds the token
// and turns errors into ApiError. Types mirror the API's response models
// (see http://localhost:9060/docs).

export type Role = "admin" | "viewer";

export interface Me {
  username: string;
  role: Role;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type UrlStatus = "queued" | "fetched" | "unchanged" | "skipped" | "failed" | "dead";

export interface Crawl {
  id: string;
  site: string;
  mode: "full" | "incremental";
  status: "queued" | "running" | "finished" | "failed";
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  seconds: number | null;
  pages_per_minute: number | null;
  total: number;
  done: number;
  counts: Record<UrlStatus, number>;
  errors: number;
  /** False for a crawl of custom seeds (a demo or re-check); those may overlap. */
  whole_site?: boolean;
}

export interface CrawlUrl {
  url: string;
  status: UrlStatus;
  depth: number;
  attempts: number;
  last_error: string | null;
  updated_at: string;
}

export interface CrawlError {
  url: string;
  status: string;
  attempts: number;
  last_error: string | null;
  updated_at: string;
}

export interface CrawlDetail extends Crawl {
  recent_errors: CrawlError[];
}

export interface Check {
  ok: boolean;
  ms: number;
  error: string | null;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  checks: Record<string, Check>;
  queue: { ready: number; unacked: number; backlog: number; consumers: number } | null;
  workers: {
    active: number;
    busy: number;
    list: { name: string; current_url: string | null; processed: number }[];
  } | null;
  running_crawls: number | null;
}

export interface DeadLetter {
  id: number;
  /** crawl: a URL in a crawl; index: chunking and embedding a document version. */
  kind?: "crawl" | "index";
  /** Empty for an indexing job. */
  crawl_id: string | null;
  version_id?: number | null;
  site: string;
  url: string;
  attempts: number;
  last_error: string;
  last_status: number | null;
  status: DeadLetterStatus;
  failed_at: string;
  retried_at?: string | null;
  /** Its crawl's status; "failed" means the crawl was cancelled. */
  crawl_status?: string;
  /** False when its crawl was cancelled: the job would be dropped unrun. */
  retryable?: boolean;
}

export type DeadLetterStatus = "dead" | "retried" | "resolved";

export interface Site {
  key: string;
  name: string;
  base_url: string;
  role: string;
  fetch_mode: "http" | "browser";
  requests_per_second: number;
  max_pages: number;
  max_depth: number;
  seeds?: string[];
}

export interface SearchHit {
  id: number;
  url: string;
  site: string;
  title: string;
  version: number;
  crawled_at: string;
  rank: number;
  snippet: string; // escaped text with <mark> around matches
}

export interface DocumentSummary {
  id: number;
  url: string;
  site: string;
  title: string;
  status: "active" | "removed";
  version: number;
  content_hash: string;
  crawled_at: string;
  last_seen_at: string;
  removed_at: string | null;
}

export type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; text: string }
  | { type: "list"; ordered: boolean; items: string[] }
  | {
      type: "table";
      caption: string | null;
      header: string[];
      rows: string[][];
      row_headers: boolean;
    }
  | { type: "code"; text: string }
  | { type: "quote"; text: string };

export interface DocumentDetail extends DocumentSummary {
  first_seen_at: string;
  versions: number;
  blocks: Block[];
  fields: Record<string, unknown>;
  links: { url: string; text: string; nofollow: boolean }[];
  raw: string;
  /** The show's cover image on the source site; not versioned. */
  cover_url: string | null;
}

export interface VersionSummary {
  version: number;
  crawled_at: string;
  content_hash: string;
  title: string;
  crawl_id: string | null;
  current: boolean;
}

export interface Version extends VersionSummary {
  blocks: Block[];
  fields: Record<string, unknown>;
}

export interface VersionHistory {
  id: number;
  url: string;
  current_version: number;
  status: "active" | "removed";
  versions: VersionSummary[];
}

export interface FetchSummary {
  id: number;
  crawl_id: string;
  fetched_at: string;
  status_code: number | null;
  outcome: string;
}

export interface RawPage {
  page_id: number;
  url: string;
  site: string;
  status: string;
  fetch: FetchSummary;
  elapsed_ms: number;
  headers: Record<string, string>;
  error: string | null;
  html: string | null;
  history: FetchSummary[];
}

// ---- Phase 2: answers, the knowledge graph, indexing

/** global: GraphRAG over the community reports, for questions about a whole franchise. */
export type AskMode = "rag" | "graph" | "global";

/** An earlier exchange, sent so a follow-up question can be read in context. */
export interface AskTurn {
  question: string;
  answer: string;
}

/** How the backend chose RAG or GraphRAG for a question. */
export interface AskRoute {
  mode: AskMode;
  reason: string;
  /** model: the route model chose; rule: the fallback rule; request: the request named it. */
  by: "model" | "rule" | "request";
  model: string | null;
  /** The question as searched: a follow-up rewritten to stand alone. */
  question?: string;
}

/** One step of an answer, as the worker recorded it. */
export interface AskStep {
  step: string;
  label: string;
  at_ms: number;
  detail: Record<string, unknown>;
}

export interface AskCitation {
  /** The [n] in the answer. */
  number: number;
  chunk_id: number;
  document_id: number;
  url: string;
  title: string;
  site: string;
  heading_path: string[];
  snippet: string;
}

export interface AskSource {
  number: number;
  chunk_id: number;
  document_id: number;
  url: string;
  title: string;
  site: string;
  heading_path: string[];
  text: string;
}

export interface GraphNode {
  id: number;
  type: string;
  name: string;
  key: string;
}

export interface SubgraphEdge {
  id: number;
  type: string;
  source: number;
  target: number;
  /** RELATED_TO kind or WORKED_ON role. */
  qualifier: string;
  depth: number;
}

export interface Subgraph {
  entities: { id: number; type: string; name: string; matched: string }[];
  edge_types: string[];
  roles: string[];
  nodes: GraphNode[];
  edges: SubgraphEdge[];
}

export interface AskAnswer {
  question: string;
  mode: AskMode;
  answer: string;
  refused: boolean;
  refusal_reason: "no_sources" | "not_in_sources" | "uncited" | "too_far" | null;
  citations: AskCitation[];
  sources: AskSource[];
  dropped_citations: number[];
  model: string;
  elapsed_ms: number;
  subgraph?: Subgraph | null;
  route?: AskRoute | null;
  trace?: AskStep[];
}

export interface NodeHit extends GraphNode {
  matched: string;
  degree: number;
}

export interface NeighbourEdge extends SubgraphEdge {
  evidence: number;
  urls: string[];
}

export interface Neighbours {
  node: GraphNode;
  aliases: string[];
  depth: number;
  nodes: GraphNode[];
  edges: NeighbourEdge[];
  truncated: boolean;
}

export interface EdgeEvidence {
  url: string;
  document_id: number;
  title: string;
  site: string;
  version: number;
  source: "selector" | "llm";
  extractor: string;
  field: string | null;
  span: string;
  chunk_id: number | null;
  chunk_text: string | null;
}

export interface EdgeDetail {
  id: number;
  type: string;
  qualifier: string;
  source: GraphNode;
  target: GraphNode;
  evidence: EdgeEvidence[];
}

export interface IndexStats {
  queue: { ready: number; unacked: number; backlog: number; consumers: number } | null;
  current_versions: number;
  chunks: { setting: string; chunks: number; versions: number }[];
  graph: { nodes: number; edges: number; evidence: number; llm_evidence: number; rejected: number };
  models: {
    purpose: string;
    calls: number;
    failed: number;
    tokens_in: number;
    tokens_out: number;
    cost_usd: number;
  }[];
  cost_usd: number;
  calls_today: number;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const BASE = "/api";
const TOKEN_KEY = "onramp.token";

// The token lives in sessionStorage: it survives a reload but not closing the
// tab. Every read and write is guarded, so private browsing still works.
export const tokenStore = {
  get(): string | null {
    try {
      return sessionStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set(token: string | null): void {
    try {
      if (token) sessionStorage.setItem(TOKEN_KEY, token);
      else sessionStorage.removeItem(TOKEN_KEY);
    } catch {
      // storage unavailable: the session lasts until reload
    }
  },
};

let onUnauthorized: () => void = () => {};

/** Called when the API answers 401 to a logged-in request (expired or revoked token). */
export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

async function detail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "detail" in body) {
      const value = (body as { detail: unknown }).detail;
      return typeof value === "string" ? value : JSON.stringify(value);
    }
  } catch {
    // not JSON
  }
  return `${response.status} ${response.statusText}`;
}

type Query = Record<string, string | number | string[] | undefined | null>;

export async function request<T>(
  path: string,
  options: {
    method?: string;
    query?: Query;
    body?: unknown;
    form?: URLSearchParams;
    /** Error statuses whose body is still the answer (503 from /health). */
    accept?: number[];
  } = {},
): Promise<T> {
  const url = new URL(BASE + path, window.location.origin);
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (Array.isArray(value)) {
      for (const item of value) url.searchParams.append(key, item);
    } else if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (options.form) {
    body = options.form;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  const response = await fetch(url, { method: options.method ?? "GET", headers, body });
  if (response.status === 401 && token) onUnauthorized();
  if (!response.ok && !options.accept?.includes(response.status)) {
    throw new ApiError(response.status, await detail(response));
  }
  return (await response.json()) as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<{ access_token: string; role: Role }>("/auth/token", {
      method: "POST",
      form: new URLSearchParams({ username, password }),
    }),
  me: () => request<Me>("/auth/me"),
  // 503 means "degraded": the body still says what is down.
  health: () => request<Health>("/health", { accept: [503] }),
  sites: () => request<Site[]>("/sites"),
  crawls: (query: Query = {}) => request<Page<Crawl>>("/crawls", { query }),
  crawl: (id: string) => request<CrawlDetail>(`/crawls/${id}`),
  crawlUrls: (id: string, status: UrlStatus[], limit: number) =>
    request<Page<CrawlUrl>>(`/crawls/${id}/urls`, { query: { status, limit } }),
  startCrawl: (body: { site: string; mode: "full" | "incremental" }) =>
    request<Crawl>("/crawls", { method: "POST", body }),
  deadLetters: (query: Query = {}) => request<Page<DeadLetter>>("/dlq", { query }),
  retryDeadLetter: (id: number) => request<DeadLetter>(`/dlq/${id}/retry`, { method: "POST" }),
  search: (query: Query) => request<Page<SearchHit> & { query: string }>("/search", { query }),
  documents: (query: Query = {}) => request<Page<DocumentSummary>>("/documents", { query }),
  document: (id: number) => request<DocumentDetail>(`/documents/${id}`),
  versions: (id: number) => request<VersionHistory>(`/documents/${id}/versions`),
  raw: (pageId: number) => request<RawPage>(`/pages/${pageId}/raw`),
  version: (id: number, version: number) =>
    request<Version>(`/documents/${id}/versions/${version}`),
  ask: (body: {
    question: string;
    mode?: AskMode | "auto";
    site?: string;
    progress_id?: string;
    top_k?: number;
    depth?: number;
    history?: AskTurn[];
  }) => request<AskAnswer>("/ask", { method: "POST", body }),
  askProgress: (progressId: string) =>
    request<{ progress_id: string; steps: AskStep[] }>(`/ask/progress/${progressId}`),
  graphNodes: (q: string, limit = 12) =>
    request<{ query: string; items: NodeHit[] }>("/graph/nodes", { query: { q, limit } }),
  neighbours: (id: number, depth: number, limit = 150) =>
    request<Neighbours>(`/graph/nodes/${id}/neighbors`, { query: { depth, limit } }),
  edge: (id: number) => request<EdgeDetail>(`/graph/edges/${id}`),
  indexStats: () => request<IndexStats>("/stats/index"),
};
