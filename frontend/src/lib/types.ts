/** Shapes of the local API payloads. The single place the UI learns what the backend sends. */

export type Status = "reported" | "adjusted" | "estimated" | "imported" | "demo";
export type Basis = "C" | "S";

/** Any displayed number: null (never 0/NaN) when unavailable, with the reason. */
export interface Metric {
  v: number | null;
  unit: string;
  id?: string;
  name?: string;
  meaning?: string;
  formula?: string;
  notes?: string;
  formula_id?: string;
  inputs?: Record<string, number | null>;
  period?: string | null;
  basis?: Basis | null;
  source?: string | null;
  status?: Status;
  reason?: string | null;
  calculated_on?: string;
  higher_is_better?: boolean | null;
}

export interface Formula {
  id: string;
  name: string;
  meaning: string;
  formula: string;
  unit: string;
  category: string;
  higher_is_better: boolean | null;
  notes: string;
}

export interface MetaStatus {
  app: string;
  version: string;
  as_of: string | null;
  as_of_label: string;
  freshness: string;
  freshness_note: string;
  first_bar: string | null;
  expected_latest: string;
  behind_days: number;
  securities: number;
  active_securities: number;
  bars: number;
  trading_days: number;
  companies_with_fundamentals: number;
  snapshot: { as_of: string; built_at: string; rows: number } | null;
  jobs: JobState | null;
  estimates_provider: string | null;
  estimates_note: string;
  disclaimer: string;
}

export interface SecurityHit {
  isin: string;
  symbol: string;
  name: string;
  exchange: string;
  bse_code: string | null;
  industry: string | null;
  market_cap: number | null;
  price: number | null;
  status: string;
  instrument: string;
  brand: string | null;
}
export interface SearchResult {
  securities: SecurityHit[];
  pages: { title: string; path: string }[];
  screens: { id: number | string; name: string; kind: "saved" | "preset"; category?: string }[];
}

export interface CompanyHeader {
  isin: string;
  name: string;
  nse_symbol: string | null;
  bse_code: string | null;
  bse_symbol: string | null;
  series: string | null;
  instrument: string;
  status: string;
  sector: string | null;
  industry: string | null;
  nse_industry: string | null;
  classification_source: string | null;
  is_financial: boolean;
  financial_kind: string | null;
  listing_date: string | null;
  face_value: number | null;
  summary: string | null;
  summary_source: string | null;
  website: string | null;
  exchange: string | null;
  freshness: string;
  as_of?: string;
  as_of_label?: string;
  retrieved_at?: string | null;
  price: Metric;
  prev_close?: Metric;
  change?: Metric;
  change_pct?: Metric;
  volume?: Metric;
  delivery_pct?: Metric;
  high_52w?: Metric;
  low_52w?: Metric;
  market_cap?: Metric;
  shares?: Metric;
  enterprise_value?: Metric;
  basis?: Basis | null;
  bases_available?: Basis[];
  fundamentals_source?: string | null;
  fundamentals_status?: Status | null;
  fundamentals_retrieved_at?: string | null;
  refreshable?: boolean;
  refresh_source?: string;
  key_ratios?: Record<string, Metric>;
  red_flags: HeaderFlag[] | null;
  scorecard: HeaderScorecard | null;
  red_flags_note: string | null;
  business_from_filings?: { text: string; period: string | null; source: string; status: Status } | null;
}

export type Light = "green" | "amber" | "red" | null;
export interface HeaderFlag {
  id: string;
  title: string;
  severity: "high" | "medium" | "low";
  why: string;
  period: string | null;
}
export interface HeaderScorecard {
  composite: number | null;
  pillars: { key: string; title: string; score: number | null; light: Light }[];
  forensics: number | null;
  piotroski: number | null;
}

export interface PriceMarker {
  date: string;
  type: string;
  label: string;
  factor: number | null;
  dividend: number | null;
  adjusts_price: boolean;
  note: string | null;
}
export interface PriceSeries {
  t: string[];
  o: (number | null)[];
  h: (number | null)[];
  l: (number | null)[];
  c: (number | null)[];
  v: (number | null)[];
  dp: (number | null)[];
  ind: Record<string, (number | null)[]>;
  markers: PriceMarker[];
  benchmark?: { name: string; c: (number | null)[] };
  meta: {
    isin?: string; exchange?: string; tf?: string; adjusted?: boolean; bars?: number; first?: string; last?: string;
    freshness?: string; source?: string; note?: string; delivery_note?: string; reason?: string;
  };
}

export interface Period {
  period_end: string | null;
  label: string;
  fiscal: string | null;
  type: "A" | "Q" | "TTM";
  sources: string[];
  filed_at?: string | null;
  filed_at_basis?: string | null;
  note?: string;
}
export interface StatementRow {
  key: string;
  label: string;
  indent: number;
  kind: "line" | "total" | "derived" | "pct";
  unit: string;
  values: (number | null)[];
  yoy?: (number | null)[];
  qoq?: (number | null)[];
  cagr?: Record<string, number | null>;
  common?: (number | null)[];
}
export interface Statement {
  key: "pl" | "bs" | "cf";
  title: string;
  rows: StatementRow[];
  common_base: string;
}
export interface Financials {
  available: boolean;
  reason?: string;
  isin?: string;
  basis?: Basis;
  bases_available?: Basis[];
  view?: string;
  layout?: "bank" | "general";
  periods?: Period[];
  statements?: Statement[];
  unit?: string;
  source?: string | null;
  status?: Status;
  ttm_label?: string | null;
  notes?: string[];
}

export interface RatioHistoryRow {
  id: string;
  name: string;
  meaning: string;
  formula: string;
  unit: string;
  higher_is_better?: boolean | null;
  values: (number | null)[];
}
export interface RatiosView {
  available: boolean;
  reason?: string;
  basis?: Basis;
  bases_available?: Basis[];
  layout?: "bank" | "general";
  groups?: { title: string; metrics: Metric[] }[];
  history?: { periods: { period_end: string; label: string }[]; rows: RatioHistoryRow[] };
  dupont?: { periods: { period_end: string; label: string }[]; rows: RatioHistoryRow[]; note: string };
  growth?: { label: string; cells: Record<string, Metric> }[];
  consistency?: { years: number; profit_up_years: number; loss_years: number; text: string } | null;
  source?: string | null;
  status?: Status;
  pl_period?: string | null;
  bs_period?: string | null;
  cf_period?: string | null;
  years_available?: number;
  retrieved_at?: string | null;
}

export interface RefreshResult {
  status: "ok" | "no_data" | "rejected";
  source: string;
  fetched: boolean;
  company?: string;
  new?: number;
  changed?: number;
  unchanged?: number;
  latest_annual?: string | null;
  latest_quarter?: string | null;
  previous_latest_quarter?: string | null;
  retrieved_at?: string | null;
  prices_as_of?: string | null;
  prices_updating?: boolean;
  higher_priority_sources?: string[];
  message?: string | null;
  /** What the exchange refresh did (NSE results XBRL, shareholding, pledge, announcements). */
  exchange?: {
    status: "ok" | "empty" | "blocked" | "unreachable" | "error" | "not_listed";
    message?: string | null;
    files?: number;
    files_loaded?: number;
    files_rejected?: number;
    earlier_years?: number;
    new?: number;
    changed?: number;
    quarantined?: number;
    shareholding_quarters?: number;
    shareholding_detailed?: number;
    announcements_new?: number | null;
    pledge_rows?: number | null;
  };
  yahoo_error?: string | null;
}

export interface PeerColumn {
  key: string;
  name: string;
  unit: string;
  description: string;
  formula_id: string | null;
  higher_is_better: boolean | null;
}
export interface Peers {
  available: boolean;
  reason?: string;
  industry?: string;
  sector?: string | null;
  industry_count?: number;
  columns?: PeerColumn[];
  rows?: (Record<string, number | string | boolean | null> & { isin: string; symbol: string; name: string; is_self: boolean })[];
  median?: Record<string, number | null>;
  note?: string;
}

export interface CompanyEvents {
  actions: {
    ex_date: string; record_date: string | null; action_type: string; purpose_raw: string; factor: number | null;
    dividend_amount: number | null; source: string; status: string | null;
    /** session from which earlier prices are adjusted; null = does not adjust prices */
    adj_ex_date: string | null;
    /** why it does or does not adjust prices (dates checked against the exchange's closes) */
    adj_note: string | null;
  }[];
  board_meetings: { meeting_date: string; purpose: string; source: string }[];
  note: string;
}

export interface IndexCard {
  name: string;
  date: string;
  close: number;
  change_pct: number | null;
  ret_1w: number | null;
  ret_1m: number | null;
  ret_3m: number | null;
  pe: number | null;
  pb: number | null;
  div_yield: number | null;
  source: string;
  freshness: string;
  spark: number[];
  spark_from: string;
}

export interface ScreenerField {
  key: string;
  name: string;
  category: string;
  unit: string;
  description: string;
  formula_id: string | null;
  aliases: string[];
  kind: "number" | "text";
  available: boolean;
  note: string;
  default_column: boolean;
}
export interface CustomRatio {
  id: number;
  name: string;
  expression: string;
  description: string | null;
}
export interface FieldCatalogue {
  fields: ScreenerField[];
  default_columns: string[];
  custom_ratios: CustomRatio[];
  operators: string[];
  units_note: string;
}
export type ScreenRow = Record<string, number | string | null> & { isin: string; symbol: string; name: string };
export interface ScreenResult {
  rows: ScreenRow[];
  total: number;
  columns: string[];
  custom_columns: string[];
  fields_used: string[];
  sort: string;
  descending: boolean;
  elapsed_ms: number;
  compiled_where: string;
  param_count: number;
  as_of: string | null;
  universe: number;
}
export interface QueryErrorDetail {
  message: string;
  position: number | null;
  suggestions: string[];
}
export interface Preset {
  id: string;
  category: string;
  name: string;
  description: string;
  query: string;
}
export interface SavedScreen {
  id: number;
  name: string;
  query: string;
  columns: string[] | null;
  sort_key: string | null;
  sort_desc: boolean;
  description: string | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface Watchlist {
  id: number;
  name: string;
  color: string | null;
  position: number;
  columns: string[] | null;
  items: number;
}
export interface WatchlistTable {
  watchlist: Watchlist;
  columns: string[];
  rows: (ScreenRow & { tag_color: string | null; note: string | null; added_at: string; not_in_snapshot?: boolean })[];
  as_of: string | null;
}

export interface JobState {
  name: string;
  label: string;
  status: "queued" | "running" | "ok" | "partial" | "error" | "cancelled";
  progress: string;
  done: number;
  total: number;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
  stats: Record<string, unknown>;
}
export interface JobsStatus {
  current: JobState | null;
  queued: JobState[];
  recent: JobState[];
  available: { name: string; label: string }[];
}
export interface DataSource {
  key: string;
  name: string;
  label: string;
  licence: string;
  rows: number;
  coverage: string;
  first: string | null;
  last: string | null;
  retrieved_at: string | null;
  note: string;
  status: "ok" | "empty" | "planned" | "off";
}
export interface DataOverview {
  sources: DataSource[];
  providers: { capability: string; key: string | null; name: string; licence: string; freshness: string }[];
  last_runs: Record<string, string>;
  labels: Record<string, string>;
  data_dir: string;
  schedule: string;
}
export interface QualityCheck {
  key: string;
  title: string;
  severity: "ok" | "warn" | "issue";
  count: number;
  detail: string;
  sample: Record<string, string | number | null>[];
}

export interface ImportPreview {
  token: string;
  filename: string;
  kind: "screener_export" | "table";
  company_name: string | null;
  matches: { isin: string; symbol: string; name: string; score: number; financial_kind: string | null }[];
  basis_default: Basis;
  unit_default: string;
  units: string[];
  sections: {
    index: number; title: string; statement: string; period_type: "A" | "Q"; periods: string[];
    rows: { label: string; item: string | null; confidence: number; sample: (number | null)[]; non_numeric: number; filled: number }[];
  }[];
  warnings: string[];
  line_items: { key: string; label: string; statement: string }[];
}
export interface ImportResult {
  company: string;
  isin: string;
  basis: Basis;
  facts: number;
  new: number;
  changed: number;
  unchanged: number;
  quarantined: number;
  periods: number;
  first_period: string | null;
  last_period: string | null;
  unmapped: string[];
}

export interface Settings {
  theme: "light" | "dark" | "system";
  accent: "indigo" | "teal" | "blue" | "violet" | "amber";
  number_format: "indian" | "international";
  colorblind: boolean;
  density: "compact" | "comfortable";
  default_basis: Basis;
  menubar_watchlist: number | null;
}

export interface Movers {
  as_of: string | null;
  universe: string;
  breadth: { advances: number; declines: number; unchanged: number; above_50dma_pct: number | null; above_200dma_pct: number | null; highs_52w: number | null; lows_52w: number | null };
  gainers: ScreenRow[];
  losers: ScreenRow[];
  volume_shockers: ScreenRow[];
  delivery_shockers: ScreenRow[];
  near_highs: ScreenRow[];
  notes: string[];
}

// ----------------------------------------------------------------------------- Phase 2: fundamentals depth

export interface SegmentPeriod {
  period_end: string;
  label: string;
  fiscal: string;
}
export interface SegmentRow {
  name: string;
  values: (number | null)[];
  mix: (number | null)[];
  growth: (number | null)[];
}
export interface SegmentTable {
  dimension: string;            // segment_revenue | segment_result | segment_assets | segment_liabilities | other_expenses | ...
  title: string;
  periods: SegmentPeriod[];
  rows: SegmentRow[];
  totals: (number | null)[];
}
export interface CustomKpis {
  periods: string[];            // ISO dates
  rows: { name: string; unit: string | null; values: Record<string, number>; notes: Record<string, string> }[];
  status: Status;
  label: string;
}
/** GET /api/company/{id}/segments?basis= */
export interface SegmentsPayload {
  available: boolean;
  reason?: string;
  isin?: string;
  basis?: Basis;
  bases_available: Basis[];
  annual?: SegmentTable[];
  quarterly?: SegmentTable[];
  margin?: { title: string; periods: SegmentPeriod[]; rows: { name: string; values: (number | null)[] }[] } | null;
  schedules?: SegmentTable[];
  kpis: CustomKpis;
  unit?: string;
  source?: string;
  status?: Status;
  notes?: string[];
}

export interface PledgePoint {
  as_of: string;
  label: string;
  promoter_pct: number | null;
  pledged_shares: number | null;
  pledged_pct_promoter: number | null;
  pledged_pct_total: number | null;
  demat_pledged_shares: number | null;
  demat_pledged_pct: number | null;
  source: string;
}
export interface NamedHolder {
  group: "promoter" | "public";
  name: string;
  shares: number | null;
  pct: number | null;
  prev_pct: number | null;
  change: number | null;
  new: boolean;
}
/** GET /api/company/{id}/shareholding */
export interface ShareholdingPayload {
  available: boolean;
  reason?: string;
  quarters?: { period_end: string; label: string; detailed: boolean }[];
  rows?: { key: string; label: string; indent: number; values: (number | null)[]; holders: (number | null)[]; change_qoq: number | null; change_1y: number | null }[];
  total_holders?: (number | null)[];
  total_shares?: (number | null)[];
  pledge?: PledgePoint[];
  named?: NamedHolder[];
  named_exited?: { group: string; name: string; prev_pct: number | null }[];
  named_as_of?: string;
  named_prev?: string | null;
  latest_filed_at?: string | null;
  source?: string;
  status?: Status;
  notes?: string[];
  category_help?: Record<string, string>;
}

export interface ScoreInput {
  key: string;
  name: string;
  weight: number;
  percentile: number | null;      // 0-100 among peers; 100 is always best
  higher_is_better: boolean;
  absolute: boolean;              // true: already a 0-100 score, not ranked against peers
  value: number | null;
  peer_group: string | null;
  peer_count: number | null;
  unit: string;
  formula_id: string | null;
  reason: string | null;
}
export interface ScorePillar {
  key: string;
  title: string;
  what: string;
  score: number | null;           // 0-10
  light: Light;
  inputs: ScoreInput[];
  reason: string | null;
}
export interface ModelComponent {
  id: string;
  name: string;
  pass: boolean | null;
  detail: string;
  inputs: Record<string, number | null>;
}
export interface ModelResult {
  id: string;
  score: number | null;
  max?: number;
  passed?: number | null;
  evaluated?: number;
  zone?: string | null;           // Altman: safe | grey | distress
  flag?: boolean | null;          // Beneish: true above -1.78
  components: ModelComponent[];
  reason: string | null;
  period?: string | null;
  basis?: Basis | null;
  source?: string | null;
  name?: string;
  meaning?: string;
  formula?: string;
  notes?: string;
}
export interface RedFlag {
  id: string;
  title: string;
  triggered: boolean | null;      // null: could not be checked (why says the reason)
  severity: "high" | "medium" | "low";
  why: string;
  numbers: Record<string, number | string | null>;
  period: string | null;
  group: "statements" | "ownership" | "events" | "market";
}
export interface ScoreWeights {
  pillars: Record<string, Record<string, number>>;
  composite: Record<string, number>;
}
/** GET /api/company/{id}/scorecard */
export interface ScorecardPayload {
  available: boolean;
  reason?: string;
  isin: string;
  is_lender: boolean;
  financial_kind: string | null;
  peer_industry: string | null;
  as_of: string | null;
  pillars: ScorePillar[];
  composite: { score: number | null; groups: { key: string; title: string; score: number | null; weight: number; from: string[] }[]; reason: string | null; light: Light };
  weights: ScoreWeights;
  default_weights: ScoreWeights;
  rs_rank: number | null;
  models: { piotroski: ModelResult; altman_z: ModelResult; beneish_m: ModelResult };
  flags: RedFlag[];
  forensics: {
    score: number | null; evaluated: number; total: number; fired: number; reason: string | null;
    trend: { period_end: string; label: string; score: number | null; fired: number; evaluated: number }[];
    trend_note: string;
  };
  basis: Basis | null;
  source: string | null;
  status: Status | null;
  notes: string[];
}
/** GET/PUT/DELETE /api/scores/weights */
export interface ScoreWeightsPayload {
  weights: ScoreWeights;
  defaults: ScoreWeights;
  pillars: { key: string; title: string; what: string; inputs: { key: string; name: string; higher_is_better: boolean; applies_to: "all" | "lenders" | "non-lenders" }[] }[];
  composite: { key: string; title: string; from: string[] }[];
  rescored?: number;
}
export interface ProCon {
  rule: string;
  text: string;
  numbers: Record<string, number | string | null>;
  period: string | null;
}
/** GET /api/company/{id}/pros-cons */
export interface ProsConsPayload {
  available: boolean;
  reason?: string;
  pros: ProCon[];
  cons: ProCon[];
  basis?: Basis | null;
  source?: string | null;
  note?: string;
}

export interface ValuationBand {
  key: "pe" | "pb" | "ev_ebitda";
  title: string;
  points: { d: string; v: number }[];
  current: number | null;
  count: number;
  mean: number | null;
  median: number | null;
  sd: number | null;
  low2: number | null;
  low1: number | null;
  high1: number | null;
  high2: number | null;
  percentile: number | null;
  zone: string | null;
  reason: string | null;
  formula_id: string;
}
export interface QuickValue {
  id: string;
  title: string;
  value: number | null;           // Rs per share
  reason: string | null;
  margin_of_safety: number | null;
  assumptions: string;
  formula_id: string;
}
export interface DcfInputs {
  base_revenue: number;
  stages: [number, number][];     // [years, growth as a fraction]
  ebitda_margin: number;
  tax_rate: number;
  depreciation_pct: number;
  capex_pct: number;
  wc_pct: number;
  discount_rate: number;
  terminal_growth: number;
  net_debt: number;
  minority_interest: number;
  shares: number;
  debt_funding: number;
  interest: number;
}
/** GET /api/company/{id}/valuation */
export interface ValuationSummary {
  available: boolean;
  reason?: string;
  isin: string;
  name: string;
  symbol: string;
  price: number | null;
  data_as_of: string | null;
  basis: Basis;
  bases_available: Basis[];
  source: string | null;
  status: Status;
  is_lender: boolean;
  is_financial: boolean;
  financial_kind: string | null;
  bands: ValuationBand[];
  quick: QuickValue[];
  peg: { v: number | null; reason: string | null; growth_pct: number | null };
  comparables: {
    available: boolean; reason?: string | null; industry?: string; note?: string;
    rows?: { multiple: string; peer_median: number; peers: number; own: number | null; implied_value: number | null; margin_of_safety: number | null; reason: string | null }[];
  };
  prefill: {
    inputs: DcfInputs; notes: string[]; from: Record<string, string | number | null>;
    /** Starting discount rates: WACC for the FCFF model, cost of equity for the FCFE model. */
    starting_rates?: { fcff: number; fcfe: number };
  } | null;
  dcf_base: { value_per_share: number | null; margin_of_safety?: number | null; terminal_share?: number | null; reason?: string | null } | null;
  per_share: { eps: Metric; bvps: Metric; dps: Metric; roe: Metric };
  methods: string[];
  dcf_note: string | null;
  band_note: string;
  disclaimer: string;
}
export interface DcfRow {
  year: number; growth: number; revenue: number; ebitda: number; depreciation: number; ebit: number; tax: number;
  capex: number; working_capital: number; cash_flow: number; discount_factor: number; present_value: number;
}
/** POST /api/company/{id}/valuation/dcf {method: "fcff"|"fcfe", inputs: DcfInputs} */
export interface DcfResult {
  method: "fcff" | "fcfe";
  rows: DcfRow[];
  pv_cash_flows: number;
  terminal_value: number;
  pv_terminal: number;
  terminal_share: number | null;
  enterprise_value: number | null;
  equity_value: number;
  value_per_share: number;
  inputs: DcfInputs;
  price: number | null;
  margin_of_safety: number | null;
  sensitivity: { discount_rates: number[]; terminal_growths: number[]; values: (number | null)[][] };
  scenarios: Record<"bear" | "base" | "bull", { value_per_share: number | null; equity_value?: number; reason?: string;
    assumptions?: { growth_shift: number; margin_shift: number; discount_rate: number } }>;
  reverse?: { implied_growth: number | null; years?: number; reason: string | null };
  warning?: string;
  data_as_of: string | null;
  basis: Basis;
  source: string | null;
  disclaimer: string;
}
/** POST /api/company/{id}/valuation/model {method, params} */
export interface ModelValue {
  method: string;
  value_per_share: number | null;
  reason: string | null;
  price: number | null;
  margin_of_safety: number | null;
  inputs: Record<string, number>;
  per_share: { eps: number | null; bvps: number | null; dps: number | null; roe_pct: number | null };
  data_as_of: string | null;
  disclaimer: string;
}
export interface ValuationSnapshot {
  id: number;
  isin: string;
  method: string;
  name: string | null;
  inputs: Record<string, unknown>;
  result: { value_per_share?: number | null; equity_value?: number | null; margin_of_safety?: number | null };
  price: number | null;
  data_as_of: string | null;
  created_at: string;
  symbol: string | null;
  company: string | null;
}

export interface Announcement {
  id: string;
  subject: string;
  text: string;
  category: string;
  category_label: string;
  at: string;                     // ISO with +05:30 (exchange broadcast time)
  link: string | null;
  source?: string;
  isin?: string | null;
  symbol?: string;
  company?: string | null;
}
/** GET /api/company/{id}/filings?category= */
export interface FilingsPayload {
  isin: string;
  announcements: Announcement[];
  categories: { key: string; label: string; count: number }[];
  results: { basis: Basis; period_type: "Q" | "A"; period_end: string; audited: string | null; at: string | null; link: string | null; loaded: boolean; format: string | null; source: string }[];
  ratings: { agency: string | null; rating: string | null; action: string | null; outlook: string | null; rated_on: string | null; at: string | null; source: string }[];
  board_meetings: { date: string; purpose: string; source: string }[];
  actions: { ex_date: string; record_date: string | null; type: string; purpose: string; dividend: number | null; source: string }[];
  coverage: { first: string | null; last: string | null; retrieved_at: string | null; total: number };
  note: string | null;
  times: string;
}
export interface NewsItem {
  title: string;
  link: string;
  publisher: string;
  feed: string;
  at: string | null;              // ISO UTC
}
/** GET /api/company/{id}/news and GET /api/news */
export interface NewsPayload {
  available?: boolean;
  query?: string;
  items: NewsItem[];
  error?: string | null;
  errors?: string[];
  feeds?: string[];
  source?: string;
  note?: string;
  reason?: string;
}
/** GET /api/timeline?watchlist=&category=&days= */
export interface TimelinePayload {
  scope: string | null;
  days?: number;
  items: Announcement[];
  categories?: { key: string; label: string; count: number }[];
  latest?: string | null;
  source?: string;
  times?: string;
  note: string | null;
}

export interface SectorSummary {
  name: string;
  companies: number;
  market_cap: number | null;
  index: string | null;
  pe: number | null; pb: number | null; ev_ebitda: number | null; roe: number | null; roce: number | null;
  sales_growth: number | null; profit_growth: number | null; sales_growth_3y: number | null; profit_growth_3y: number | null;
  debt_to_equity: number | null; opm: number | null; npm: number | null; dividend_yield: number | null;
  composite_score: number | null; pe_aggregate: number | null; above_200dma_pct: number | null;
  change_pct: number | null; return_1w: number | null; return_1m: number | null; return_3m: number | null;
  return_6m: number | null; return_1y: number | null;
  change_pct_vs_market: number | null; return_1w_vs_market: number | null; return_1m_vs_market: number | null;
  return_3m_vs_market: number | null; return_6m_vs_market: number | null; return_1y_vs_market: number | null;
  index_returns: Record<string, number | null> | null;
}
/** GET /api/sectors */
export interface SectorsPayload {
  available: boolean;
  reason?: string;
  as_of: string | null;
  sectors: SectorSummary[];
  companies: number;
  benchmark: Record<string, number | string | null>;
  nifty_500: Record<string, number | null> | null;
  note: string;
  source: string;
}
/** GET /api/sectors/{name} */
export interface SectorDetail {
  available: boolean;
  reason?: string;
  name: string;
  as_of: string | null;
  summary: SectorSummary;
  sub_industries: { name: string; companies: number; market_cap: number | null; pe: number | null; roce: number | null; return_1y: number | null }[];
  columns: string[];              // screener field keys, in display order
  rows: (Record<string, number | string | null> & { isin: string; symbol: string; name: string })[];
  index_series: { index: string; benchmark: string; points: { d: string; sector: number; benchmark: number | null }[] } | null;
  benchmark: Record<string, number | null>;
  note: string;
}

export interface CompareCompany {
  isin: string;
  symbol: string;
  name: string | null;
  industry: string | null;
  sector: string | null;
  financial_kind: string | null;
  basis: Basis | null;
  source: string | null;
  status: Status | null;
  period: string | null;
  as_of: string | null;
  in_snapshot: boolean;
}
export interface CompareRow {
  key: string;
  name: string;
  unit: string;
  description: string;
  formula_id: string | null;
  higher_is_better: boolean | null;
  values: (number | null)[];      // one per company, in order
  best: number | null;            // index of the better value by this measure alone, when that is meaningful
}
/** GET /api/compare?ids=RELIANCE,TCS (up to four; ISIN, NSE symbol or BSE code) */
export interface ComparePayload {
  companies: CompareCompany[];
  groups: { title: string; rows: CompareRow[] }[];
  prices: { t: string[]; series: { isin: string; symbol: string; values: (number | null)[] }[]; from: string; note: string } | null;
  notes: string[];
  max: number;
}

// ----------------------------------------------------------------------------- PEAD research (Phase 3)

export type TimingClass = "pre_market" | "during_market" | "post_market" | "weekend_holiday";
export type Stage = "base" | "day0" | "drift" | "extended";

/** One quarterly result. AR/CAR fields are fractions (0.01 = 1%); growth, gap and margin fields are % / bps. */
export interface PeadEvent {
  event_id: string;
  isin: string;
  symbol: string | null;
  name: string | null;
  period_end: string;
  fiscal_label: string;
  event_time: string;
  time_source: "announcement" | "filing_listing";
  listing_time: string | null;
  announcement_time: string | null;
  timing_class: TimingClass | null;
  day0: string | null;
  day0_reason: string | null;
  knowledge_cutoff: string | null;
  source_url: string | null;
  basis: "C" | "S" | null;
  security_status: string | null;
  industry: string | null;
  sector_index: string | null;
  sue: number | null;
  sue_n: number | null;
  sue_sigma: number | null;
  sue_flags: string | null;
  sue_reason: string | null;
  eps: number | null;
  eps_year_ago: number | null;
  sue_c: number | null;
  sue_s: number | null;
  rev_yoy: number | null;
  rev_qoq: number | null;
  rev_yoy_accel: number | null;
  rev_qoq_vs_season: number | null;
  ebitda_yoy: number | null;
  ebitda_qoq: number | null;
  pat_yoy: number | null;
  pat_qoq: number | null;
  pat_ex_yoy: number | null;
  exceptional_share_pct: number | null;
  margin_yoy_bps: number | null;
  margin_qoq_bps: number | null;
  cfo_to_pat: number | null;
  roce: number | null;
  is_lender: boolean | null;
  prev_close: number | null;
  prev_close_raw: number | null;
  day0_open: number | null;
  day0_close: number | null;
  gap_pct: number | null;
  gap_meaningful: boolean | null;
  day0_ret: number | null;
  vol_ratio: number | null;
  deliv_pct: number | null;
  deliv_spike: number | null;
  close_in_range: number | null;
  dist_52w_high: number | null;
  rs_pre_60: number | null;
  mcap_cr: number | null;
  mcap_basis: string | null;
  adv20_cr: number | null;
  beta: number | null;
  ar0: number | null;
  car_d1: number | null;
  car_d2_5: number | null;
  car_d2_20: number | null;
  car_d2_60: number | null;
  car_d2_120: number | null;
  sessions_after: number | null;
  price_breaks: string | null;
  last_traded: string | null;
  status: string;
  computed_at: string | null;
}

export interface PeadScannerRow extends PeadEvent {
  sessions_since: number;
  car_so_far: number | null;
  last_close: number | null;
  dist_sma20_pct: number | null;
  stage: Stage;
  history_car_d2_20: number | null;
  history_n: number;
  beats_in_row: number;
  quality_score: number | null;
  components: Record<string, number | null>;
  pead_score: number | null;
  score_detail: { weights_total: number; weights_used: number; missing: string[]; reason?: string };
}

export interface PeadScanner {
  rows: PeadScannerRow[];
  screen: string;
  screens: Record<string, { name: string; rule: string }>;
  weights: Record<string, number>;
  components: Record<string, string>;
  stages: Record<string, string>;
  preset: Record<string, number | boolean | null>;
  sample_size: number;
  as_of: string | null;
  meta: Record<string, string>;
  timing_labels: Record<string, string>;
}

export interface PeadStatus {
  built_at: string | null;
  calc_version: string | null;
  sessions_to: string | null;
  counts: Record<string, number>;
  timing: Record<string, number>;
  events: number;
  companies: number;
  with_sue: number;
  first_day0: string | null;
  last_day0: string | null;
  inactive_companies: number;
  from_announcement: number;
  notes: string[];
}

export interface CurvePoint {
  day: number;
  n: number;
  n_ar: number;
  aar: number | null;
  car: number | null;
  se: number | null;
  lo: number | null;
  hi: number | null;
  t: number | null;
}

export interface MeanT {
  mean: number | null;
  median: number | null;
  t: number | null;
  n: number;
  positive_pct: number | null;
}

export interface PeadStudy {
  model: string;
  model_label: string;
  days: number[];
  groups: { name: string; n: number; curve: CurvePoint[]; windows: Record<string, MeanT>; mean_sue: number | null }[];
  n_events: number;
  coverage: { quarter: string; period_end: string; events: number; share_of_companies_pct: number | null; incomplete: boolean }[];
  warnings: string[];
  window_labels: Record<string, string>;
  snapshots: number[];
  method: Record<string, string>;
}

export interface PeadEventDetail {
  event: PeadEvent;
  figures: { basis: string; line_item: string; current: number | null; year_ago: number | null; prev_quarter: number | null; unit: string; filed_at: string | null }[];
  returns: { rel_day: number; date: string; ret: number | null; ar_mkt: number | null; ar_sector: number | null; ar_mm: number | null; car_mkt: number | null; car_sector: number | null; car_mm: number | null }[];
  history: { event_id: string; fiscal_label: string; day0: string | null; sue: number | null; car_d2_20: number | null; car_d2_60: number | null; timing_class: string | null }[];
  sue_flags_text: string[];
  timing_labels: Record<string, string>;
}

export interface PeadCalendarRow {
  symbol: string;
  isin: string | null;
  name: string | null;
  meeting_date: string;
  purpose: string;
  published_on: string | null;
  industry: string | null;
  last_result: string | null;
  last_sue: number | null;
  last_car_d2_20: number | null;
  has_filings: boolean;
}

// ----------------------------------------------------------------------------- backtests (Phase 3)

export interface BacktestSection {
  name: string;
  from: string | null;
  to: string | null;
  total_return_pct: number | null;
  cagr_pct: number | null;
  ann_return_pct: number | null;
  ann_vol_pct: number | null;
  sharpe: number | null;
  sortino: number | null;
  max_drawdown_pct: number | null;
  max_drawdown_peak: string | null;
  max_drawdown_trough: string | null;
  benchmark: { total_return_pct: number | null; cagr_pct: number | null; max_drawdown_pct: number | null; sharpe: number | null };
  excess_cagr_pct: number | null;
  trades: { trades: number; win_rate_pct: number | null; avg_return_pct: number | null; median_return_pct: number | null; avg_sessions_held: number | null; best_pct: number | null; worst_pct: number | null };
  gross_avg_return_pct: number | null;
  turnover_x: number | null;
  costs_total: number;
  charges_total: number;
  slippage_total: number;
  exposure_pct: number | null;
  avg_invested_pct: number | null;
  reason?: string;
}

export interface BacktestTrade {
  id: string;
  isin: string;
  symbol: string;
  entry_date: string;
  entry_price: number;
  exit_date: string;
  exit_price: number;
  exit_reason: string;
  qty: number;
  value_in: number;
  gross_return_pct: number | null;
  net_return_pct: number | null;
  net_pnl: number | null;
  costs: number;
  sessions_held: number;
  flags: string[];
  [meta: string]: unknown;
}

export interface BacktestResult {
  run_id?: number;
  ran_at?: string;
  name?: string | null;
  kind: "pead" | "momentum";
  spec: Record<string, any>;
  spec_hash: string;
  engine_version: number;
  data_as_of: string;
  events_built_at: string | null;
  split_date: string | null;
  sections: BacktestSection[];
  curve: { date: string; equity: number; benchmark: number | null; drawdown: number }[];
  car_curve: CurvePoint[];
  trades: BacktestTrade[];
  signals: Record<string, number>;
  skipped: Record<string, number>;
  warnings: string[];
  data_gaps: { what: string; sessions: number | null; first: string | null; last: string | null; incomplete?: boolean }[];
  costs: Record<string, number>;
  round_trip_cost_pct_1_lakh: number;
  method: Record<string, string>;
}

export interface BacktestDefaults {
  pead: Record<string, any>;
  momentum: Record<string, any>;
  costs: Record<string, number>;
  cost_notes: Record<string, string>;
  cost_disclaimer: string;
  benchmarks: string[];
}

export interface SavedStrategy {
  id: number;
  name: string;
  kind: "pead" | "momentum";
  version: number;
  created_at: string;
  updated_at: string;
  spec: Record<string, any>;
  spec_hash: string;
}

export interface BacktestRunSummary {
  id: number;
  strategy_id: number | null;
  version: number | null;
  name: string | null;
  kind: string;
  spec_hash: string;
  engine_version: number;
  data_as_of: string | null;
  summary: { cagr_pct?: number | null; max_drawdown_pct?: number | null; sharpe?: number | null; trades?: number; oos_cagr_pct?: number | null };
  ran_at: string;
}
