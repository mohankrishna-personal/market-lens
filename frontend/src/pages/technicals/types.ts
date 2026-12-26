/**
 * Payloads of the Technicals API (backend/marketlens/services/technicals.py). Every figure the backend
 * cannot work out arrives as null with a reason; nothing here is filled in by the page.
 */
import type { Metric } from "@/lib/types";

export type Direction = "up" | "down";

// ----------------------------------------------------------------------------- one stock

export interface AverageRow {
  n: number;
  sma: Metric;
  distance: Metric;
  above: boolean | null;
  spans_break: boolean;
}

export interface TechSummary {
  price: Metric;
  change_pct: Metric;
  averages: AverageRow[];
  trend: string;
  above_count: number;
  known_count: number;
  warnings: string[];
  range_sessions: number;
  rsi: Metric;
  rsi_state: string | null;
  macd: Metric;
  macd_signal: Metric;
  macd_hist: Metric;
  macd_state: string | null;
  atr: Metric;
  atr_pct: Metric;
  high_52w: Metric;
  low_52w: Metric;
  from_52w_high: Metric;
  from_52w_low: Metric;
}

export interface LevelRow {
  price: number | null;
  kind: "support" | "resistance";
  touches: number;
  swing_highs: number;
  swing_lows: number;
  low: number | null;
  high: number | null;
  first_touch: string | null;
  last_touch: string | null;
  touch_dates: string[];
  distance_pct: number | null;
  within_tolerance: boolean;
}

export interface Levels {
  rows: LevelRow[];
  found: number;
  pivot_window: number;
  min_touches: number;
  swing_points: number;
  tolerance: Metric;
  from: string | null;
  to: string | null;
  reason: string | null;
  starts_after_break: string | null;
}

export interface GapRow {
  date: string;
  direction: Direction;
  open: number | null;
  prev_close: number | null;
  edge: number | null;
  gap_pct: number | null;
  beyond_pct: number | null;
  volume: number | null;
  volume_multiple: number | null;
  filled: boolean | null;
  filled_on: string | null;
  sessions_to_fill: number | null;
  fill_reason: string | null;
  open_from: number | null;
  open_to: number | null;
  days_since_prev: number;
  after_halt: boolean;
}

export interface CrossRow {
  date: string;
  pair: string;
  direction: Direction;
  label: string;
  fast: number | null;
  slow: number | null;
  close: number | null;
  return_since_pct: number | null;
  return_reason: string | null;
  sessions_ago: number;
  spans_break: boolean;
}

export interface BreakoutRow {
  date: string;
  n: number;
  direction: Direction;
  level: number | null;
  close: number | null;
  by_pct: number | null;
  volume_multiple: number | null;
  return_since_pct: number | null;
  return_reason: string | null;
  sessions_ago: number;
  spans_break: boolean;
  held_5: boolean | null;
  held_10: boolean | null;
}

export interface StockBreak {
  date: string | null;
  move_pct: number | null;
  actions: string | null;
  note: string;
  in_window: boolean;
}

export interface TechAnalysis {
  isin: string;
  name: string | null;
  symbol: string;
  freshness: string;
  lookback: string;
  lookbacks: string[];
  available: boolean;
  reason?: string;
  exchange?: string;
  as_of?: string;
  source?: string;
  status?: string;
  sessions?: number;
  first?: string | null;
  window_from?: string | null;
  window_sessions?: number;
  summary?: TechSummary;
  levels?: Levels;
  gaps?: { rows: GapRow[]; open: number; min_gap_pct: number; halt_days: number; volume_window: number };
  crossovers?: { rows: CrossRow[]; pairs: { key: string; name: string }[] };
  breakouts?: { rows: BreakoutRow[]; windows: number[]; hold_sessions: number[] };
  data_breaks?: StockBreak[];
  notes?: string[];
}

// ----------------------------------------------------------------------------- market scan

export interface ScanBase {
  isin: string;
  symbol: string;
  name: string | null;
  series: string | null;
  close: number | null;
  change_pct: number | null;
  market_cap: number | null;
  sector: string | null;
  traded_value_cr: number | null;
}

export interface ScanGap extends ScanBase {
  direction: Direction;
  open: number | null;
  prev_close: number | null;
  edge: number | null;
  gap_pct: number | null;
  beyond_pct: number | null;
  volume: number | null;
  volume_multiple: number | null;
  filled: boolean;
  days_since_prev: number;
  after_halt: boolean;
}

export interface ScanBreakout extends ScanBase {
  direction: Direction;
  level: number | null;
  by_pct: number | null;
  volume: number | null;
  volume_multiple: number | null;
  spans_break: boolean;
}

export interface ScanCross extends ScanBase {
  kind: "golden" | "death";
  date: string;
  sessions_ago: number;
  sma50: number | null;
  sma200: number | null;
  close_then: number | null;
  return_since_pct: number | null;
  spans_break: boolean;
}

export interface ScanRsi extends ScanBase {
  rsi: number | null;
  spans_break: boolean;
}

export interface ScanBreak extends ScanBase {
  date: string;
  move_pct: number | null;
  actions: string | null;
  note: string;
}

export interface TechScan {
  as_of: string | null;
  freshness: string;
  source: string;
  params: {
    min_gap_pct: number; min_volume_multiple: number; liquid_only: boolean; liquid_cr: number; cross_sessions: number;
    rsi_overbought: number; rsi_oversold: number; volume_window: number; halt_days: number;
  };
  reason: string | null;
  universe: { count: number; liquid: number; scanned?: number; rule: string; liquid_rule?: string };
  gaps: { rows: ScanGap[]; up?: number; down?: number };
  breakouts: { rows: ScanBreakout[] };
  crosses: { rows: ScanCross[] };
  rsi: { overbought: ScanRsi[]; oversold: ScanRsi[]; as_of: string | null; reason: string | null; source?: string };
  data_breaks: ScanBreak[];
  took_ms?: number;
}

// ----------------------------------------------------------------------------- my indicators

export interface IndicatorParamSpec {
  key: string;
  label: string;
  kind: "int" | "float";
  min: number;
  max: number;
  default: number;
}

export interface IndicatorType {
  type: string;
  label: string;
  pane: "price" | "own";
  formula_id: string;
  params: IndicatorParamSpec[];
}

export interface Indicator {
  id: number;
  name: string;
  type: string;
  params: Record<string, number>;
  label: string;
  pane: "price" | "own";
  formula_id: string;
  created_at?: string;
  updated_at?: string;
}

export interface IndicatorList {
  indicators: Indicator[];
  max: number;
  types: IndicatorType[];
}

export interface IndicatorLine {
  key: string;
  label: string;
  values: (number | null)[];
  tone?: "up" | "down";
  style?: "dotted" | "thin";
  gaps?: boolean;
}

export interface IndicatorSeries extends Indicator {
  lines: IndicatorLine[];
  guides: number[];
  reason: string | null;
}

export interface IndicatorPayload {
  t: string[];
  series: IndicatorSeries[];
  meta: { isin: string; exchange: string | null; tf: string; adjusted: boolean; freshness: string; bars?: number; source?: string; reason?: string };
}

// ----------------------------------------------------------------------------- the four-point checklist

export type CheckKey = "trend" | "volume" | "industry" | "strength";

export interface CheckResult {
  passed: boolean | null;          // null: cannot be worked out, with a reason
  value: number | null;
  reason: string | null;
}

export interface ChecklistRow {
  isin: string;
  symbol: string;
  name: string | null;
  close: number;
  traded_value_cr: number | null;
  liquid: boolean;
  group: { level: "sector" | "industry"; name: string; stage: number | null; vs_benchmark: number | null } | null;
  passed: number;
  known: number;
  checks: Record<CheckKey, CheckResult>;
}

export interface TechChecklist {
  available: boolean;
  reason?: string;
  as_of?: string;
  params: { window: number; benchmark: string; min_volume: number; liquid_cr: number };
  rows?: ChecklistRow[];
  note?: string;
  source?: string;
}
