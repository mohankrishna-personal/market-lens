import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AreaSeries, CandlestickSeries, ColorType, createChart, createSeriesMarkers, CrosshairMode, HistogramSeries, type IChartApi,
  type IPriceLine, type ISeriesApi, LineSeries, LineStyle, LineType, type MouseEventParams, PriceScaleMode, type SeriesMarker,
  type SeriesType, type Time,
} from "lightweight-charts";
import { ChevronDown, Eraser, Minus, MousePointer2, Ruler, Trash2, TrendingUp } from "lucide-react";
import { type PointerEvent as ReactPointerEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Change } from "@/components/Num";
import { EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { ShareMenu } from "@/components/ShareMenu";
import { Skeleton } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { cagr, DASH, fmtCount, fmtDate, fmtNumber, fmtPct, fmtPrice, isNum } from "@/lib/format";
import { useLocalState, useThemeVersion } from "@/lib/hooks";
import { chartSpec } from "@/lib/share/specs";
import type { CompanyHeader, PriceMarker, PriceSeries, ValuationBand, ValuationSummary } from "@/lib/types";
import { cn, cssVar } from "@/lib/utils";

type ChartType = "candles" | "line" | "area";
type Tf = "D" | "W" | "M";
type Mode = "cursor" | "measure" | "hline" | "trend";
type RangeKey = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "All";
/** The valuation multiples that can be drawn as bands on the price pane. */
export type BandKey = "pe" | "pb";

interface Prefs {
  type: ChartType;
  tf: Tf;
  log: boolean;
  adjusted: boolean;
  volume: boolean;
  delivery: boolean;
  compare: boolean;
  indicators: string[];
  bands: BandKey[];
  range: RangeKey;
}

const DEFAULT_PREFS: Prefs = {
  type: "candles", tf: "D", log: false, adjusted: true, volume: true, delivery: true, compare: false,
  indicators: ["sma50", "sma200"], bands: [], range: "1Y",
};

const RANGE_MONTHS: Record<RangeKey, number | null> = { "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60, All: null };

/** Fixed colour slot per indicator: the same indicator always wears the same colour.
 *  SMA and EMA of one length share a hue; the EMA is dashed, and the legend names both. */
interface OverlayDef {
  key: string;
  label: string;
  slot: string;
  dashed?: boolean;
  dotted?: boolean;
}
const MA_OVERLAYS: OverlayDef[] = [
  { key: "sma20", label: "SMA 20", slot: "--s3" },
  { key: "sma50", label: "SMA 50", slot: "--s4" },
  { key: "sma100", label: "SMA 100", slot: "--s5" },
  { key: "sma200", label: "SMA 200", slot: "--s7" },
  { key: "ema20", label: "EMA 20", slot: "--s3", dashed: true },
  { key: "ema50", label: "EMA 50", slot: "--s4", dashed: true },
  { key: "ema100", label: "EMA 100", slot: "--s5", dashed: true },
  { key: "ema200", label: "EMA 200", slot: "--s7", dashed: true },
  { key: "vwap", label: "VWAP (20)", slot: "--s8", dotted: true },
];
const OTHER_OVERLAYS = [
  { key: "bb", label: "Bollinger Bands (20, 2)" },
  { key: "supertrend", label: "Supertrend (10, 3)" },
];
const PANE_INDICATORS = [
  { key: "rsi", label: "RSI (14)" },
  { key: "macd", label: "MACD (12, 26, 9)" },
  { key: "atr", label: "ATR (14)" },
  { key: "adx", label: "ADX (14)" },
];
const MARKER_LETTER: Record<string, string> = { dividend: "D", split: "S", bonus: "B", bonus_non_equity: "BD", consolidation: "C", rights: "R", buyback: "BB", demerger: "DM" };

interface Level {
  id: string;
  price: number;
  adjusted: boolean;
}
interface Trend {
  id: string;
  t1: string;
  p1: number;
  t2: string;
  p2: number;
  adjusted: boolean;
}
interface Drawings {
  levels: Level[];
  trends: Trend[];
}
interface Measure {
  a: number;
  b: number;
  done: boolean;
}

function withAlpha(color: string, alpha: number): string {
  const m = /^#([0-9a-f]{6})$/i.exec(color.trim());
  if (!m) return color;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${alpha})`;
}

function palette() {
  return {
    surface: cssVar("--surface"), text: cssVar("--text-muted"), faint: cssVar("--text-faint"), grid: cssVar("--grid"),
    border: cssVar("--border"), borderStrong: cssVar("--border-strong"), up: cssVar("--up-fill"), down: cssVar("--down-fill"),
    accent: cssVar("--accent"), ink: cssVar("--text"),
  };
}

/** Index of the first bar dated on or after `iso` (-1 when the date is after the last bar). */
function indexAtOrAfter(t: string[], iso: string): number {
  let lo = 0;
  let hi = t.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (t[mid] < iso) lo = mid + 1;
    else hi = mid;
  }
  return lo < t.length ? lo : -1;
}

function monthsBefore(iso: string, months: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() - months);
  return d.toISOString().slice(0, 10);
}

function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000);
}

function lineData(t: string[], values: (number | null)[] | undefined, gaps = false) {
  const out: ({ time: Time; value: number } | { time: Time })[] = [];
  if (!values) return out;
  for (let i = 0; i < t.length; i++) {
    const v = values[i];
    if (isNum(v)) out.push({ time: t[i], value: v });
    else if (gaps) out.push({ time: t[i] });
  }
  return out;
}

// ---- valuation bands: a multiple's own average and standard deviations, drawn as prices

export type BandLevel = "high2" | "high1" | "mean" | "low1" | "low2";
/** One band line: its multiple and its price at every bar (null where there is nothing to draw). */
export interface BandLine {
  level: BandLevel;
  multiple: number;
  values: (number | null)[];
}
export interface BandBars {
  t: string[];
  c: (number | null)[];
}

const BAND_LEVELS: BandLevel[] = ["high2", "high1", "mean", "low1", "low2"];
const LEVEL_NAME: Record<BandLevel, string> = { high2: "+2 SD", high1: "+1 SD", mean: "Average", low1: "−1 SD", low2: "−2 SD" };
/** A month-end reading is matched to the latest bar on or before it, but never to one older than this. */
const MAX_BAR_LAG_DAYS = 10;

interface BandDef {
  key: BandKey;
  label: string;
  slot: string;
  perShare: string;
  on: string;
}
const BANDS: BandDef[] = [
  { key: "pe", label: "P/E band", slot: "--s6", perShare: "Earnings per share", on: "earnings" },
  { key: "pb", label: "P/B band", slot: "--s2", perShare: "Book value per share", on: "book value" },
];
const bandMeaning = (def: BandDef) =>
  `the price the share would trade at if valued at its own average multiple (and 1 or 2 standard deviations either side), on the ${def.on} reported by then`;

/** Index of the last bar dated on or before `iso` (-1 when the date is before the first bar). */
function indexAtOrBefore(t: string[], iso: string): number {
  let lo = 0;
  let hi = t.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (t[mid] <= iso) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

/** "2026-12-14" -> "2027-01": the calendar month after the date's own. */
function monthAfter(iso: string): string {
  const y = Number(iso.slice(0, 4));
  const m = Number(iso.slice(5, 7));
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}

/**
 * The per-share figure behind a multiple at every bar: earnings per share for P/E, book value
 * per share for P/B. Each month-end reading gives `close on that date / multiple`, using the
 * chart's own bars (the latest bar on or before the reading's date), so the figure is in the
 * same adjusted or unadjusted terms as the prices shown. It is then held flat until the next
 * reading and on to the last bar.
 *
 * Readings with no bar, a missing or non-positive close, or a non-positive multiple are skipped.
 * A reading is not carried past the end of the following calendar month: the API leaves a month
 * out when earnings or book value were not positive, and an older figure must not stand in for it.
 */
export function bandBase(points: { d: string; v: number }[], bars: BandBars): (number | null)[] {
  const { t, c } = bars;
  const base: (number | null)[] = t.map(() => null);
  if (t.length === 0) return base;
  const steps = new Map<number, { value: number; through: string }>();
  const ordered = points.filter((p) => /^\d{4}-\d{2}-\d{2}/.test(p.d)).sort((a, b) => (a.d < b.d ? -1 : a.d > b.d ? 1 : 0));
  for (const p of ordered) {
    if (!isNum(p.v) || p.v <= 0) continue;
    let i = indexAtOrBefore(t, p.d);
    while (i >= 0 && !isNum(c[i])) i--;
    if (i < 0 || daysBetween(t[i], p.d.slice(0, 10)) > MAX_BAR_LAG_DAYS) continue;
    const close = c[i];
    if (!isNum(close) || close <= 0) continue;
    steps.set(i, { value: close / p.v, through: monthAfter(p.d) });   // a later reading on the same bar replaces the earlier one
  }
  let current: { value: number; through: string } | undefined;
  for (let i = 0; i < t.length; i++) {
    current = steps.get(i) ?? current;
    if (current && t[i].slice(0, 7) <= current.through) base[i] = current.value;
  }
  return base;
}

/**
 * Price lines for a valuation band: the per-share figure at each bar (see `bandBase`) times the
 * multiple's mean and the levels 1 and 2 standard deviations either side. Levels that are missing
 * or not positive are left out; with no usable mean or no usable reading there are no lines.
 */
export function bandLines(
  points: { d: string; v: number }[], bars: BandBars, band: Pick<ValuationBand, "mean" | "low1" | "high1" | "low2" | "high2">,
): BandLine[] {
  if (!isNum(band.mean) || band.mean <= 0) return [];
  const base = bandBase(points, bars);
  if (!base.some((b) => b !== null)) return [];
  const lines: BandLine[] = [];
  for (const level of BAND_LEVELS) {
    const multiple = band[level];
    if (!isNum(multiple) || multiple <= 0) continue;
    lines.push({ level, multiple, values: base.map((b) => (b === null ? null : b * multiple)) });
  }
  return lines;
}

interface BandView {
  def: BandDef;
  band: ValuationBand | null;
  lines: BandLine[];
  base: (number | null)[];
  /** Why this band cannot be drawn for this company; null when it can. */
  reason: string | null;
}

function bandView(def: BandDef, v: ValuationSummary, bars: BandBars): BandView {
  const none = { def, band: null, lines: [], base: [] };
  if (!v.available) return { ...none, reason: v.reason ?? "No statements are loaded for this company yet." };
  const band = (v.bands ?? []).find((b) => b.key === def.key) ?? null;
  if (!band) return { ...none, reason: "This multiple is not calculated for this company." };
  if (band.reason) return { ...none, band, reason: band.reason };
  const lines = bandLines(band.points, bars, band);
  if (!lines.length) {
    const why = isNum(band.mean) && band.mean > 0 ? "None of its month-end readings falls inside the price bars shown." : "There is not enough history to form a band.";
    return { ...none, band, reason: why };
  }
  return { def, band, lines, base: bandBase(band.points, bars), reason: null };
}

const levelStyle = (level: BandLevel) => (level === "mean" ? LineStyle.Solid : level === "high1" || level === "low1" ? LineStyle.Dashed : LineStyle.Dotted);

/** "26.1×": one decimal from 10 upward, two below, so a P/B of 2.18 is not rounded to 2.2. */
function multipleText(v: number | null | undefined, like?: number | null): string {
  if (!isNum(v)) return DASH;
  const scale = isNum(like) ? like : v;
  return fmtNumber(v, Math.abs(scale) >= 10 ? 1 : 2);
}

/** Legend entry for one band: its mean and SD in multiples, with every level's price at the bar under the crosshair on hover. */
function BandLegend({ view, summary, idx, date }: { view: BandView; summary: ValuationSummary; idx: number; date: string }) {
  const { def, band, lines } = view;
  if (!band) return null;
  const color = cssVar(def.slot);
  const sd = isNum(band.sd) ? band.sd : isNum(band.high1) && isNum(band.mean) ? band.high1 - band.mean : null;
  const basisWord = summary.basis === "S" ? "standalone" : "consolidated";
  const base = view.base[idx];
  return (
    <Tip
      className="max-w-[380px]"
      content={
        <div className="space-y-1.5">
          <div className="font-semibold">{def.label} · {basisWord} figures</div>
          <div className="text-muted">{bandMeaning(def).replace(/^the/, "The")}.</div>
          <div className="grid grid-cols-[auto_auto_auto] items-center gap-x-3 border-t border-line pt-1.5">
            <span className="text-faint">Line</span>
            <span className="text-right text-faint">Multiple</span>
            <span className="text-right text-faint">Price on {date}</span>
            {lines.map((l) => (
              <div key={l.level} className="contents">
                <span className="inline-flex items-center gap-1.5">
                  <Swatch color={color} dashed={levelStyle(l.level) === LineStyle.Dashed} dotted={levelStyle(l.level) === LineStyle.Dotted} />
                  {LEVEL_NAME[l.level]}
                </span>
                <span className="num text-right">{multipleText(l.multiple, band.mean)}×</span>
                <span className="num text-right">{fmtPrice(l.values[idx])}</span>
              </div>
            ))}
          </div>
          <div className="text-faint">
            {isNum(base)
              ? `${def.perShare} behind these prices on ${date}: ${fmtPrice(base)} (the close at that month's reading divided by its multiple).`
              : `No band on ${date}: there is no reading of the multiple for that month.`}
          </div>
          <div className="border-t border-line pt-1.5 text-faint">{band.count} month-end readings. {summary.band_note}</div>
        </div>
      }
    >
      <span tabIndex={0} className="inline-flex cursor-help items-center gap-1 whitespace-nowrap rounded-sm">
        <Swatch color={color} />
        <span className="text-muted">{def.label}:</span>
        <span className="num text-ink">mean {multipleText(band.mean)}×, ±1 SD {multipleText(sd, band.mean)}</span>
        <span className="rounded bg-surface-3 px-1 py-px text-[10px] font-semibold text-muted" aria-hidden>{summary.basis === "S" ? "S" : "C"}</span>
        <span className="sr-only">({basisWord})</span>
      </span>
    </Tip>
  );
}

function Toggle({ on, onClick, children, title, disabled }: { on: boolean; onClick: () => void; children: ReactNode; title?: string; disabled?: boolean }) {
  return (
    <Button variant={on ? "soft" : "outline"} size="sm" aria-pressed={on} onClick={onClick} title={title} disabled={disabled} className="h-6 px-2 text-[11.5px]">
      {children}
    </Button>
  );
}

function Swatch({ color, dashed, dotted }: { color: string; dashed?: boolean; dotted?: boolean }) {
  return (
    <span
      aria-hidden
      className="inline-block w-3.5 shrink-0 border-t-2"
      style={{ borderColor: color, borderTopStyle: dotted ? "dotted" : dashed ? "dashed" : "solid" }}
    />
  );
}

function LegendItem({ label, value, color, dashed, dotted }: { label: string; value: string; color?: string; dashed?: boolean; dotted?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      {color ? <Swatch color={color} dashed={dashed} dotted={dotted} /> : null}
      <span className="text-muted">{label}</span>
      <span className="num text-ink">{value}</span>
    </span>
  );
}

const num2 = (v: number | null | undefined) => (isNum(v) ? fmtNumber(v, 2) : DASH);

/**
 * Price chart (TradingView Lightweight Charts). Candles, line or area; daily, weekly or monthly;
 * volume and delivery-% panes; indicators computed by the backend; index comparison on one
 * percentage axis; event markers; return-from-here, a measure tool and simple drawings.
 * P/E and P/B bands are drawn from the company's valuation history, fetched only when one is on.
 * `minimal` renders a compact one-year area chart with no controls (and no bands).
 */
export function PriceChart({ id, isin, minimal = false, height }: { id: string; isin: string; minimal?: boolean; height?: number }) {
  const themeVersion = useThemeVersion();
  const qc = useQueryClient();
  const [stored, setStored] = useLocalState<Prefs>("ml.chart.prefs", DEFAULT_PREFS);
  const prefs = useMemo<Prefs>(
    () => (minimal
      ? { ...DEFAULT_PREFS, type: "area", volume: false, delivery: false, indicators: [], bands: [], range: "1Y" }
      : {
        ...DEFAULT_PREFS, ...stored,
        indicators: Array.isArray(stored.indicators) ? stored.indicators : DEFAULT_PREFS.indicators,
        bands: Array.isArray(stored.bands) ? BANDS.map((b) => b.key).filter((k) => stored.bands.includes(k)) : DEFAULT_PREFS.bands,
      }),
    [minimal, stored],
  );
  const setPrefs = useCallback((patch: Partial<Prefs>) => setStored({ ...prefs, ...patch }), [prefs, setStored]);
  const [drawings, setDrawings] = useLocalState<Drawings>(`ml.draw.${isin}`, { levels: [], trends: [] });
  const [mode, setMode] = useState<Mode>("cursor");
  const [hover, setHover] = useState<number | null>(null);
  const [measure, setMeasure] = useState<Measure | null>(null);
  const [pendingTrend, setPendingTrend] = useState<{ t: string; p: number } | null>(null);
  const [buildVersion, setBuildVersion] = useState(0);
  const [band, setBand] = useState<{ left: number; width: number } | null>(null);
  const [rangeTick, setRangeTick] = useState(0);

  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const mainRef = useRef<ISeriesApi<SeriesType> | null>(null);
  const zoomRef = useRef<{ key: string; from: number; to: number } | null>(null);
  const modeRef = useRef<Mode>("cursor");
  const dragRef = useRef<{ start: number; moved: boolean } | null>(null);
  const measureRef = useRef<Measure | null>(null);
  const pendingTrendRef = useRef<{ t: string; p: number } | null>(null);
  const drawingsRef = useRef(drawings);
  const prefsRef = useRef(prefs);
  modeRef.current = mode;
  measureRef.current = measure;
  pendingTrendRef.current = pendingTrend;
  drawingsRef.current = drawings;
  prefsRef.current = prefs;

  const indParam = useMemo(() => [...prefs.indicators].sort().join(","), [prefs.indicators]);
  const query = useQuery({
    queryKey: ["prices", id, prefs.tf, prefs.adjusted, indParam, prefs.compare],
    queryFn: () =>
      api<PriceSeries>(
        `/api/company/${encodeURIComponent(id)}/prices${qs({ tf: prefs.tf, adjusted: prefs.adjusted, ind: indParam, benchmark: prefs.compare ? "Nifty 50" : undefined })}`,
      ),
    placeholderData: keepPreviousData,
  });
  const data = query.data;
  const n = data?.t.length ?? 0;

  // Valuation history for the P/E and P/B bands: asked for only while a band is switched on.
  const bandsOn = !minimal && prefs.bands.length > 0;
  const valuation = useQuery({
    queryKey: ["valuation", isin, "auto"],
    queryFn: () => api<ValuationSummary>(`/api/company/${encodeURIComponent(isin)}/valuation`),
    enabled: bandsOn,
  });
  const summary = valuation.data;
  const bandViews = useMemo(() => {
    const views: Partial<Record<BandKey, BandView>> = {};
    if (minimal || !summary || !data || data.t.length === 0) return views;
    for (const def of BANDS) views[def.key] = bandView(def, summary, { t: data.t, c: data.c });
    return views;
  }, [summary, data, minimal]);

  const paneKeys = useMemo(() => {
    const keys: string[] = [];
    if (prefs.volume) keys.push("volume");
    if (prefs.delivery) keys.push("delivery");
    for (const p of PANE_INDICATORS) if (prefs.indicators.includes(p.key)) keys.push(p.key);
    return keys;
  }, [prefs.volume, prefs.delivery, prefs.indicators]);
  const chartHeight = height ?? (minimal ? 170 : 400 + paneKeys.length * 92);

  const applyRange = useCallback((key: RangeKey) => {
    const chart = chartRef.current;
    const d = query.data;
    if (!chart || !d || !d.t.length) return;
    const months = RANGE_MONTHS[key];
    const count = d.t.length;
    if (months === null) {
      chart.timeScale().fitContent();
      return;
    }
    const from = Math.max(0, indexAtOrAfter(d.t, monthsBefore(d.t[count - 1], months)));
    chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: count - 1 + (minimal ? 1 : 4) });
  }, [query.data, minimal]);

  // ---- build (and rebuild) the chart whenever its structure, data or theme changes
  useEffect(() => {
    const el = containerRef.current;
    const d = data;
    if (!el || !d || d.t.length === 0) return;
    const c = palette();
    const t = d.t;
    const comparing = Boolean(prefs.compare && d.benchmark);
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: c.surface }, textColor: c.text, fontSize: 11,
        fontFamily: getComputedStyle(document.body).fontFamily, attributionLogo: true,
        panes: { separatorColor: c.border, separatorHoverColor: withAlpha(c.accent, 0.15), enableResize: !minimal },
      },
      grid: { vertLines: { color: minimal ? "transparent" : c.grid }, horzLines: { color: c.grid } },
      rightPriceScale: {
        borderColor: c.border,
        mode: comparing ? PriceScaleMode.Percentage : prefs.log ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      },
      timeScale: { borderColor: c.border, rightOffset: minimal ? 1 : 4, minBarSpacing: 0.4 },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: c.borderStrong, labelBackgroundColor: c.faint },
        horzLine: { color: c.borderStrong, labelBackgroundColor: c.faint },
      },
      localization: { locale: "en-IN", dateFormat: "dd MMM yyyy" },
      handleScroll: !minimal && modeRef.current !== "measure",
      handleScale: !minimal && modeRef.current !== "measure",
    });
    chartRef.current = chart;

    // -- price pane
    let main: ISeriesApi<SeriesType>;
    if (prefs.type === "candles") {
      const s = chart.addSeries(CandlestickSeries, {
        upColor: c.up, downColor: c.down, wickUpColor: c.up, wickDownColor: c.down, borderVisible: false, priceLineVisible: false,
      });
      const bars = [];
      for (let i = 0; i < t.length; i++) {
        const [o, h, l, cl] = [d.o[i], d.h[i], d.l[i], d.c[i]];
        if (isNum(o) && isNum(h) && isNum(l) && isNum(cl)) bars.push({ time: t[i] as Time, open: o, high: h, low: l, close: cl });
      }
      s.setData(bars);
      main = s;
    } else if (prefs.type === "area") {
      const s = chart.addSeries(AreaSeries, {
        lineColor: cssVar("--s1"), lineWidth: 2, topColor: withAlpha(cssVar("--s1"), 0.22), bottomColor: withAlpha(cssVar("--s1"), 0.02),
        priceLineVisible: false,
      });
      s.setData(lineData(t, d.c));
      main = s;
    } else {
      const s = chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false });
      s.setData(lineData(t, d.c));
      main = s;
    }
    mainRef.current = main;

    const quiet = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;
    for (const o of MA_OVERLAYS) {
      if (!d.ind[o.key]) continue;
      const s = chart.addSeries(LineSeries, {
        ...quiet, color: cssVar(o.slot), lineWidth: 1,
        lineStyle: o.dotted ? LineStyle.Dotted : o.dashed ? LineStyle.Dashed : LineStyle.Solid,
      });
      s.setData(lineData(t, d.ind[o.key]));
    }
    if (d.ind.bb_upper) {
      for (const key of ["bb_upper", "bb_mid", "bb_lower"]) {
        const s = chart.addSeries(LineSeries, { ...quiet, color: c.faint, lineWidth: 1, lineStyle: key === "bb_mid" ? LineStyle.Dotted : LineStyle.Solid });
        s.setData(lineData(t, d.ind[key]));
      }
    }
    if (d.ind.supertrend && d.ind.supertrend_dir) {
      const dir = d.ind.supertrend_dir;
      const upPart = d.ind.supertrend.map((v, i) => (dir[i] === 1 ? v : null));
      const downPart = d.ind.supertrend.map((v, i) => (dir[i] === -1 ? v : null));
      chart.addSeries(LineSeries, { ...quiet, color: c.up, lineWidth: 2 }).setData(lineData(t, upPart, true));
      chart.addSeries(LineSeries, { ...quiet, color: c.down, lineWidth: 2 }).setData(lineData(t, downPart, true));
    }
    if (comparing && d.benchmark) {
      const s = chart.addSeries(LineSeries, { ...quiet, color: cssVar("--s2"), lineWidth: 2, lastValueVisible: true, title: d.benchmark.name });
      s.setData(lineData(t, d.benchmark.c));
    }

    // -- event markers (ex-dates). Mapped to the bar that contains the date.
    if (!minimal && d.markers.length) {
      const byBar = new Map<number, PriceMarker[]>();
      for (const m of d.markers) {
        const i = indexAtOrAfter(t, m.date);
        if (i < 0 || (i === 0 && m.date < t[0])) continue;
        byBar.set(i, [...(byBar.get(i) ?? []), m]);
      }
      const markers: SeriesMarker<Time>[] = [...byBar.entries()].sort((a, b) => a[0] - b[0]).map(([i, ms]) => {
        const adjusts = ms.some((m) => m.adjusts_price);
        return {
          time: t[i] as Time, position: adjusts ? "aboveBar" : "belowBar", shape: adjusts ? "square" : "circle",
          color: adjusts ? c.accent : c.faint, text: [...new Set(ms.map((m) => MARKER_LETTER[m.type] ?? "E"))].join(" "), size: 0.8,
        };
      });
      createSeriesMarkers(main, markers);
    }

    // -- lower panes (each has its own scale; nothing shares the price axis)
    let pane = 1;
    if (prefs.volume) {
      const s = chart.addSeries(HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false, title: "Volume",
        priceFormat: { type: "custom", minMove: 1, formatter: (v: number) => fmtCount(v) },
      }, pane++);
      const rows = [];
      for (let i = 0; i < t.length; i++) {
        const v = d.v[i];
        if (!isNum(v)) continue;
        const up = isNum(d.c[i]) && isNum(d.o[i]) ? (d.c[i] as number) >= (d.o[i] as number) : true;
        rows.push({ time: t[i] as Time, value: v, color: withAlpha(up ? c.up : c.down, 0.55) });
      }
      s.setData(rows);
    }
    if (prefs.delivery) {
      const s = chart.addSeries(HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false, title: "Delivery %", color: withAlpha(cssVar("--s1"), 0.6),
        priceFormat: { type: "custom", minMove: 0.01, formatter: (v: number) => `${fmtNumber(v, 0)}%` },
        autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
      }, pane++);
      s.setData(lineData(t, d.dp) as { time: Time; value: number }[]);
    }
    const oscFormat = { type: "custom" as const, minMove: 0.01, formatter: (v: number) => fmtNumber(v, 2) };
    if (d.ind.rsi) {
      const s = chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false, title: "RSI", priceFormat: oscFormat }, pane++);
      s.setData(lineData(t, d.ind.rsi));
      for (const level of [30, 70]) s.createPriceLine({ price: level, color: c.faint, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
    }
    if (d.ind.macd) {
      const p = pane++;
      const hist = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false, priceFormat: oscFormat }, p);
      hist.setData(lineData(t, d.ind.macd_hist).map((r) => ("value" in r ? { ...r, color: withAlpha(r.value >= 0 ? c.up : c.down, 0.5) } : r)));
      chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false, title: "MACD", priceFormat: oscFormat }, p).setData(lineData(t, d.ind.macd));
      chart.addSeries(LineSeries, { color: cssVar("--s2"), lineWidth: 2, priceLineVisible: false, title: "Signal", priceFormat: oscFormat }, p).setData(lineData(t, d.ind.macd_signal));
    }
    if (d.ind.atr) {
      chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false, title: "ATR", priceFormat: oscFormat }, pane++).setData(lineData(t, d.ind.atr));
    }
    if (d.ind.adx) {
      const p = pane++;
      const s = chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false, title: "ADX", priceFormat: oscFormat }, p);
      s.setData(lineData(t, d.ind.adx));
      s.createPriceLine({ price: 25, color: c.faint, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
      chart.addSeries(LineSeries, { color: c.up, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: "+DI", priceFormat: oscFormat }, p).setData(lineData(t, d.ind.plus_di));
      chart.addSeries(LineSeries, { color: c.down, lineWidth: 1, priceLineVisible: false, lastValueVisible: false, title: "−DI", priceFormat: oscFormat }, p).setData(lineData(t, d.ind.minus_di));
    }
    chart.panes().forEach((p, i) => p.setStretchFactor(i === 0 ? 5 : 1.15));

    // -- restore the zoom when only options changed; otherwise apply the chosen range
    const zoomKey = `${d.meta.tf}|${t.length}|${t[0]}`;
    if (zoomRef.current && zoomRef.current.key === zoomKey) {
      chart.timeScale().setVisibleLogicalRange({ from: zoomRef.current.from, to: zoomRef.current.to });
    } else {
      const months = RANGE_MONTHS[prefsRef.current.range];
      if (months === null) chart.timeScale().fitContent();
      else {
        const from = Math.max(0, indexAtOrAfter(t, monthsBefore(t[t.length - 1], months)));
        chart.timeScale().setVisibleLogicalRange({ from: from - 0.5, to: t.length - 1 + (minimal ? 1 : 4) });
      }
    }
    let frame = 0;
    const onRange = (r: { from: number; to: number } | null) => {
      if (r) zoomRef.current = { key: zoomKey, from: r.from, to: r.to };
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setRangeTick((x) => x + 1));
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);

    const onMove = (p: MouseEventParams<Time>) => {
      if (p.logical === undefined || !p.point || p.point.x < 0 || p.point.y < 0) {
        setHover(null);
        return;
      }
      const i = Math.round(p.logical as number);
      setHover(i >= 0 && i < t.length ? i : null);
    };
    chart.subscribeCrosshairMove(onMove);

    const onClick = (p: MouseEventParams<Time>) => {
      const m = modeRef.current;
      if (minimal || (m !== "hline" && m !== "trend") || !p.point || p.logical === undefined) return;
      if ((p.paneIndex ?? 0) !== 0) return;
      const i = Math.min(t.length - 1, Math.max(0, Math.round(p.logical as number)));
      const price = main.coordinateToPrice(p.point.y);
      if (price === null || !Number.isFinite(price)) return;
      const adjusted = prefsRef.current.adjusted;
      const current = drawingsRef.current;
      const uid = `${Date.now().toString(36)}${Math.round(Math.random() * 1e6).toString(36)}`;
      if (m === "hline") {
        setDrawings({ ...current, levels: [...current.levels, { id: uid, price: Math.round(price * 100) / 100, adjusted }] });
        setMode("cursor");
        return;
      }
      const first = pendingTrendRef.current;
      if (!first) {
        setPendingTrend({ t: t[i], p: price });
        return;
      }
      if (first.t !== t[i]) {
        const [a, b] = first.t < t[i] ? [first, { t: t[i], p: price }] : [{ t: t[i], p: price }, first];
        setDrawings({ ...current, trends: [...current.trends, { id: uid, t1: a.t, p1: a.p, t2: b.t, p2: b.p, adjusted }] });
      }
      setPendingTrend(null);
      setMode("cursor");
    };
    chart.subscribeClick(onClick);
    setBuildVersion((v) => v + 1);

    return () => {
      cancelAnimationFrame(frame);
      chart.remove();
      if (chartRef.current === chart) {
        chartRef.current = null;
        mainRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, prefs.type, prefs.log, prefs.volume, prefs.delivery, prefs.compare, themeVersion, minimal]);

  // ---- interaction mode: measuring freezes panning so a drag selects a span
  useEffect(() => {
    chartRef.current?.applyOptions({ handleScroll: !minimal && mode !== "measure", handleScale: !minimal && mode !== "measure" });
    if (mode !== "trend") setPendingTrend(null);
  }, [mode, minimal, buildVersion]);

  // ---- drawings: horizontal levels and two-point trendlines, saved per company
  const comparing = Boolean(prefs.compare && data?.benchmark);
  useEffect(() => {
    const chart = chartRef.current;
    const main = mainRef.current;
    if (!chart || !main || minimal || !data) return;
    const accent = cssVar("--accent");
    const lines: IPriceLine[] = [];
    const series: ISeriesApi<"Line">[] = [];
    for (const lv of drawings.levels) {
      if (lv.adjusted !== prefs.adjusted) continue;
      lines.push(main.createPriceLine({ price: lv.price, color: accent, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: "" }));
    }
    if (!comparing) {
      for (const tr of drawings.trends) {
        if (tr.adjusted !== prefs.adjusted) continue;
        const i1 = indexAtOrAfter(data.t, tr.t1);
        const i2 = indexAtOrAfter(data.t, tr.t2);
        if (i1 < 0 || i2 < 0 || i1 === i2) continue;
        const s = chart.addSeries(LineSeries, {
          color: accent, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
          autoscaleInfoProvider: () => null,
        });
        s.setData([{ time: data.t[i1] as Time, value: tr.p1 }, { time: data.t[i2] as Time, value: tr.p2 }]);
        series.push(s);
      }
    }
    return () => {
      if (chartRef.current !== chart) return;      // the chart was rebuilt: everything is already gone
      try {
        lines.forEach((l) => main.removePriceLine(l));
        series.forEach((s) => chart.removeSeries(s));
      } catch {
        /* already removed */
      }
    };
  }, [drawings, buildVersion, prefs.adjusted, comparing, minimal, data]);

  // ---- valuation bands: five thin step lines per band on the price pane (not while the axis shows percent change)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || minimal || comparing || !data) return;
    const series: ISeriesApi<"Line">[] = [];
    for (const def of BANDS) {
      const view = bandViews[def.key];
      if (!prefs.bands.includes(def.key) || !view || view.reason) continue;
      const color = cssVar(def.slot);
      for (const line of view.lines) {
        const s = chart.addSeries(LineSeries, {
          color, lineWidth: 1, lineStyle: levelStyle(line.level), lineType: LineType.WithSteps,
          priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
        });
        s.setData(lineData(data.t, line.values, true));
        series.push(s);
      }
    }
    return () => {
      if (chartRef.current !== chart) return;      // the chart was rebuilt: everything is already gone
      try {
        series.forEach((s) => chart.removeSeries(s));
      } catch {
        /* already removed */
      }
    };
  }, [bandViews, prefs.bands, buildVersion, comparing, minimal, data, themeVersion]);

  // ---- measure band position (recomputed on zoom/scroll)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !data || !measure) {
      setBand(null);
      return;
    }
    const a = Math.min(measure.a, measure.b);
    const b = Math.max(measure.a, measure.b);
    const xa = chart.timeScale().timeToCoordinate(data.t[a] as Time);
    const xb = chart.timeScale().timeToCoordinate(data.t[b] as Time);
    if (xa === null || xb === null) {
      setBand(null);
      return;
    }
    setBand({ left: Math.min(xa, xb), width: Math.max(2, Math.abs(xb - xa)) });
  }, [measure, rangeTick, buildVersion, data]);

  const xToIndex = (clientX: number): number | null => {
    const chart = chartRef.current;
    const el = containerRef.current;
    if (!chart || !el || !n) return null;
    const logical = chart.timeScale().coordinateToLogical(clientX - el.getBoundingClientRect().left);
    if (logical === null) return null;
    return Math.min(n - 1, Math.max(0, Math.round(logical as number)));
  };
  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (minimal || !(mode === "measure" || e.shiftKey)) return;
    const i = xToIndex(e.clientX);
    if (i === null) return;
    if (e.shiftKey && mode !== "measure") chartRef.current?.applyOptions({ handleScroll: false, handleScale: false });
    const prev = measureRef.current;
    if (prev && !prev.done && prev.a === prev.b && prev.a !== i) {
      setMeasure({ a: prev.a, b: i, done: true });       // second click completes the span
      return;
    }
    dragRef.current = { start: i, moved: false };
    setMeasure({ a: i, b: i, done: false });
  };
  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!dragRef.current) return;
    const i = xToIndex(e.clientX);
    if (i === null) return;
    if (i !== dragRef.current.start) dragRef.current.moved = true;
    setMeasure({ a: dragRef.current.start, b: i, done: false });
  };
  const onPointerUp = () => {
    if (!dragRef.current) return;
    const moved = dragRef.current.moved;
    dragRef.current = null;
    if (mode !== "measure") chartRef.current?.applyOptions({ handleScroll: !minimal, handleScale: !minimal });
    setMeasure((m) => (m ? { ...m, done: moved } : m));
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMode("cursor");
        setMeasure(null);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => setMeasure(null), [prefs.tf, prefs.adjusted, id]);

  // ---- states
  if (query.isLoading) return <div style={{ height: chartHeight }}><Skeleton className="h-full w-full" /></div>;
  if (query.error) return <ErrorState error={query.error} retry={() => query.refetch()} />;
  if (!data || n === 0) {
    return <EmptyState title="No price history yet">{data?.meta.reason ?? "No bars are loaded for this security."}</EmptyState>;
  }

  const idx = hover !== null && hover < n ? hover : n - 1;
  const close = data.c[idx];
  const prevClose = idx > 0 ? data.c[idx - 1] : null;
  const dayChange = isNum(close) && isNum(prevClose) && prevClose !== 0 ? (close / prevClose - 1) * 100 : null;
  const latest = data.c[n - 1];
  const fromHere = idx < n - 1 && isNum(close) && isNum(latest) && close !== 0 ? (latest / close - 1) * 100 : null;
  const barEvents = data.markers.filter((m) => indexAtOrAfter(data.t, m.date) === idx && m.date >= data.t[0]);
  const unitWord = prefs.tf === "D" ? "sessions" : prefs.tf === "W" ? "weeks" : "months";

  let measureView: ReactNode = null;
  if (measure) {
    const a = Math.min(measure.a, measure.b);
    const b = Math.max(measure.a, measure.b);
    const pa = data.c[a];
    const pb = data.c[b];
    if (a === b) {
      measureView = <span className="text-muted">Measure: start {fmtDate(data.t[a])}. Click another bar or drag to it.</span>;
    } else if (isNum(pa) && isNum(pb) && pa > 0) {
      const total = (pb / pa - 1) * 100;
      const days = daysBetween(data.t[a], data.t[b]);
      const growth = cagr(pa, pb, days);
      measureView = (
        <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-0.5">
          <span className="text-muted">{fmtDate(data.t[a])} → {fmtDate(data.t[b])}</span>
          <span className="num">{fmtPrice(pa)} → {fmtPrice(pb)}</span>
          <Tip content="Total return = end close / start close − 1. Price return only; dividends are not included.">
            <span className="inline-flex items-center gap-1">Return <Change v={total} /></span>
          </Tip>
          <Tip content={growth === null ? "CAGR is shown only when the span is at least one year." : "CAGR = (end / start)^(365.25 / days) − 1."}>
            <span className="inline-flex items-center gap-1">CAGR {growth === null ? <span className="num dash">{DASH}</span> : <Change v={growth} />}</span>
          </Tip>
          <span className="num text-muted">{b - a} {unitWord} · {days} days</span>
        </span>
      );
    }
  }

  const legendColor = (slot: string) => cssVar(slot);

  if (minimal) {
    return (
      <div>
        <div className="mb-1 flex min-h-[18px] flex-wrap items-center gap-x-3 text-[11.5px]">
          <LegendItem label={fmtDate(data.t[idx])} value={fmtPrice(close)} />
          {fromHere !== null ? <span className="inline-flex items-center gap-1 text-muted">from here to latest <Change v={fromHere} /></span> : null}
        </div>
        <div ref={containerRef} style={{ height: chartHeight }} role="img" aria-label="One-year price chart, adjusted close" />
        <div className="mt-1 text-[10.5px] text-faint">Adjusted close, 1 year · {data.meta.source} · end-of-day</div>
      </div>
    );
  }

  /** The chart exactly as it is on screen (zoom, indicators, drawings), framed with what it shows and where the prices come from. */
  const shareSpec = async () => {
    const chart = chartRef.current;
    const el = containerRef.current;
    if (!chart || !el) throw new Error("The chart is not on screen yet.");
    const shot = chart.takeScreenshot();
    let company: CompanyHeader | null = null;
    try {
      company = await qc.fetchQuery({ queryKey: ["company", isin], staleTime: 60_000, queryFn: () => api<CompanyHeader>(`/api/company/${encodeURIComponent(isin)}`) });
    } catch {
      company = null;      // the picture is still honest without the name: it carries the ISIN
    }
    const range = chart.timeScale().getVisibleLogicalRange();
    const from = range ? Math.min(n - 1, Math.max(0, Math.ceil(range.from))) : 0;
    const to = range ? Math.min(n - 1, Math.max(0, Math.floor(range.to))) : n - 1;
    const tfWord = prefs.tf === "D" ? "Daily" : prefs.tf === "W" ? "Weekly" : "Monthly";
    const typeWord = prefs.type === "candles" ? "candles" : prefs.type === "line" ? "line" : "area";
    const shownIndicators = [
      ...[...MA_OVERLAYS, ...OTHER_OVERLAYS, ...PANE_INDICATORS].filter((o) => prefs.indicators.includes(o.key)).map((o) => o.label),
      ...drawnBands.map((b) => b.label),
      prefs.volume ? "Volume" : null, prefs.delivery ? "Delivery %" : null, comparing ? "compared with the Nifty 50 (percent change)" : null,
    ].filter(Boolean);
    const symbol = company ? company.nse_symbol ?? company.bse_symbol ?? company.bse_code ?? isin : isin;
    return chartSpec({ source: shot, width: el.clientWidth, height: el.clientHeight }, {
      title: `${company?.name ?? isin}: ${tfWord.toLowerCase()} price chart`,
      subtitle: [
        `${symbol}  ·  ${tfWord} ${typeWord}  ·  ${fmtDate(data.t[from])} to ${fmtDate(data.t[to])}`,
        `${shownIndicators.length ? `Showing ${shownIndicators.join(", ")}` : "No indicators"}  ·  ${prefs.adjusted ? "adjusted for splits and bonuses" : "prices as published, not adjusted for splits and bonuses"}${prefs.log && !comparing ? "  ·  log scale" : ""}`,
      ].join("\n"),
      legend: [
        ...(comparing && data.benchmark ? [{ label: symbol, color: cssVar("--s1") }, { label: data.benchmark.name, color: cssVar("--s2") }] : []),
        ...MA_OVERLAYS.filter((o) => data.ind[o.key]).map((o) => ({ label: o.label, color: cssVar(o.slot), dashed: o.dashed || o.dotted })),
      ],
      caption: `${data.meta.note ?? ""} Indicators are calculated by Market Lens on these bars. Charting library: TradingView Lightweight Charts.`.trim(),
      source: `${data.meta.source ?? "exchange end-of-day files"} (end of day)`,
      asOf: fmtDate(data.t[n - 1]),
    });
  };

  const toggleIndicator = (key: string, on: boolean) =>
    setPrefs({ indicators: on ? [...new Set([...prefs.indicators, key])] : prefs.indicators.filter((k) => k !== key) });
  const toggleBand = (key: BandKey, on: boolean) =>
    setPrefs({ bands: BANDS.map((b) => b.key).filter((k) => (k === key ? on : prefs.bands.includes(k))) });
  const activeBands = BANDS.filter((b) => prefs.bands.includes(b.key));
  const drawnBands = comparing ? [] : activeBands.filter((b) => bandViews[b.key]?.reason === null);
  const overlayCount = prefs.indicators.length + prefs.bands.length;
  const hiddenDrawings = drawings.levels.filter((l) => l.adjusted !== prefs.adjusted).length + drawings.trends.filter((x) => x.adjusted !== prefs.adjusted).length;
  const drawingCount = drawings.levels.length + drawings.trends.length;

  return (
    <div className="space-y-2">
      {/* controls: one row of display options, one row of tools */}
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Chart type" value={prefs.type} onChange={(v) => setPrefs({ type: v })}
          options={[{ value: "candles", label: "Candles" }, { value: "line", label: "Line" }, { value: "area", label: "Area" }]} />
        <Segmented label="Timeframe" value={prefs.tf as Tf | "I"} onChange={(v) => { if (v !== "I") setPrefs({ tf: v }); }}
          options={[
            { value: "D", label: "Daily" }, { value: "W", label: "Weekly" }, { value: "M", label: "Monthly" },
            { value: "I", label: "Intraday", disabled: true, title: "Intraday bars need a licensed or broker data feed. None is configured." },
          ]} />
        <Segmented label="Range" value={prefs.range} onChange={(v) => { zoomRef.current = null; setPrefs({ range: v }); applyRange(v); }}
          options={(Object.keys(RANGE_MONTHS) as RangeKey[]).map((k) => ({ value: k, label: k }))} />
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          <Toggle on={prefs.log} disabled={comparing} onClick={() => setPrefs({ log: !prefs.log })}
            title={comparing ? "Not used while comparing: the axis shows percent change" : "Logarithmic price scale: equal distances are equal percentage moves"}>Log</Toggle>
          <Toggle on={prefs.adjusted} onClick={() => setPrefs({ adjusted: !prefs.adjusted })}
            title="Adjusted: earlier prices are restated for splits and bonuses. Off: prices exactly as the exchange published them.">Adjusted</Toggle>
          <Toggle on={prefs.volume} onClick={() => setPrefs({ volume: !prefs.volume })} title="Volume pane">Volume</Toggle>
          <Toggle on={prefs.delivery} onClick={() => setPrefs({ delivery: !prefs.delivery })} title="Delivery % pane">Delivery %</Toggle>
          <Toggle on={prefs.compare} onClick={() => setPrefs({ compare: !prefs.compare })}
            title="Overlay the Nifty 50. Both lines are shown as percent change from the first visible bar, on one axis.">vs Nifty 50</Toggle>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" className="h-6 px-2 text-[11.5px]">Indicators{overlayCount ? ` (${overlayCount})` : ""}<ChevronDown /></Button>
            </DropdownMenuTrigger>
            {/* Never taller than the room under the button, so the last items (the bands) can always be scrolled to. */}
            <DropdownMenuContent className="max-h-[min(70vh,var(--radix-dropdown-menu-content-available-height))] w-64">
              <DropdownMenuLabel>On the price pane</DropdownMenuLabel>
              {[...MA_OVERLAYS, ...OTHER_OVERLAYS].map((o) => (
                <DropdownMenuCheckboxItem key={o.key} checked={prefs.indicators.includes(o.key)} onCheckedChange={(on) => toggleIndicator(o.key, Boolean(on))} onSelect={(e) => e.preventDefault()}>
                  {o.label}
                </DropdownMenuCheckboxItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuLabel>In their own panes</DropdownMenuLabel>
              {PANE_INDICATORS.map((o) => (
                <DropdownMenuCheckboxItem key={o.key} checked={prefs.indicators.includes(o.key)} onCheckedChange={(on) => toggleIndicator(o.key, Boolean(on))} onSelect={(e) => e.preventDefault()}>
                  {o.label}
                </DropdownMenuCheckboxItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuLabel>Valuation bands</DropdownMenuLabel>
              {BANDS.map((b) => {
                const on = prefs.bands.includes(b.key);
                const reason = bandViews[b.key]?.reason ?? null;
                const hint = reason !== null ? `Not available: ${reason}`
                  : comparing ? "Hidden while comparing with the index: the axis shows percent change."
                  : on && valuation.isLoading ? "Loading the valuation history…"
                  : on && valuation.isError ? "The valuation history could not be loaded."
                  : `Price at the share's own average ${b.key === "pe" ? "P/E" : "P/B"}, with 1 and 2 SD either side.`;
                return (
                  <DropdownMenuCheckboxItem key={b.key} checked={on} disabled={reason !== null} onCheckedChange={(v) => toggleBand(b.key, Boolean(v))}
                    onSelect={(e) => e.preventDefault()} className="items-start data-[disabled]:opacity-100">
                    <span className="min-w-0">
                      <span className={cn("block", reason !== null && "text-faint")}>{b.label}</span>
                      <span className="block whitespace-normal text-[11px] leading-snug text-muted">{hint}</span>
                    </span>
                  </DropdownMenuCheckboxItem>
                );
              })}
              {overlayCount ? (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onSelect={() => setPrefs({ indicators: [], bands: [] })}>
                    <Eraser className="size-3.5" />{prefs.bands.length ? "Clear all indicators and bands" : "Clear all indicators"}
                  </DropdownMenuItem>
                </>
              ) : null}
            </DropdownMenuContent>
          </DropdownMenu>
          <ShareMenu size="sm" className="h-6 px-2 text-[11.5px]" what="this chart, as it is on screen," spec={shareSpec} filename={`${isin}_chart_${prefs.tf}`} />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div role="radiogroup" aria-label="Chart tool" className="inline-flex rounded-md border border-line-strong bg-surface-2 p-0.5">
          {([
            { v: "cursor", label: "Cursor", icon: <MousePointer2 />, title: "Pan and zoom. Hover a bar for its values and the return from there to the latest close." },
            { v: "measure", label: "Measure", icon: <Ruler />, title: "Drag between two dates (or click two bars) to see total return and CAGR. Shift+drag works in any mode." },
            { v: "hline", label: "Level", icon: <Minus />, title: comparing ? "Drawing is off while comparing with the index" : "Click the price pane to add a horizontal level" },
            { v: "trend", label: "Trendline", icon: <TrendingUp />, title: comparing ? "Drawing is off while comparing with the index" : "Click two points on the price pane to draw a trendline" },
          ] as { v: Mode; label: string; icon: ReactNode; title: string }[]).map((o) => (
            <button
              key={o.v}
              type="button"
              role="radio"
              aria-checked={mode === o.v}
              title={o.title}
              disabled={comparing && (o.v === "hline" || o.v === "trend")}
              onClick={() => setMode(o.v)}
              className={cn(
                "flex h-6 items-center gap-1 rounded px-2 text-[11.5px] font-medium transition-colors disabled:opacity-40 [&_svg]:size-3.5",
                mode === o.v ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink",
              )}
            >
              {o.icon}
              {o.label}
            </button>
          ))}
        </div>
        <Popover>
          <PopoverTrigger asChild>
            <Button size="sm" className="h-6 px-2 text-[11.5px]" disabled={drawingCount === 0}>Drawings{drawingCount ? ` (${drawingCount})` : ""}<ChevronDown /></Button>
          </PopoverTrigger>
          <PopoverContent className="w-72 text-[12px]">
            <div className="mb-1.5 font-semibold">Saved for this company</div>
            <ul className="max-h-56 space-y-1 overflow-auto">
              {drawings.levels.map((l) => (
                <li key={l.id} className="flex items-center justify-between gap-2">
                  <span>Level at <span className="num">{fmtPrice(l.price)}</span>{l.adjusted ? "" : " (unadjusted)"}</span>
                  <button type="button" aria-label="Remove level" className="rounded p-1 text-muted hover:bg-surface-2 hover:text-down"
                    onClick={() => setDrawings({ ...drawings, levels: drawings.levels.filter((x) => x.id !== l.id) })}><Trash2 className="size-3.5" /></button>
                </li>
              ))}
              {drawings.trends.map((tr) => (
                <li key={tr.id} className="flex items-center justify-between gap-2">
                  <span>Trendline {fmtDate(tr.t1)} → {fmtDate(tr.t2)}{tr.adjusted ? "" : " (unadjusted)"}</span>
                  <button type="button" aria-label="Remove trendline" className="rounded p-1 text-muted hover:bg-surface-2 hover:text-down"
                    onClick={() => setDrawings({ ...drawings, trends: drawings.trends.filter((x) => x.id !== tr.id) })}><Trash2 className="size-3.5" /></button>
                </li>
              ))}
            </ul>
            {hiddenDrawings ? <div className="mt-1.5 text-faint">{hiddenDrawings} drawn on {prefs.adjusted ? "unadjusted" : "adjusted"} prices are hidden in this view.</div> : null}
            {comparing && drawings.trends.length ? <div className="mt-1.5 text-faint">Trendlines are hidden while comparing with the index.</div> : null}
            <Button variant="danger" size="sm" className="mt-2" onClick={() => setDrawings({ levels: [], trends: [] })}>Remove all</Button>
          </PopoverContent>
        </Popover>
        {mode === "hline" ? <span className="text-[11.5px] text-accent">Click the price pane to place a level. Esc to cancel.</span> : null}
        {mode === "trend" ? <span className="text-[11.5px] text-accent">{pendingTrend ? "Now click the second point." : "Click the first point on the price pane."} Esc to cancel.</span> : null}
        {mode === "measure" && !measure ? <span className="text-[11.5px] text-accent">Drag across the chart, or click a start bar and then an end bar.</span> : null}
        {measureView ? (
          <div className="flex min-w-0 flex-1 items-center gap-2 rounded-md bg-accent-soft px-2 py-1 text-[11.5px] text-ink">
            <Ruler className="size-3.5 shrink-0 text-accent" />
            <div className="min-w-0 flex-1">{measureView}</div>
            <button type="button" className="shrink-0 rounded px-1 text-muted hover:text-ink" onClick={() => setMeasure(null)}>Clear</button>
          </div>
        ) : null}
      </div>

      {/* legend: values at the crosshair (latest bar when not hovering) */}
      <div className="flex min-h-[36px] flex-wrap content-start items-center gap-x-3.5 gap-y-0.5 text-[11.5px]" aria-live="off">
        <span className="font-semibold text-ink">{fmtDate(data.t[idx])}{hover === null ? " (latest)" : ""}</span>
        {prefs.type === "candles" ? (
          <>
            <LegendItem label="O" value={num2(data.o[idx])} />
            <LegendItem label="H" value={num2(data.h[idx])} />
            <LegendItem label="L" value={num2(data.l[idx])} />
            <LegendItem label="C" value={num2(close)} />
          </>
        ) : (
          <LegendItem label="Close" value={num2(close)} color={legendColor("--s1")} />
        )}
        <Change v={dayChange} />
        <LegendItem label="Vol" value={fmtCount(data.v[idx])} />
        <LegendItem label="Deliv" value={isNum(data.dp[idx]) ? fmtPct(data.dp[idx], 1) : DASH} />
        {fromHere !== null ? (
          <Tip content="Price change from this bar's close to the latest close (price return, adjusted for splits and bonuses when Adjusted is on).">
            <span className="inline-flex items-center gap-1 rounded bg-surface-2 px-1.5 py-px">
              <span className="text-muted">From here to latest</span> <Change v={fromHere} />
            </span>
          </Tip>
        ) : null}
        {comparing && data.benchmark ? <LegendItem label={data.benchmark.name} value={num2(data.benchmark.c[idx])} color={legendColor("--s2")} /> : null}
        {MA_OVERLAYS.filter((o) => data.ind[o.key]).map((o) => (
          <LegendItem key={o.key} label={o.label} value={num2(data.ind[o.key][idx])} color={legendColor(o.slot)} dashed={o.dashed} dotted={o.dotted} />
        ))}
        {data.ind.bb_upper ? (
          <LegendItem label="BB" value={`${num2(data.ind.bb_lower?.[idx])} / ${num2(data.ind.bb_mid?.[idx])} / ${num2(data.ind.bb_upper[idx])}`} color={cssVar("--text-faint")} />
        ) : null}
        {data.ind.supertrend ? (
          <LegendItem label={`Supertrend ${data.ind.supertrend_dir?.[idx] === 1 ? "▲ up" : data.ind.supertrend_dir?.[idx] === -1 ? "▼ down" : ""}`}
            value={num2(data.ind.supertrend[idx])} color={data.ind.supertrend_dir?.[idx] === -1 ? cssVar("--down-fill") : cssVar("--up-fill")} />
        ) : null}
        {data.ind.rsi ? <LegendItem label="RSI" value={num2(data.ind.rsi[idx])} color={legendColor("--s1")} /> : null}
        {data.ind.macd ? (
          <>
            <LegendItem label="MACD" value={num2(data.ind.macd[idx])} color={legendColor("--s1")} />
            <LegendItem label="Signal" value={num2(data.ind.macd_signal?.[idx])} color={legendColor("--s2")} />
            <LegendItem label="Hist" value={num2(data.ind.macd_hist?.[idx])} />
          </>
        ) : null}
        {data.ind.atr ? <LegendItem label="ATR" value={num2(data.ind.atr[idx])} color={legendColor("--s1")} /> : null}
        {data.ind.adx ? (
          <>
            <LegendItem label="ADX" value={num2(data.ind.adx[idx])} color={legendColor("--s1")} />
            <LegendItem label="+DI" value={num2(data.ind.plus_di?.[idx])} color={cssVar("--up-fill")} />
            <LegendItem label="−DI" value={num2(data.ind.minus_di?.[idx])} color={cssVar("--down-fill")} />
          </>
        ) : null}
        {activeBands.map((b) => {
          const view = bandViews[b.key];
          if (comparing) return <span key={b.key} className="whitespace-nowrap text-muted">{b.label}: hidden while comparing with the index</span>;
          if (view && summary && view.reason === null) return <BandLegend key={b.key} view={view} summary={summary} idx={idx} date={fmtDate(data.t[idx])} />;
          if (view) {
            return (
              <span key={b.key} className="inline-flex items-center gap-1.5 text-muted">
                <span>{b.label}: not available for this company ({(view.reason ?? "").replace(/\.$/, "")})</span>
                <button type="button" className="rounded px-1 text-accent hover:underline" aria-label={`Turn off the ${b.label}`} onClick={() => toggleBand(b.key, false)}>Turn off</button>
              </span>
            );
          }
          if (valuation.isError) {
            return (
              <span key={b.key} className="inline-flex items-center gap-1.5 text-muted">
                <span title={valuation.error instanceof Error ? valuation.error.message : undefined}>{b.label}: the valuation history could not be loaded</span>
                <button type="button" className="rounded px-1 text-accent hover:underline" onClick={() => void valuation.refetch()}>Try again</button>
              </span>
            );
          }
          return <span key={b.key} className="whitespace-nowrap text-muted">{b.label}: loading…</span>;
        })}
        {barEvents.length ? (
          <span className="rounded bg-accent-soft px-1.5 py-px text-accent">
            Ex-date: {barEvents.map((m) => m.label).join("; ")}
          </span>
        ) : null}
      </div>

      <div
        className={cn("relative overflow-hidden rounded-lg border border-line", mode !== "cursor" && "cursor-crosshair")}
        onPointerDownCapture={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={onPointerUp}
      >
        <div ref={containerRef} style={{ height: chartHeight }} role="img"
          aria-label={`${prefs.tf === "D" ? "Daily" : prefs.tf === "W" ? "Weekly" : "Monthly"} price chart from ${fmtDate(data.t[0])} to ${fmtDate(data.t[n - 1])}`} />
        {band ? (
          <div aria-hidden className="pointer-events-none absolute top-0 z-10 border-x border-accent bg-accent/10" style={{ left: band.left, width: band.width, bottom: 26 }} />
        ) : null}
        {query.isFetching ? <div className="absolute right-2 top-2 z-10 rounded bg-surface-2 px-1.5 py-0.5 text-[10.5px] text-muted">updating…</div> : null}
      </div>

      <div className="space-y-0.5 text-[11px] leading-relaxed text-faint">
        <div>
          {data.meta.source} · end-of-day · {n.toLocaleString("en-IN")} {prefs.tf === "D" ? "sessions" : prefs.tf === "W" ? "weeks" : "months"} from {fmtDate(data.t[0])} to {fmtDate(data.t[n - 1])}.
          {" "}Markers: D dividend, S split, B bonus, C consolidation, R rights, BB buyback, DM demerger (hover a marked bar for details).
        </div>
        <div>{data.meta.note}</div>
        {prefs.delivery && data.meta.delivery_note ? <div>{data.meta.delivery_note}</div> : null}
        {comparing ? <div>Comparison: the stock and the Nifty 50 are both shown as percent change from the first visible bar, on one axis.</div> : null}
        {drawnBands.map((b) => <div key={b.key}>{b.label}: {bandMeaning(b)}.</div>)}
        {drawnBands.length && summary ? (
          <div>
            Band lines: solid is the average, dashed 1 SD either side, dotted 2 SD either side. {summary.band_note} Each level holds from one
            month-end reading to the next; a month with no reading (a loss, negative book value or no filed results) has no band.
            {prefs.tf === "W" ? " On the weekly chart a month's level starts at the last weekly bar on or before the month end." : ""}
            {" "}The bands describe where the multiple has been; they are not a forecast.
          </div>
        ) : null}
        <div>Indicators are calculated by Market Lens on these bars (formulas in the Formula catalogue). Charting library: TradingView Lightweight Charts.</div>
      </div>
    </div>
  );
}
