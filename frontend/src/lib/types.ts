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
  nse_as_of: string | null;           // NSE's own latest session: BSE's file can arrive first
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
  /** Yearly figures of a fallback source that contradicted the company's own quarters and are in quarantine. */
  held_back?: { scope: "all" | "sales"; reason: string } | null;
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
  held_back?: string | null;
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
  /** How many securities in the universe have a value for each field the query uses (missing never matches). */
  coverage?: { key: string; name: string; with_value: number; of: number }[];
  /** Set when the screen ran as of a past date (only what had been filed by then). */
  point_in_time?: { requested: string; as_of: string; rows: number; built_at: string; seconds: number;
    unavailable: { key: string; name: string }[]; notes: string[] } | null;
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
  alert_notifications: boolean;
  menubar_mood: boolean;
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
/** GET /api/sector-stages?level=&weight=&period= */
export interface StageGroup {
  name: string;
  companies: number;
  return_pct: number | null;
  vs_benchmark: number | null;
  day_pct: number | null;
  up: number; down: number; not_counted: number;
  stage: 1 | 2 | 3 | 4 | null;
  weeks: number | null;
  since: string | null;
  at_least: boolean;               // the stage already held in the first week that could be read
  average: number | null; slope_pct: number | null; distance_pct: number | null;
  reason: string | null;           // why there is no stage
  points: [string, number, number | null, number | null][];   // date, group, 150-session average, benchmark (100 at the start)
  members: { isin: string; symbol: string | null; name: string | null; return_pct: number | null }[];
}
export interface SectorStagesPayload {
  available: boolean;
  reason?: string;
  as_of: string;
  level: "sector" | "industry";
  weight: "equal" | "cap";
  period: string;
  start: string;
  benchmark: string;
  benchmark_return: number | null;
  groups: StageGroup[];
  too_small: { name: string; companies: number }[];
  stages: Record<string, { name: string; rule: string }>;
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
  /** Word-count tone of this quarter's concall transcript, when it is in the document library (context only). */
  concall_tone?: { doc_id: string; score: number | null; label: string; scope: string; positive: number; negative: number; words: number; reason: string | null } | null;
  concall_tone_note?: string;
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

// ----------------------------------------------------------------------------- Market Pulse (Phase 4)

export interface MoodReading {
  key: string; name: string; unit: string; higher_means: "greed" | "fear"; why: string; source: string; formula_id: string;
  date: string | null; raw: number | null; score: number | null; state: "ok" | "stale" | "warming" | "missing"; reason: string | null;
  used: boolean; history: { date: string; raw: number | null; score: number | null }[];
}
export interface MoodPayload {
  as_of: string | null; score: number | null; zone: string | null; used?: number; of?: number; readings: MoodReading[];
  history: { date: string; score: number | null; readings?: number }[]; note: string | null; behind?: boolean; latest_session?: string | null;
  zones: { from: number; label: string }[]; window: number; built_at: string | null; method?: string;
  missing?: { key: string; name: string; reason: string }[];
}
export interface FlowDay { date: string; fii_buy?: number | null; fii_sell?: number | null; fii_net?: number | null; dii_buy?: number | null; dii_sell?: number | null; dii_net?: number | null }
export interface ParticipantRow {
  participant: string; label: string; fut_idx_long: number; fut_idx_short: number; fut_idx_net: number; fut_idx_long_pct: number | null;
  opt_idx_call_net: number; opt_idx_put_net: number; fut_stk_net: number; total_long: number; total_short: number;
}
export interface FlowsPayload {
  cash: { rows: FlowDay[]; unit: string; scope: string; nse_only: Record<string, number | null>; source: string; first: string | null; note: string | null };
  participants: { as_of: string | null; rows: ParticipantRow[]; history: Record<string, number | string | null>[]; unit: string; source: string; note: string | null };
}
export interface BreadthDay {
  date: string; advances: number; declines: number; unchanged: number; ad_ratio: number | null; highs: number | null; lows: number | null;
  net_highs: number | null; above_50: number | null; above_200: number | null;
}
export interface BreadthPayload { rows: BreadthDay[]; latest: BreadthDay | null; universe?: string; note?: string; built_at?: string | null }
export interface DeliveryPayload {
  rows: { date: string; delivery_pct: number | null; avg_20: number | null; traded_value_cr: number | null; stocks: number }[];
  latest: { date: string; delivery_pct: number | null; avg_20: number | null } | null; shockers: Record<string, number | string | null>[];
  formula?: string; source?: string;
}
export interface SurveillanceMember {
  list: string; symbol: string; isin: string | null; company: string | null; stage: string | null; code: string | null; description: string | null;
  first_seen: string; last_seen: string; new: boolean; since_tracking_began: boolean;
}
export interface SurveillancePayload {
  lists: { list: string; label: string; as_of: string; members: number; added: number }[]; members: SurveillanceMember[];
  removed_30d?: { list: string; symbol: string; isin: string | null; company: string | null; stage: string | null; first_seen: string; last_seen: string }[];
  source?: string; tracked_from?: string | null; note: string | null;
}
export interface DealRow {
  id: string; date: string; kind: "bulk" | "block" | "short"; symbol: string; isin: string | null; company: string | null; client: string | null;
  side: string | null; quantity: number | null; price: number | null; value_cr: number | null; remarks: string | null;
}
export interface DealsPayload { rows: DealRow[]; as_of?: string; since?: string; first?: string | null; note: string | null; source?: string; unit?: string }
export interface InsiderRow {
  id?: string; isin?: string | null; symbol?: string; company_name?: string | null; person: string | null; category: string | null;
  security_type: string | null; trade_type: string | null; mode: string | null; quantity: number | null; value: number | null;
  before_pct: number | null; after_pct: number | null; from_date: string | null; to_date: string | null; at: string | null; link: string | null;
}
export interface SastRow {
  id?: string; isin?: string | null; symbol?: string; company?: string | null; acquirer: string | null; regulation: string | null; deal_type: string | null;
  promoter: boolean | null; shares_after: number | null; pct_after: number | null; period: string | null; at: string | null; link: string | null;
}
export interface IpoRow {
  symbol: string; company: string | null; stage: "open" | "upcoming" | "closed"; segment: string | null; issue_type: string | null;
  price_band: string | null; issue_size: number | null; open_date: string; close_date: string | null; listing_date: string | null;
  subscribed_times: number | null; isin: string | null; listed: boolean;
}
export interface IposPayload { open: IpoRow[]; upcoming: IpoRow[]; closed: IpoRow[]; note: string | null; subscription_note?: string; source?: string }
export interface CalendarItem { date: string; kind: "results" | "corporate_action" | "ipo" | "holiday"; title: string; symbol: string | null; isin: string | null; detail: string | null }
export interface PulseAnnouncement { id: string; isin: string | null; symbol: string | null; company: string | null; subject: string; category: string; category_label: string; at: string | null; link: string | null }
export interface FeedStatus { key: string; label: string; ok: boolean | null; last_ok_at: string | null; last_error_at: string | null; error: string | null; state: "ok" | "failing" | "never" }
export interface McapBucket { bucket: string; companies: number; total_mcap: number; smallest: number; median_change: number | null; advances: number; declines: number; median_1m: number | null; share_pct: number | null }
export interface CompanyMarketData {
  deals: Omit<DealRow, "id" | "symbol" | "isin" | "company">[]; insider: InsiderRow[]; sast: SastRow[];
  surveillance: { list: string; stage: string | null; code: string | null; description: string | null; first_seen: string; last_seen: string; current: boolean }[];
  on_list: boolean; lists_loaded: boolean; insider_fetched_at: string | null; notes: Record<string, string | null>;
}
export interface WorkspaceItem { id: string; widget: string; size: "s" | "m" | "l" | "xl"; config: Record<string, string | number | boolean | null> }
export interface Workspace { id: number; name: string; layout: WorkspaceItem[]; position: number }

// ----------------------------------------------------------------------------- trackers
export interface TrackerSeries {
  id: string; name: string; category: "macro" | "commodity" | "production"; unit: string | null; frequency: string; origin: "market" | "official" | "imported";
  source: string; status: string; description: string | null; links: { industries: string[]; symbols: string[] }; editable: boolean; points: number;
  label: string; latest: number | null; latest_date: string | null; change: number | null; change_label: string | null; first_date: string | null; spark: (number | null)[];
}
export interface TrackerList {
  series: TrackerSeries[]; unavailable: { id: string; name: string; category: string; source: string; reason: string }[]; categories: string[];
  import_suggestions: Record<string, { name: string; why: string }[]>;
}
export interface TrackerDetail extends TrackerSeries {
  t: string[]; v: (number | null)[]; revisions: number; correlation_note: string;
  stocks: { isin: string; symbol: string; name: string; industry: string | null; market_cap: number | null; price: number | null; change_pct: number | null;
    return_1m: number | null; return_3m: number | null; return_1y: number | null; linked_by: string; correlation: number | null; correlation_months: number | null }[];
}

// ----------------------------------------------------------------------------- alerts
export interface AlertParam { name: string; label: string; kind: "number" | "select"; default: string | number | null; unit: string | null; min: number | null; max: number | null; options: { value: string; label: string }[] }
export interface AlertRule { key: string; group: string; label: string; description: string; scopes: ("stock" | "watchlist" | "screen" | "market")[]; params: AlertParam[]; kind: string; source: string }
export interface AlertItem {
  id: number; name: string; kind: string; scope: "stock" | "watchlist" | "screen" | "market"; target: string | null; params: Record<string, string | number>;
  enabled: boolean; notify: boolean; note: string | null; created_at: string; updated_at: string; last_checked_at: string | null; last_data_date: string | null;
  last_error: string | null; rule_label: string; group: string | null; summary: string; fired: number; last_fired: string | null; watching?: number | null;
}
export interface AlertEvent {
  id: number; alert_id: number | null; alert_name: string | null; kind: string; isin: string | null; symbol: string | null; title: string; body: string;
  evidence: Record<string, unknown>; link: string | null; data_date: string | null; fired_at: string; read_at: string | null; notify: number; notified_at: string | null;
}
export interface PulseOverview {
  mood: { date: string; score: number | null; zone: string | null; readings: number } | null;
  fii_dii: Record<string, number | null>; fii_dii_date: string | null;
}

// ============================================================================ Phase 5: portfolios, journal, Master Tracker

export type Asset = "equity" | "equity_fund" | "other_fund";

export interface Portfolio {
  id: number;
  name: string;
  description: string | null;
  benchmark: string;
  auto_actions: boolean;
  txns: number;
  securities: number;
  created_at: string;
  updated_at: string;
}

export interface Holding {
  isin: string;
  symbol: string;
  name: string;
  asset: Asset;
  qty: number;
  avg_cost: number | null;
  invested: number | null;
  price: number | null;
  price_date: string | null;
  price_source: string | null;
  value: number | null;
  unrealised: number | null;
  unrealised_pct: number | null;
  day_change: number | null;
  day_change_pct: number | null;
  realised: number | null;
  dividends: number | null;
  dividends_estimated: boolean;
  total_pnl: number | null;
  contribution_pct: number | null;
  xirr: number | null;
  qty_long_term: number;
  qty_short_term: number;
  next_long_term: string | null;
  cost_unknown: boolean;
  charges: number;
  weight?: number | null;
  last_sale?: string | null;
  reason: string | null;
}

export interface PortfolioSummary {
  portfolio: Portfolio;
  as_of: string | null;
  totals: {
    value: number | null; invested: number | null; unrealised: number | null; unrealised_pct: number | null; realised: number;
    dividends: number; charges: number; total_pnl: number; day_change: number | null; day_change_pct: number | null;
    xirr: number | null; xirr_note: string | null; twr_total: number | null; twr_cagr: number | null; twr_reason: string | null;
    since: string | null; holdings: number; value_incomplete: boolean; value_cost_unknown: number | null;
  };
  holdings: Holding[];
  closed: Holding[];
  benchmark: { name: string; value: number | null; xirr: number | null; note: string; reason?: string; as_of?: string };
  excluded_from_xirr: { isin: string; symbol: string; reason: string }[];
  warnings: { isin: string; text: string }[];
  notes: string[];
  corporate_actions: { isin: string; symbol: string; date: string; kind: string; ratio: number; held_before: number; held_after: number; note: string }[];
  sources: Record<string, string>;
}

export interface PortfolioTxn {
  id: number;
  portfolio_id: number;
  isin: string;
  symbol: string;
  name: string | null;
  asset: Asset;
  asset_label: string;
  kind: "buy" | "sell" | "opening" | "bonus" | "split" | "dividend";
  trade_date: string;
  trade_time: string | null;
  quantity: string;
  price: string | null;
  charges: string;
  stt: string;
  exchange: string | null;
  broker: string | null;
  symbol_raw: string | null;
  source: string;
  source_ref: string | null;
  import_id: number | null;
  note: string | null;
}

export interface PerformancePayload {
  series: { date: string; value: number; net_invested: number; benchmark: number | null }[];
  twr: { total: number | null; annualised: number | null; days: number };
  unit_value: { date: string; value: number }[];
  yearly: { year: number; return: number | null; partial: boolean }[];
  benchmark?: string;
}

export interface TaxMatch {
  isin: string; symbol: string; name: string; buy_date: string | null; sell_date: string; qty: number; sale_value: number;
  proceeds: number; cost: number | null; fmv: number | null; cost_for_tax: number | null; gain: number | null;
  gain_after_all_charges: number | null; term: "short" | "long" | "intraday" | "unmatched"; asset: Asset; grandfathered: boolean;
  lot_origin: string | null; days: number | null; note: string | null;
}

export interface TaxYear {
  fy: string;
  short_term_gains: number; short_term_losses: number; long_term_gains: number; long_term_losses: number;
  net_short_term: number; net_long_term: number; exemption_limit: number; exemption_used: number;
  taxable_short_term: number; taxable_long_term: number; loss_carried_forward_short: number; loss_carried_forward_long: number;
  tax_lines: { kind: string; rate: number; taxable: number; tax: number }[];
  tax_before_cess: number; cess: number; tax_estimate: number; intraday_result: number; other_fund_gains: number;
  unpriced_sales: number; grandfathering_benefit: number;
  matches: TaxMatch[];
}

export interface TaxRules {
  periods: { from: string | null; to: string | null; stcg_rate: number; ltcg_rate: number; ltcg_exemption: number; label: string }[];
  cess_pct: number;
  lt_months_equity: number;
  grandfather_date: string;
  confirmed: boolean;
}

export interface OpenLot {
  isin: string; symbol: string; name: string; acquired: string; qty: number; origin: string; cost: number | null;
  cost_for_tax: number | null; value: number | null; gain: number | null; term: "short" | "long"; long_term_from: string;
  asset: Asset; grandfathered: boolean;
}

export interface TaxPayload {
  years: TaxYear[];
  this_fy: string;
  rules: TaxRules;
  exemption: { fy: string; limit: number; used: number; left: number };
  unrealised: { short: number; long: number };
  open_lots: OpenLot[];
  turning_long_term: OpenLot[];
  notes: string[];
  confirm_rates: boolean;
}

export interface DiagnosticsPayload {
  empty: boolean;
  reason?: string;
  as_of?: string;
  holdings: { isin: string; symbol: string; name: string; weight: number; sector: string; size: string | null; style: string | null;
    pe: number | null; red_flags: number | null; forensics_score: number | null; composite_score: number | null; flags?: string[] | null }[];
  sectors: { name: string; weight: number }[];
  sizes: { name: string; weight: number }[];
  style_box: Record<string, number>;
  unboxed: number;
  pe: { pe: number | null; coverage: number | null; reason?: string; earnings_yield?: number; benchmarks: Record<string, { pe: number; date: string }> };
  concentration: { top1: number; top5: number; hhi: number | null; effective_holdings: number | null; holdings: number;
    sector_hhi: number | null; effective_sectors: number | null };
  correlation: { average: number | null; pairs: number };
  diversification: { score: number | null; parts: Record<string, number | null>; weights?: Record<string, number>; left_out?: string[];
    reason?: string; effective_holdings?: number };
  overlap: { portfolios: { id: number; name: string; overlap: number; common: string[] }[]; index_share: Record<string, number> };
  red_flags: { weight: number; holdings: DiagnosticsPayload["holdings"]; not_scored: string[] };
  surveillance: { isin: string; symbol: string; list: string; stage: string | null; weight: number }[];
  notes: string[];
}

export interface TradeImportRow {
  row: number | null; isin: string; symbol: string; name: string; kind: string; trade_date: string; trade_time: string | null;
  quantity: string; price: string | null; charges: string; stt: string; exchange: string | null; matched_by: string; confidence: string;
}

export interface TradeImportPreview {
  token: string;
  kind: string;
  kind_label: string;
  filename: string;
  sheet?: string;
  header_row?: number;
  columns?: string[];
  mapping: Record<string, string> | null;
  fields?: { key: string; label: string }[];
  rows: TradeImportRow[];
  rows_total: number;
  rejects: { row: number | null; raw: Record<string, unknown>; reason: string }[];
  rejects_total: number;
  by_kind: Record<string, number>;
  first_date: string | null;
  last_date: string | null;
  securities: number;
  name_matches: number;
  levies?: Record<string, string>;
  cas?: { file_type: string; period: { from?: string; to?: string }; note?: string };
}

export interface PortfolioImport {
  id: number; kind: string; filename: string | null; rows_total: number; rows_added: number; rows_duplicate: number;
  rows_rejected: number; rows_present: number; created_at: string;
}

export interface JournalEntry {
  id: number;
  isin: string | null;
  symbol: string | null;
  portfolio_id: number | null;
  direction: "long" | "short";
  status: "planned" | "open" | "closed";
  setup: string | null;
  thesis: string | null;
  entry_date: string | null;
  entry_price: string | null;
  quantity: string | null;
  stop: string | null;
  target: string | null;
  exit_date: string | null;
  exit_price: string | null;
  exit_reason: string | null;
  fees: string | null;
  review: string | null;
  grade: string | null;
  tags: string[];
  screenshot: string | null;
  risk_per_share: number | null;
  risk_amount: number | null;
  reward_risk: number | null;
  r_multiple: number | null;
  pnl: number | null;
  return_pct: number | null;
  days_held: number | null;
  created_at: string;
  updated_at: string;
}

export interface JournalStats {
  closed: number; wins: number; losses: number; win_rate: number | null; avg_r: number | null; avg_win: number | null;
  avg_loss: number | null; profit_factor: number | null; total_pnl: number | null;
  setups: { setup: string; trades: number; wins: number; win_rate: number; avg_r: number | null; pnl: number }[];
  best_setup: string | null; worst_setup: string | null; open: number; planned: number; without_stop: number; setups_known: string[];
}

export interface TrackerRow {
  isin: string;
  symbol: string;
  name: string | null;
  price?: number | null;
  change_pct?: number | null;
  market_cap?: number | null;
  pe?: number | null;
  rs_rank?: number | null;
  return_3m?: number | null;
  return_1y?: number | null;
  from_52w_high?: number | null;
  composite_score?: number | null;
  score_growth?: number | null;
  score_profitability?: number | null;
  score_valuation?: number | null;
  score_health?: number | null;
  red_flags?: number | null;
  fii_change?: number | null;
  dii_change?: number | null;
  promoter_change?: number | null;
  delivery_1m?: number | null;
  sales_growth_qtr_yoy?: number | null;
  profit_growth_qtr_yoy?: number | null;
  not_in_snapshot?: boolean;
  conviction: number | null;
  note: string | null;
  added_at: string;
  position: number;
  institutional_change: number | null;
  acceleration: { basis: string; quarters: string[]; sales_yoy: (number | null)[]; profit_yoy: (number | null)[];
    sales_accel: number | null; profit_accel: number | null; accelerating: boolean | null } | null | undefined;
  pead: { stage: string | null; pead_score: number | null; sue: number | null; sessions_since: number | null; event_id: string; day0: string } | null | undefined;
  held_in: string[];
}

export interface BackupManifest {
  app: string; format: number; app_version: string; created_at: string; counts: Record<string, number>; note: string;
}
