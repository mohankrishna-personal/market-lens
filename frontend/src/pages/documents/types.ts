/** Payloads of the document library, full-text search and AI assistant routes (backend/marketlens/api/routes_docs.py). */

export interface DocItem {
  id: string;
  filename: string | null;
  bytes: number;
  isin: string | null;
  doc_type: string;
  doc_type_label: string;
  period_end: string | null;
  period_type: string | null;
  period_label: string | null;
  title: string | null;
  display_title: string;
  pages: number;
  text_pages: number;
  chars: number;
  status: "ready" | "no_text" | "error" | string;
  searchable: boolean;
  note: string | null;
  filed_by: "auto" | "user" | string;
  filing_evidence: Record<string, string>;
  source: string | null;
  source_url: string | null;
  published_at: string | null;
  added_at: string;
  company: string | null;
  symbol: string | null;
  summaries: number;
  already?: boolean;
}

export interface DocListing {
  documents: DocItem[];
  companies: { isin: string; name: string | null; symbol: string | null; documents: number }[];
  totals: { documents: number; pages: number; bytes: number; not_searchable: number };
  types: { key: string; label: string }[];
  search_engine: { kind: string; label: string };
}

export interface SearchHit {
  chunk_id: string;
  doc_id: string;
  page: number;
  score: number;
  snippet: string;
  highlights: [number, number][];
  speaker: string | null;
  role: string | null;
  title: string | null;
  doc_type: string;
  doc_type_label: string;
  period_label: string | null;
  isin: string | null;
  company: string | null;
  symbol: string | null;
  text: string;
  display_title: string;
}

export interface SearchResult {
  query: string;
  hits: SearchHit[];
  total: number;
  engine: { kind: string; label: string };
  terms: string[];
  phrases?: string[];
}

export interface DocPage {
  document: DocItem;
  page: number;
  pages: number;
  text: string;
  passages: { chunk_id: string; seq: number; text: string; speaker: string | null; role: string | null }[];
}

export interface ExchangeDoc {
  key: string;
  kind: string;
  label: string;
  published_at: string | null;
  url: string;
  detail: string;
  doc_id: string | null;
  source: string;
  period_end?: string | null;
}

export interface CompanyDocuments {
  library: DocItem[];
  exchange: {
    isin: string;
    company: string | null;
    symbol: string | null;
    items: ExchangeDoc[];
    annual_reports: ExchangeDoc[];
    annual_note: string | null;
    announcements_to: string | null;
    note: string | null;
  };
}

export interface FetchResult {
  added: { key: string; doc_id: string; title: string | null; pages: number | null; status: string; note: string | null; already: boolean }[];
  skipped: { key: string; reason: string; doc_id?: string }[];
  errors: { key: string; reason: string }[];
  note: string | null;
}

// ---------------------------------------------------------------------------- concall summary

export interface QuotedItem {
  page: number;
  quote: string;
}
export interface MetricItem extends QuotedItem {
  metric: string;
  value: string;
  period: string;
}
export interface GuidanceItem extends QuotedItem {
  topic: string;
  statement: string;
  actual_keys?: string[];
}
export interface TextItem extends QuotedItem {
  text: string;
}

export interface ConcallSummary {
  metrics: MetricItem[];
  guidance: GuidanceItem[];
  highlights: TextItem[];
  risks: TextItem[];
  dropped: { kind: string; reason: string; text: string }[];
  dropped_count: number;
  /** Page ranges whose part the model's reply could not be read for (cut short): summarise again to retry. */
  unread_pages?: string[];
  parts: number;
  pages: number;
  seconds: number;
  checks: string;
  created_at: string;
  engine: { name: string; model: string };
}

export interface ToneResult {
  scope: string;
  score: number | null;
  positive: number;
  negative: number;
  uncertain: number;
  words: number;
  negated_positive: number;
  uncertain_per_100: number | null;
  top_positive: [string, number][];
  top_negative: [string, number][];
  reason: string | null;
  label: string;
  formula_id: string;
  method: string;
  analysts?: { score: number | null; positive: number; negative: number; words: number };
}

export interface ReportedTable {
  columns: { label: string; period: string; period_end: string }[];
  rows: { key: string; label: string; unit: string; values: (number | null)[]; yoy_pct: number | null }[];
  basis: string;
  unit: string;
  source: string;
  status: string;
  filed_at: string | null;
  link: { path: string; tab: string };
}

export interface ConcallView {
  document: DocItem;
  summary: ConcallSummary | null;
  tone: ToneResult | null;
  reported: ReportedTable | null;
  previous_guidance: { available: boolean; period: string; doc_id: string | null; reason?: string; items?: GuidanceItem[] } | null;
  can_summarise: boolean;
  why_not?: string;
  job: AiJob<ConcallView> | null;
}

// ---------------------------------------------------------------------------- the assistant

export interface AiStatus {
  engine: string;
  location: string;
  state: "ready" | "not_installed" | "not_running" | "no_model" | string;
  ready: boolean;
  message: string;
  installed: boolean;
  running: boolean;
  version: string | null;
  model: string;
  models: string[];
  suggested: { name: string; size_gb: number; note: string }[];
  started_by_app: boolean;
  install_command: string;
  pull: { model: string; status: string; completed: number; total: number; error: string | null; done: boolean } | null;
  cloud: { available: boolean; note: string };
}

export interface AiJob<R = AnswerResult> {
  id: string;
  kind: string;
  status: "running" | "done" | "error" | "unavailable";
  progress: string;
  partial: Partial<R> | null;
  result: R | null;
  error: string | null;
  seconds: number | null;
  doc_id: string | null;
  isin: string | null;
  elapsed: number;
}

export interface Source {
  id: string;
  kind: "data" | "document";
  label: string;
  text: string;
  doc_id: string | null;
  page: number | null;
  isin: string | null;
  link: { path: string; tab?: string } | null;
  snippet: string | null;
  highlights: [number, number][] | null;
}

export interface Statement {
  text: string;
  sources: string[];
  kind: "fact" | "interpretation";
  status: "ok" | "weak";
  reason: string | null;
  added_sources: string[];
  section?: "strength" | "weakness" | "opportunity" | "threat";
}

export interface ScreenTranslation {
  ok: boolean;
  request?: string;
  query?: string;
  explanation?: string;
  assumptions?: string[];
  not_possible?: string[];
  fields_used?: string[];
  attempts?: number;
  engine?: { name: string; model: string; seconds?: number } | null;
  note?: string;
  error?: string;
  last_error?: { message: string; suggestions?: string[] } | null;
}

export interface AnswerResult {
  kind: "answer" | "swot" | "screen" | "error";
  question: string;
  disclaimer: string;
  intent?: string;
  isin?: string | null;
  doc_id?: string | null;
  companies?: { isin: string; symbol: string; name: string; matched: string }[];
  sources?: Source[];
  statements?: Statement[];
  unsourced?: Statement[];
  withheld?: { reason: string | null; missing: string[] }[];
  not_found?: string[];
  notes?: string[];
  engine?: { name: string; model: string; seconds?: number; location?: string } | null;
  screen?: ScreenTranslation;
  draft_note?: string;
  error?: string;
}

export interface HistoryRow {
  id: number;
  created_at: string;
  kind: string;
  question: string;
  isin: string | null;
}

// ---------------------------------------------------------------------------- concall guidance, quarter by quarter

export type GuidanceChange = "raised" | "lowered" | "maintained" | "later" | "earlier";

export interface GuidanceStatement {
  measure: string;
  about: string;
  value: string;                   // as management said it; empty when no figure or date was given
  period_said: string;
  period: string | null;           // the fiscal period read from it, e.g. FY27-FY28
  page: number;
  speaker: string | null;
  sentence: string;                // word for word from the transcript
  after: string;                   // the sentence that followed it
  not_committed: boolean;
  also: number[];                  // other pages of the same call where the same figure was given
}

export interface GuidanceCell {
  items: GuidanceStatement[];
  change: GuidanceChange | null;   // null with a reason in `why` when the two calls cannot be compared
  why: string | null;
  against: string | null;
  said: { sentence: string; page: number; speaker: string | null } | null;   // management saying so, when the figures cannot be compared
  from?: string | null;
  to?: string | null;
}

export interface GuidanceRow {
  measure: string;
  label: string;
  about: string;
  comparable: boolean;             // false for a plant the passage does not name
  cells: GuidanceCell[];
}

export interface GuidanceColumn {
  period: string;
  period_end: string;
  doc_id: string;
  published_at: string | null;
  readable: boolean;
  read: boolean;
  considered: number | null;
  found: number | null;
  dropped: number | null;
  unread: number | null;
  model: string | null;
}

export interface GuidanceTable {
  isin: string;
  symbol: string | null;
  company: string;
  columns: GuidanceColumn[];
  rows: GuidanceRow[];
  pending: number;
  note: string;
  notes?: string[];
  job?: AiJob<GuidanceTable> | null;
}

// ---------------------------------------------------------------------------- concall guidance, many companies

export type GridRow = "sales" | "margin" | "profit";
export type GridChange = "raised" | "lowered" | "maintained" | "new";

export interface GridStatement {
  text: string;                    // the figure, short; empty when management gave only words
  suffix: string;                  // EBITDA, gross, PAT
  measure: string;
  label: string;
  horizon: "near" | "next" | "long" | "quarter";    // this year (or no year named), the year after, several years, one quarter
  year: string | null;
  approx: boolean;                 // growth given in words, so the span is the usual reading
  figure: { low: number; high: number; unit: string; bound: string | null } | null;
  said_as: string;
  basis: "S" | "C" | null;         // when management said stand-alone or consolidated
  period_said: string;
  sentence: string;
  after: string;
  page: number;
  speaker: string | null;
  not_committed: boolean;
}

export interface GridCell extends GridStatement {
  change: GridChange | null;       // null: the first call read, or words only
  against: string | null;
  earlier: string | null;
  why: string | null;
  rolled: boolean;                 // compared across two financial years
  said: { sentence: string; page: number; speaker: string | null } | null;
  others: GridStatement[];
  statements: GridStatement[];
}

export interface GridCompany {
  isin: string;
  symbol: string | null;
  name: string;
  sector: string | null;
  starred: boolean;
  calls: ({ doc_id: string; published_at: string | null; read: boolean } | null)[];
  none_on: string | null;          // the day NSE was checked and had no transcript of any call
  read: number;
  unread: number;
  rows: Record<GridRow, (GridCell | null)[]>;
}

export interface QueueResult {
  done: { isin: string; symbol: string; calls: number; notes: string[] }[];
  failed: { isin: string; symbol: string; reason: string }[];
  stopped: boolean;
  asked: number;
}

export interface GuidanceGridData {
  list: string;
  lists: { key: string; label: string; kind: string }[];
  shortlist: string[];
  quarters: { period: string; period_end: string }[];
  companies: GridCompany[];
  queue: AiJob<QueueResult> | null;
}
