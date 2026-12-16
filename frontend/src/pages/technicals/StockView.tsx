import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { Num } from "@/components/Num";
import { PriceChart } from "@/components/PriceChart";
import { Card, EmptyState, ErrorState, FreshnessChip } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { fmtCount, fmtDate, fmtNumber, isNum } from "@/lib/format";
import { cn } from "@/lib/utils";
import { BreakMark, type Col, Dash, Day, DirBadge, FormulaTip, MiniTable, Multiple, Price, SignedNum, YesNo } from "./shared";
import type { BreakoutRow, CrossRow, GapRow, LevelRow, StockBreak, TechAnalysis, TechSummary } from "./types";

const LOOKBACK_LABEL: Record<string, string> = { "1y": "1 year", "2y": "2 years", "5y": "5 years", all: "All" };
const GAP_SIZES = [0.5, 1, 2, 3, 5];

/** MACD is a difference of two averages: a plain signed number, not a price. */
const signed2 = (v: number) => `${v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), 2)}`;

function Tile({ label, children, sub, tip }: { label: string; children: React.ReactNode; sub?: React.ReactNode; tip?: React.ReactNode }) {
  return (
    <div className="min-w-[150px] flex-1 rounded-lg border border-line bg-surface-2/50 px-3 py-2">
      <div className="text-[11px] font-medium text-muted">{tip ? <Tip content={tip}><span className="cursor-help underline decoration-dotted underline-offset-4">{label}</span></Tip> : label}</div>
      <div className="mt-0.5 text-[15px] font-semibold text-ink">{children}</div>
      {sub ? <div className="mt-0.5 text-[11.5px] text-muted">{sub}</div> : null}
    </div>
  );
}

function Summary({ s, asOf }: { s: TechSummary; asOf?: string }) {
  return (
    <Card title="Where the price stands" right={<span>Latest session {fmtDate(asOf)}</span>}>
      <div className="flex flex-wrap gap-2">
        <Tile label="Close" sub={<span className="flex items-center gap-1">Change <Num m={s.change_pct} signed colored title="Change on the previous session" /></span>}>
          <Num m={s.price} title="Latest close (adjusted)" />
        </Tile>
        <Tile label="Trend" sub={`Close is ${s.trend}`}>
          {s.known_count ? <span className="num">{s.above_count} of {s.known_count} above</span> : <Dash why={s.trend} />}
        </Tile>
        <Tile label="RSI (14)" sub={s.rsi_state ?? (s.rsi.reason ? `Not available: ${s.rsi.reason}` : null)}>
          <Num m={s.rsi} title="Relative strength index (14 sessions)" format={(v) => fmtNumber(v, 1)} />
        </Tile>
        <Tile label="MACD (12, 26, 9)" sub={s.macd_state ?? (s.macd.reason ? `Not available: ${s.macd.reason}` : null)}>
          <span className="flex items-baseline gap-2 text-[13px]">
            <Num m={s.macd} title="MACD line (rupees of price)" format={signed2} />
            <span className="text-[11px] font-normal text-faint">signal</span>
            <Num m={s.macd_signal} title="MACD signal line (rupees of price)" format={signed2} />
          </span>
        </Tile>
        <Tile label="Daily range (ATR 14)" sub={<span className="flex items-center gap-1">ATR % <Num m={s.atr_pct} title="ATR as % of the close" /></span>}>
          <Num m={s.atr} title="Average true range (14 sessions)" />
        </Tile>
        <Tile label="52-week high" sub={<span className="flex items-center gap-1">From the high <Num m={s.from_52w_high} signed colored title="Distance from the 52-week high" /></span>}>
          <Num m={s.high_52w} title="Highest high" />
        </Tile>
        <Tile label="52-week low" sub={<span className="flex items-center gap-1">From the low <Num m={s.from_52w_low} signed colored title="Distance from the 52-week low" /></span>}>
          <Num m={s.low_52w} title="Lowest low" />
        </Tile>
      </div>
      {s.range_sessions < 252 ? (
        <div className="mt-2 text-[11.5px] text-muted">The 52-week range covers {s.high_52w.period}.</div>
      ) : null}
      <div className="mt-3 overflow-x-auto">
        <table className="w-full max-w-[640px] text-[12px]" aria-label="Moving averages">
          <thead>
            <tr className="text-[10.5px] uppercase tracking-wide text-muted">
              <th scope="col" className="py-1 pr-3 text-left font-semibold">Simple moving average</th>
              <th scope="col" className="px-2 py-1 text-right font-semibold">Value</th>
              <th scope="col" className="px-2 py-1 text-right font-semibold">Close vs average</th>
              <th scope="col" className="py-1 pl-2 text-left font-semibold">Close is</th>
            </tr>
          </thead>
          <tbody>
            {s.averages.map((a) => (
              <tr key={a.n} className="border-t border-line/70">
                <td className="py-1.5 pr-3 text-ink">{a.n}-day<BreakMark on={a.spans_break} text={`A data break lies inside the last ${a.n} sessions, so this average mixes prices from before and after it.`} /></td>
                <td className="px-2 py-1.5 text-right"><Num m={a.sma} title={`${a.n}-day simple moving average`} /></td>
                <td className="px-2 py-1.5 text-right"><Num m={a.distance} signed colored title={`Close vs the ${a.n}-day average`} /></td>
                <td className="py-1.5 pl-2">
                  {a.above === null ? <Dash why={a.sma.reason ?? "Not enough history"} /> : a.above ? <Badge tone="up">▲ above</Badge> : <Badge tone="down">▼ below</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {s.warnings.length ? (
        <div className="mt-3 space-y-1">
          {s.warnings.map((w) => (
            <div key={w} className="flex gap-1.5 rounded-md bg-warn-soft px-2.5 py-1.5 text-[12px] text-warn"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" />{w}</div>
          ))}
        </div>
      ) : null}
    </Card>
  );
}

function LevelsCard({ a }: { a: TechAnalysis }) {
  const lv = a.levels!;
  const cols: Col<LevelRow>[] = [
    { key: "kind", header: "Level", tip: <FormulaTip id="tech_level" />,
      cell: (r) => r.kind === "resistance" ? <Badge tone="neutral">Resistance (above)</Badge> : <Badge tone="neutral">Support (below)</Badge> },
    { key: "price", header: "Price", right: true, cell: (r) => <span className="font-semibold"><Price v={r.price} /></span> },
    { key: "zone", header: "Zone", right: true,
      cell: (r) => isNum(r.low) && isNum(r.high) ? <span className="num text-muted">{fmtNumber(r.low, 2)} – {fmtNumber(r.high, 2)}</span> : <Dash why="No zone" /> },
    { key: "touches", header: "Touches", right: true, tip: <FormulaTip id="tech_swing" />,
      cell: (r) => (
        <Tip content={<div><div>{r.swing_highs} swing high{r.swing_highs === 1 ? "" : "s"}, {r.swing_lows} swing low{r.swing_lows === 1 ? "" : "s"}</div><div className="mt-1 text-muted">{r.touch_dates.map((d) => fmtDate(d)).join(" · ")}</div></div>}>
          <span className="num cursor-help underline decoration-dotted underline-offset-4">{r.touches}</span>
        </Tip>
      ) },
    { key: "first", header: "First touch", cell: (r) => <Day iso={r.first_touch} /> },
    { key: "last", header: "Last touch", cell: (r) => <Day iso={r.last_touch} /> },
    { key: "distance", header: "From the close", right: true, tip: <FormulaTip id="tech_level_distance" />,
      cell: (r) => (
        <span className="inline-flex items-center gap-1.5">
          {r.within_tolerance ? <Badge tone="accent">at the price</Badge> : null}
          <SignedNum v={r.distance_pct} decimals={2} why="No distance" />
        </span>
      ) },
  ];
  return (
    <Card title="Support and resistance"
      right={<span className="flex flex-wrap items-center gap-x-2">
        <span>Tolerance ±<Num m={lv.tolerance} title="Level tolerance" /></span>
        <span>· {fmtCount(lv.swing_points)} swing points, {fmtDate(lv.from)} to {fmtDate(lv.to)}</span>
      </span>}
      bodyClassName="p-0">
      {lv.starts_after_break ? (
        <div className="border-b border-line px-3.5 py-1.5 text-[11.5px] text-warn">Levels start after the data break on {fmtDate(lv.starts_after_break)}: earlier prices are not comparable.</div>
      ) : null}
      <MiniTable label="Support and resistance levels" cols={cols} rows={lv.rows} rowKey={(r) => `${r.kind}-${r.price}`}
        empty={lv.reason ?? "No levels in this period."} />
      <div className="border-t border-line px-3.5 py-1.5 text-[11px] text-faint">
        A level is a price the stock turned at {lv.min_touches} or more times (swing points {lv.pivot_window} sessions either side). The nearest {Math.max(lv.rows.length, 0)} of {fmtCount(lv.found)} levels are shown. It describes the past, not a forecast.
      </div>
    </Card>
  );
}

function filledCell(r: GapRow) {
  if (r.filled === null) return <Dash why={r.fill_reason ?? "Not known"} />;
  if (r.filled) {
    return <span className="text-muted">Filled {r.sessions_to_fill === 0 ? "the same session" : `on ${fmtDate(r.filled_on)}`}{isNum(r.sessions_to_fill) && r.sessions_to_fill > 0 ? ` (${r.sessions_to_fill} sessions)` : ""}</span>;
  }
  return (
    <span className="font-medium text-warn">
      Open{isNum(r.open_from) && isNum(r.open_to) ? `: ${fmtNumber(Math.min(r.open_from, r.open_to), 2)} – ${fmtNumber(Math.max(r.open_from, r.open_to), 2)}` : ""}
    </span>
  );
}

function GapsCard({ a, minGap, onMinGap }: { a: TechAnalysis; minGap: number; onMinGap: (v: number) => void }) {
  const g = a.gaps!;
  const cols: Col<GapRow>[] = [
    { key: "date", header: "Date", cell: (r) => (
      <span className="inline-flex items-center gap-1.5"><Day iso={r.date} />{r.after_halt ? <Badge tone="warn" title={`The previous traded session was ${r.days_since_prev} days earlier`}>after a {r.days_since_prev}-day pause</Badge> : null}</span>
    ) },
    { key: "dir", header: "Gap", tip: <FormulaTip id="tech_gap" />, cell: (r) => <DirBadge direction={r.direction} up="Gap-up" down="Gap-down" /> },
    { key: "size", header: "Size", right: true, cell: (r) => <SignedNum v={r.gap_pct} decimals={2} why="No previous close" /> },
    { key: "beyond", header: "Beyond the range", right: true, tip: "How far the open was beyond the previous session's high (gap-up) or low (gap-down).",
      cell: (r) => <SignedNum v={r.beyond_pct} decimals={2} why="No previous high or low" /> },
    { key: "prev", header: "Previous close", right: true, cell: (r) => <Price v={r.prev_close} /> },
    { key: "open", header: "Open", right: true, cell: (r) => <Price v={r.open} /> },
    { key: "vol", header: `Volume vs ${g.volume_window}-day avg`, right: true, tip: <FormulaTip id="volume_ratio" />, cell: (r) => <Multiple v={r.volume_multiple} /> },
    { key: "filled", header: "Filled?", tip: <FormulaTip id="tech_gap_fill" />, cell: filledCell },
  ];
  return (
    <Card title="Opening gaps"
      right={<span className="flex items-center gap-2">
        <span>{g.rows.length} gap{g.rows.length === 1 ? "" : "s"} · {g.open} still open</span>
        <Select aria-label="Smallest gap" value={String(minGap)} onChange={(e) => onMinGap(Number(e.target.value))} className="h-7 w-[120px] text-[12px]">
          {GAP_SIZES.map((v) => <option key={v} value={v}>At least {v}%</option>)}
        </Select>
      </span>}
      bodyClassName="p-0">
      <MiniTable label="Opening gaps" cols={cols} rows={g.rows} rowKey={(r) => `${r.date}-${r.direction}`}
        empty={`No opening gap of at least ${g.min_gap_pct}% in this period.`} />
    </Card>
  );
}

function CrossCard({ a }: { a: TechAnalysis }) {
  const x = a.crossovers!;
  const [pair, setPair] = useState("all");
  const rows = pair === "all" ? x.rows : x.rows.filter((r) => r.pair === pair);
  const cols: Col<CrossRow>[] = [
    { key: "date", header: "Date", cell: (r) => <Day iso={r.date} /> },
    { key: "what", header: "What happened", tip: <FormulaTip id="tech_ma_cross" />,
      cell: (r) => <span className="inline-flex items-center gap-1.5"><DirBadge direction={r.direction} up="Up" down="Down" /><span className="text-ink">{r.label}</span><BreakMark on={r.spans_break} /></span> },
    { key: "fast", header: "Faster line", right: true, cell: (r) => <Price v={r.fast} /> },
    { key: "slow", header: "Slower average", right: true, cell: (r) => <Price v={r.slow} /> },
    { key: "close", header: "Close", right: true, cell: (r) => <Price v={r.close} /> },
    { key: "ago", header: "Sessions ago", right: true, cell: (r) => <span className="num">{r.sessions_ago}</span> },
    { key: "since", header: "Return since", right: true, tip: <FormulaTip id="tech_return_since" />,
      cell: (r) => <SignedNum v={r.return_since_pct} decimals={2} why={r.return_reason ?? "Not available"} /> },
  ];
  return (
    <Card title="Moving-average crossovers"
      right={<Segmented label="Which averages" value={pair} onChange={setPair}
        options={[{ value: "all", label: "All" }, ...x.pairs.map((p) => ({ value: p.key, label: p.key === "50_200" ? "50 / 200" : p.key === "20_50" ? "20 / 50" : "Price / 200", title: p.name }))]} />}
      bodyClassName="p-0">
      <MiniTable label="Moving-average crossovers" cols={cols} rows={rows} rowKey={(r) => `${r.date}-${r.pair}-${r.direction}`}
        empty="No crossover of these averages in this period." maxHeight={360} />
    </Card>
  );
}

function heldWhy(r: BreakoutRow, k: number) {
  return r.sessions_ago < k ? `Only ${r.sessions_ago} session${r.sessions_ago === 1 ? " has" : "s have"} passed since; it needs ${k}.` : "A data break came before then, so it cannot be judged.";
}

function BreakoutCard({ a }: { a: TechAnalysis }) {
  const b = a.breakouts!;
  const [win, setWin] = useState("all");
  const rows = win === "all" ? b.rows : b.rows.filter((r) => String(r.n) === win);
  const cols: Col<BreakoutRow>[] = [
    { key: "date", header: "Date", cell: (r) => <Day iso={r.date} /> },
    { key: "n", header: "Range of", cell: (r) => <span className="text-muted">{r.n} sessions<BreakMark on={r.spans_break} /></span> },
    { key: "dir", header: "Move", tip: <FormulaTip id="tech_breakout" />, cell: (r) => <DirBadge direction={r.direction} up="Breakout" down="Breakdown" /> },
    { key: "level", header: "Broken level", right: true, cell: (r) => <Price v={r.level} /> },
    { key: "close", header: "Close", right: true, cell: (r) => <Price v={r.close} /> },
    { key: "by", header: "By", right: true, cell: (r) => <SignedNum v={r.by_pct} decimals={2} why="No level" /> },
    { key: "vol", header: "Volume vs avg", right: true, tip: <FormulaTip id="volume_ratio" />, cell: (r) => <Multiple v={r.volume_multiple} /> },
    ...b.hold_sessions.map((k): Col<BreakoutRow> => ({
      key: `held_${k}`, header: `Held ${k} sessions`, tip: <FormulaTip id="tech_breakout_held" />,
      cell: (r) => <YesNo v={k === 5 ? r.held_5 : r.held_10} why={heldWhy(r, k)} />,
    })),
    { key: "since", header: "Return since", right: true, tip: <FormulaTip id="tech_return_since" />,
      cell: (r) => <SignedNum v={r.return_since_pct} decimals={2} why={r.return_reason ?? "Not available"} /> },
  ];
  return (
    <Card title="Breakouts and breakdowns"
      right={<Segmented label="Range" value={win} onChange={setWin}
        options={[{ value: "all", label: "All" }, ...b.windows.map((n) => ({ value: String(n), label: `${n} sessions` }))]} />}
      bodyClassName="p-0">
      <MiniTable label="Breakouts and breakdowns" cols={cols} rows={rows} rowKey={(r) => `${r.date}-${r.n}-${r.direction}`}
        empty="No close beyond these ranges in this period." maxHeight={360} />
    </Card>
  );
}

function BreaksCard({ rows }: { rows: StockBreak[] }) {
  if (!rows.length) return null;
  const cols: Col<StockBreak>[] = [
    { key: "date", header: "Date", cell: (r) => <Day iso={r.date} /> },
    { key: "move", header: "Move", right: true, tip: <FormulaTip id="tech_data_break" />, cell: (r) => <SignedNum v={r.move_pct} decimals={1} why="Not known" /> },
    { key: "note", header: "Why it is left out", className: "whitespace-normal text-muted", cell: (r) => r.note },
    { key: "in", header: "In this period", cell: (r) => (r.in_window ? "Yes" : "No") },
  ];
  return (
    <Card title={<span className="inline-flex items-center gap-1.5"><AlertTriangle className="size-3.5 text-warn" />Data breaks</span>}
      right={<span>Sessions never reported as gaps or breakouts</span>} bodyClassName="p-0">
      <MiniTable label="Data breaks" cols={cols} rows={rows} rowKey={(r, i) => `${r.date}-${i}`} empty="None" />
    </Card>
  );
}

export function StockView({ id }: { id: string }) {
  const [lookback, setLookback] = useState("2y");
  const [minGap, setMinGap] = useState(1);
  const q = useQuery({
    queryKey: ["technicals", "stock", id, lookback, minGap],
    queryFn: () => api<TechAnalysis>(`/api/company/${encodeURIComponent(id)}/technicals${qs({ lookback, min_gap: minGap })}`),
    placeholderData: keepPreviousData,
  });
  if (q.isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-[300px] w-full" />
        <SkeletonRows rows={6} />
      </div>
    );
  }
  if (q.error) return <Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const a = q.data!;
  if (!a.available) {
    return (
      <Card>
        <EmptyState title={`No technicals for ${a.symbol}`}>{a.reason ?? "No price bars are loaded for this security."}</EmptyState>
      </Card>
    );
  }
  return (
    <div className={cn("space-y-3", q.isFetching && "opacity-80")}>
      <Card bodyClassName="flex flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="text-[15px] font-semibold text-ink">{a.name ?? a.symbol}</span>
            <Link to="/company/$id" params={{ id: a.symbol || a.isin }} className="text-[12px] text-accent hover:underline">{a.symbol} · company page</Link>
          </div>
          <div className="text-[11.5px] text-muted">
            {a.exchange} · {fmtCount(a.sessions)} sessions loaded since {fmtDate(a.first)} · tables cover {fmtCount(a.window_sessions)} sessions from {fmtDate(a.window_from)}
          </div>
        </div>
        <FreshnessChip label={a.freshness} date={fmtDate(a.as_of)} />
        <div className="ml-auto flex items-center gap-2">
          <span className="text-[11.5px] text-muted">Period</span>
          <Segmented label="Period" value={lookback} onChange={setLookback}
            options={a.lookbacks.map((k) => ({ value: k, label: LOOKBACK_LABEL[k] ?? k }))} />
        </div>
      </Card>

      <Card bodyClassName="p-2">
        <PriceChart id={a.isin} isin={a.isin} />
      </Card>

      {a.summary ? <Summary s={a.summary} asOf={a.as_of} /> : null}
      {a.levels ? <LevelsCard a={a} /> : null}
      {a.gaps ? <GapsCard a={a} minGap={minGap} onMinGap={setMinGap} /> : null}
      {a.crossovers ? <CrossCard a={a} /> : null}
      {a.breakouts ? <BreakoutCard a={a} /> : null}
      <BreaksCard rows={a.data_breaks ?? []} />

      <div className="space-y-0.5 px-1 text-[11.5px] text-muted">
        {(a.notes ?? []).map((n) => <p key={n}>{n}</p>)}
        <p>Source: {a.source}. Every rule is written out in the <Link to="/formulas" className="text-accent hover:underline">Formula catalogue</Link>.</p>
      </div>
    </div>
  );
}

