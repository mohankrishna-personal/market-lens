import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { ShareMenu } from "@/components/ShareMenu";
import { Card, EmptyState, ErrorState, FreshnessChip } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { api, qs } from "@/lib/api";
import { fmtCount, fmtCrore, fmtDate, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import { useWatchlists } from "@/lib/hooks";
import type { Cell, ShareSpec, TableColumn } from "@/lib/share/card";
import { cn } from "@/lib/utils";
import { BreakMark, type Col, Dash, Day, DirBadge, FormulaTip, MiniTable, Multiple, Price, SignedNum, signedText, StockLinks } from "./shared";
import type { ScanBase, ScanBreak, ScanBreakout, ScanCross, ScanGap, ScanRsi, TechScan } from "./types";

const GAP_SIZES = [1, 2, 3, 5];
const VOLUME_MULTIPLES = [1.5, 2, 3, 5];
const SHARE_ROWS = 15;

function company<R extends ScanBase>(): Col<R> {
  return {
    key: "company", header: "Company",
    cell: (r) => (
      <span className="flex max-w-[240px] flex-col">
        <StockLinks symbol={r.symbol} name={r.name} isin={r.isin} />
        <span className="truncate text-[11px] text-faint" title={r.name ?? undefined}>{r.name ?? ""}{r.series && r.series !== "EQ" ? ` · ${r.series} series` : ""}</span>
      </span>
    ),
  };
}

function commonTail<R extends ScanBase>(): Col<R>[] {
  return [
    { key: "close", header: "Close", right: true, cell: (r) => <Price v={r.close} /> },
    { key: "chg", header: "Change", right: true, cell: (r) => <SignedNum v={r.change_pct} decimals={2} why="No previous close" /> },
    { key: "tv", header: "Avg traded value", right: true, tip: "Average traded value a day over the last 21 sessions.",
      cell: (r) => (isNum(r.traded_value_cr) ? <span className="num">{fmtCrore(r.traded_value_cr)}</span> : <Dash why="No turnover published" />) },
  ];
}

// ----------------------------------------------------------------------------- the share card

const cellPct = (v: number | null | undefined, decimals = 1): Cell => {
  const t = signedText(v, decimals);
  return t ? { text: t, tone: isNum(v) && v > 0 ? "up" : isNum(v) && v < 0 ? "down" : undefined } : null;
};
const cellPrice = (v: number | null | undefined): Cell => (isNum(v) ? fmtPrice(v) : null);
const cellMult = (v: number | null | undefined): Cell => (isNum(v) ? `${fmtNumber(v, v >= 100 ? 0 : 1)}×` : null);

export function scanSpec(d: TechScan, watchlist: string | null): ShareSpec {
  const gapCols: TableColumn[] = [{ header: "Company", minWidth: 110 }, { header: "Gap" }, { header: "Size", align: "right" },
    { header: "Open", align: "right" }, { header: "Vol ×", align: "right" }, { header: "Close", align: "right" }, { header: "Change", align: "right" }];
  const brkCols: TableColumn[] = [{ header: "Company", minWidth: 110 }, { header: "Move" }, { header: "52-week level", align: "right" },
    { header: "Close", align: "right" }, { header: "By", align: "right" }, { header: "Vol ×", align: "right" }];
  const crossCols: TableColumn[] = [{ header: "Company", minWidth: 110 }, { header: "Cross" }, { header: "Date" },
    { header: "SMA 50", align: "right" }, { header: "SMA 200", align: "right" }, { header: "Close", align: "right" }];
  const rsiCols: TableColumn[] = [{ header: "Company", minWidth: 110 }, { header: "Reading" }, { header: "RSI", align: "right" }, { header: "Close", align: "right" }];
  const rsiRows = [...d.rsi.overbought.map((r) => ["70 or more", r] as const), ...d.rsi.oversold.map((r) => ["30 or less", r] as const)];
  return {
    title: "Technical scan of the latest NSE session",
    subtitle: [
      watchlist ? `Watchlist: ${watchlist}` : "All NSE ordinary shares",
      `gaps of at least ${d.params.min_gap_pct}%`,
      `52-week breakouts on at least ${d.params.min_volume_multiple}× volume`,
      d.params.liquid_only ? `traded at least Rs ${d.params.liquid_cr} crore a day` : "every stock, however thinly traded",
    ].join("  ·  "),
    badges: [{ text: `${fmtCount(d.universe.scanned ?? d.universe.count)} stocks scanned`, tone: "accent" }],
    blocks: [
      { type: "table", title: "Opening gaps", columns: gapCols, unit: "gaps", total: d.gaps.rows.length, maxRows: SHARE_ROWS,
        rows: d.gaps.rows.slice(0, SHARE_ROWS).map((r) => [{ text: r.symbol, bold: true }, r.direction === "up" ? "▲ Gap-up" : "▼ Gap-down",
          cellPct(r.gap_pct, 2), cellPrice(r.open), cellMult(r.volume_multiple), cellPrice(r.close), cellPct(r.change_pct, 2)]) },
      { type: "table", title: "First close beyond the 52-week range, on volume", columns: brkCols, unit: "stocks", total: d.breakouts.rows.length, maxRows: SHARE_ROWS,
        rows: d.breakouts.rows.slice(0, SHARE_ROWS).map((r) => [{ text: r.symbol, bold: true }, r.direction === "up" ? "▲ Breakout" : "▼ Breakdown",
          cellPrice(r.level), cellPrice(r.close), cellPct(r.by_pct, 2), cellMult(r.volume_multiple)]) },
      { type: "table", title: `50-day and 200-day crosses, last ${d.params.cross_sessions} sessions`, columns: crossCols, unit: "crosses", total: d.crosses.rows.length, maxRows: SHARE_ROWS,
        rows: d.crosses.rows.slice(0, SHARE_ROWS).map((r) => [{ text: r.symbol, bold: true }, r.kind === "golden" ? "▲ 50 above 200" : "▼ 50 below 200",
          fmtDate(r.date), cellPrice(r.sma50), cellPrice(r.sma200), cellPrice(r.close)]) },
      d.rsi.reason
        ? { type: "text", title: "RSI extremes", text: d.rsi.reason, tone: "muted" }
        : { type: "table", title: "RSI (14) at 70 or more, or 30 or less", columns: rsiCols, unit: "stocks", total: rsiRows.length, maxRows: SHARE_ROWS,
          rows: rsiRows.slice(0, SHARE_ROWS).map(([band, r]) => [{ text: r.symbol, bold: true }, band, isNum(r.rsi) ? fmtNumber(r.rsi, 1) : null, cellPrice(r.close)]) },
      { type: "text", text: "Describes what prices did in the latest session. Not a forecast and not advice. Sessions that are corporate-action data breaks are left out." },
    ],
    footer: { source: d.source, asOf: d.as_of ? fmtDate(d.as_of) : null },
  };
}

// ----------------------------------------------------------------------------- the tab

export function MarketScan({ watchlist, onWatchlist }: { watchlist: number | undefined; onWatchlist: (id: number | undefined) => void }) {
  const [minGap, setMinGap] = useState(1);
  const [minVolume, setMinVolume] = useState(1.5);
  const [liquid, setLiquid] = useState(true);
  const [gapSide, setGapSide] = useState<"all" | "up" | "down">("all");
  const lists = useWatchlists();
  const q = useQuery({
    queryKey: ["technicals", "scan", watchlist ?? null, minGap, minVolume, liquid],
    queryFn: () => api<TechScan>(`/api/technicals/scan${qs({ watchlist, min_gap: minGap, min_volume: minVolume, liquid })}`),
    placeholderData: keepPreviousData,
  });
  const d = q.data;
  const listName = watchlist === undefined ? null : (lists.data?.watchlists ?? []).find((l) => l.id === watchlist)?.name ?? `#${watchlist}`;

  const gapCols: Col<ScanGap>[] = [
    company<ScanGap>(),
    { key: "dir", header: "Gap", tip: <FormulaTip id="tech_gap" />, cell: (r) => (
      <span className="inline-flex items-center gap-1"><DirBadge direction={r.direction} up="Gap-up" down="Gap-down" />{r.after_halt ? <Badge tone="warn" title={`The previous traded session was ${r.days_since_prev} days earlier`}>after a pause</Badge> : null}</span>
    ) },
    { key: "size", header: "Size", right: true, cell: (r) => <SignedNum v={r.gap_pct} decimals={2} why="No previous close" /> },
    { key: "beyond", header: "Beyond the range", right: true, tip: "How far the open was beyond the previous session's high (gap-up) or low (gap-down).",
      cell: (r) => <SignedNum v={r.beyond_pct} decimals={2} why="No previous high or low" /> },
    { key: "open", header: "Open", right: true, cell: (r) => <Price v={r.open} /> },
    { key: "vol", header: "Volume vs avg", right: true, tip: <FormulaTip id="volume_ratio" />, cell: (r) => <Multiple v={r.volume_multiple} /> },
    { key: "filled", header: "Filled in the session", tip: "Whether the price traded back to the previous session's high (gap-up) or low (gap-down) during the same session.",
      cell: (r) => (r.filled ? <span className="text-muted">Yes</span> : <span className="font-medium text-warn">No, still open</span>) },
    ...commonTail<ScanGap>(),
  ];
  const brkCols: Col<ScanBreakout>[] = [
    company<ScanBreakout>(),
    { key: "dir", header: "Move", tip: <FormulaTip id="tech_breakout" />, cell: (r) => (
      <span className="inline-flex items-center"><DirBadge direction={r.direction} up="Breakout" down="Breakdown" /><BreakMark on={r.spans_break} text="A data break lies inside the 52 weeks, so the range mixes prices from before and after it." /></span>
    ) },
    { key: "level", header: "52-week level", right: true, cell: (r) => <Price v={r.level} /> },
    { key: "by", header: "By", right: true, cell: (r) => <SignedNum v={r.by_pct} decimals={2} why="No level" /> },
    { key: "vol", header: "Volume vs avg", right: true, tip: <FormulaTip id="volume_ratio" />, cell: (r) => <Multiple v={r.volume_multiple} /> },
    ...commonTail<ScanBreakout>(),
  ];
  const crossCols: Col<ScanCross>[] = [
    company<ScanCross>(),
    { key: "kind", header: "Cross", tip: <FormulaTip id="tech_ma_cross" />, cell: (r) => (
      <span className="inline-flex items-center">{r.kind === "golden" ? <Badge tone="up">▲ 50-day above 200-day</Badge> : <Badge tone="down">▼ 50-day below 200-day</Badge>}<BreakMark on={r.spans_break} /></span>
    ) },
    { key: "date", header: "On", cell: (r) => <span className="inline-flex items-center gap-1"><Day iso={r.date} /><span className="text-[11px] text-faint">{r.sessions_ago === 0 ? "latest session" : `${r.sessions_ago} ago`}</span></span> },
    { key: "s50", header: "SMA 50", right: true, cell: (r) => <Price v={r.sma50} /> },
    { key: "s200", header: "SMA 200", right: true, cell: (r) => <Price v={r.sma200} /> },
    { key: "since", header: "Return since", right: true, tip: <FormulaTip id="tech_return_since" />,
      cell: (r) => <SignedNum v={r.return_since_pct} decimals={2} why={r.sessions_ago === 0 ? "The cross happened in the latest session." : "A data break lies between the cross and the latest session."} /> },
    ...commonTail<ScanCross>(),
  ];
  const rsiCols: Col<ScanRsi>[] = [
    company<ScanRsi>(),
    { key: "rsi", header: "RSI (14)", right: true, tip: <FormulaTip id="rsi" />,
      cell: (r) => <span className="inline-flex items-center"><span className="num font-semibold">{isNum(r.rsi) ? fmtNumber(r.rsi, 1) : "—"}</span><BreakMark on={r.spans_break} /></span> },
    { key: "close", header: "Close", right: true, cell: (r) => <Price v={r.close} /> },
    { key: "chg", header: "Change", right: true, cell: (r) => <SignedNum v={r.change_pct} decimals={2} why="No previous close" /> },
  ];
  const breakCols: Col<ScanBreak>[] = [
    company<ScanBreak>(),
    { key: "move", header: "Move", right: true, tip: <FormulaTip id="tech_data_break" />, cell: (r) => <SignedNum v={r.move_pct} decimals={1} why="Not known" /> },
    { key: "note", header: "Why it is left out", className: "whitespace-normal text-muted", cell: (r) => r.note },
  ];

  const controls = (
    <Card bodyClassName="flex flex-wrap items-center gap-2 px-3.5 py-2">
      <Select aria-label="Which stocks" value={watchlist === undefined ? "" : String(watchlist)} className="w-[220px]"
        onChange={(e) => onWatchlist(e.target.value ? Number(e.target.value) : undefined)}>
        <option value="">All NSE ordinary shares</option>
        {(lists.data?.watchlists ?? []).map((l) => <option key={l.id} value={l.id}>Watchlist: {l.name}</option>)}
      </Select>
      <Select aria-label="Smallest gap" value={String(minGap)} onChange={(e) => setMinGap(Number(e.target.value))} className="w-[150px]">
        {GAP_SIZES.map((v) => <option key={v} value={v}>Gaps of {v}% or more</option>)}
      </Select>
      <Select aria-label="Breakout volume" value={String(minVolume)} onChange={(e) => setMinVolume(Number(e.target.value))} className="w-[210px]">
        {VOLUME_MULTIPLES.map((v) => <option key={v} value={v}>Breakouts on {v}× volume or more</option>)}
      </Select>
      <label className="flex items-center gap-2 text-[12px] text-muted" title={d?.universe.liquid_rule}>
        <Switch checked={liquid} onCheckedChange={setLiquid} label="Liquid stocks only" />
        Liquid stocks only
      </label>
      <div className="ml-auto flex items-center gap-2">
        {d?.as_of ? <FreshnessChip label={d.freshness} date={fmtDate(d.as_of)} /> : null}
        <ShareMenu spec={() => scanSpec(d!, listName)} filename={`technical_scan_${d?.as_of ?? "latest"}`} what="the scan results" disabled={!d || Boolean(d.reason)} />
      </div>
    </Card>
  );

  if (q.isLoading) return <div className="space-y-3">{controls}<Card><SkeletonRows rows={8} /></Card></div>;
  if (q.error) return <div className="space-y-3">{controls}<Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card></div>;
  if (!d) return null;
  if (d.reason) return <div className="space-y-3">{controls}<Card><EmptyState title="Nothing to scan">{d.reason}</EmptyState></Card></div>;

  const gaps = gapSide === "all" ? d.gaps.rows : d.gaps.rows.filter((g) => g.direction === gapSide);
  const up = d.gaps.up ?? d.gaps.rows.filter((g) => g.direction === "up").length;
  const down = d.gaps.down ?? d.gaps.rows.filter((g) => g.direction === "down").length;
  return (
    <div className={cn("space-y-3", q.isFetching && "opacity-80")}>
      {controls}
      <div className="px-1 text-[11.5px] text-muted">
        {fmtCount(d.universe.count)} stocks traded on {fmtDate(d.as_of)}; {d.params.liquid_only ? `${fmtCount(d.universe.liquid)} liquid (${d.universe.liquid_rule ?? "enough turnover"}), ` : ""}
        {fmtCount(d.universe.scanned ?? d.universe.count)} scanned. {d.universe.rule}{isNum(d.took_ms) ? ` Took ${fmtNumber(d.took_ms / 1000, 2)} s.` : ""}
      </div>

      <Card title="Opening gaps" bodyClassName="p-0"
        right={<span className="flex items-center gap-2"><span>{up} up · {down} down</span>
          <Segmented label="Gap direction" value={gapSide} onChange={setGapSide}
            options={[{ value: "all", label: "All" }, { value: "up", label: "Up" }, { value: "down", label: "Down" }]} /></span>}>
        <MiniTable label="Opening gaps in the latest session" cols={gapCols} rows={gaps} rowKey={(r) => r.isin} maxHeight={380}
          empty={`No opening gap of ${d.params.min_gap_pct}% or more in the latest session.`} />
      </Card>

      <Card title="First close beyond the 52-week range, on volume" right={<span>{d.breakouts.rows.length} stocks · at least {d.params.min_volume_multiple}× the {d.params.volume_window}-session average volume</span>} bodyClassName="p-0">
        <MiniTable label="52-week breakouts and breakdowns" cols={brkCols} rows={d.breakouts.rows} rowKey={(r) => r.isin} maxHeight={380}
          empty="No stock closed beyond its 52-week range on that much volume in the latest session." />
      </Card>

      <Card title={`50-day and 200-day average crosses in the last ${d.params.cross_sessions} sessions`} right={<span>{d.crosses.rows.length} stocks</span>} bodyClassName="p-0">
        <MiniTable label="Moving-average crosses" cols={crossCols} rows={d.crosses.rows} rowKey={(r) => `${r.isin}-${r.date}`} maxHeight={380}
          empty="No 50-day and 200-day crosses in these sessions." />
      </Card>

      <Card title="RSI extremes" right={<span>{d.rsi.source ?? "14-session RSI"}{d.rsi.as_of ? `, as of ${fmtDate(d.rsi.as_of)}` : ""}</span>} bodyClassName="p-0">
        {d.rsi.reason ? (
          <div className="px-3.5 py-6 text-center text-[12.5px] text-muted">{d.rsi.reason}</div>
        ) : (
          <div className="grid divide-y divide-line lg:grid-cols-2 lg:divide-x lg:divide-y-0">
            <div>
              <div className="border-b border-line px-3.5 py-1.5 text-[12px] font-medium text-ink">{d.params.rsi_overbought} or more <span className="font-normal text-muted">(often called overbought) · {d.rsi.overbought.length}</span></div>
              <MiniTable label="RSI at 70 or more" cols={rsiCols} rows={d.rsi.overbought} rowKey={(r) => r.isin} maxHeight={320} empty="None in the latest session." />
            </div>
            <div>
              <div className="border-b border-line px-3.5 py-1.5 text-[12px] font-medium text-ink">{d.params.rsi_oversold} or less <span className="font-normal text-muted">(often called oversold) · {d.rsi.oversold.length}</span></div>
              <MiniTable label="RSI at 30 or less" cols={rsiCols} rows={d.rsi.oversold} rowKey={(r) => r.isin} maxHeight={320} empty="None in the latest session." />
            </div>
          </div>
        )}
      </Card>

      {d.data_breaks.length ? (
        <Card title={<span className="inline-flex items-center gap-1.5"><AlertTriangle className="size-3.5 text-warn" />Left out: data breaks</span>}
          right={<span>Their move comes from a corporate action, not trading</span>} bodyClassName="p-0">
          <MiniTable label="Stocks left out for data breaks" cols={breakCols} rows={d.data_breaks} rowKey={(r) => r.isin} empty="None" />
        </Card>
      ) : null}

      <p className="px-1 text-[11.5px] text-muted">
        Source: {d.source}. This describes what prices did in the latest session; it is not a forecast and not advice.
      </p>
    </div>
  );
}
