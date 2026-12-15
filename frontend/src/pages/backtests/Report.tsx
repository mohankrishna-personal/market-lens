import { AlertTriangle } from "lucide-react";
import { useMemo } from "react";
import { Area, AreaChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { type Column, DataTable } from "@/components/DataTable";
import { Card } from "@/components/States";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtDate, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import type { BacktestResult, BacktestSection, BacktestTrade } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Dash, FormulaTip, PCT_TICK, SERIES, SignedNum } from "../pead/shared";

const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-right text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "num whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-right text-[12.5px]";

const rupees = (v: number) => `₹${fmtNumber(v, 0)}`;

const EXIT: Record<string, string> = {
  time: "Holding period", stop_loss: "Stop-loss (next open)", stopped_trading: "Stopped trading", end_of_test: "Open at end",
  rebalance: "Rebalance", price_break: "Price break (data)",
};

type RowSpec = { label: string; tip?: string; formula?: string; get: (s: BacktestSection) => number | null | undefined; fmt: (v: number) => React.ReactNode; why: string };

const ROWS: RowSpec[] = [
  { label: "Total return", get: (s) => s.total_return_pct, fmt: (v) => <SignedNum v={v} why="" />, why: "Fewer than two sessions" },
  { label: "CAGR", formula: "bt_cagr", get: (s) => s.cagr_pct, fmt: (v) => <SignedNum v={v} why="" />, why: "Period too short" },
  { label: "Benchmark CAGR", get: (s) => s.benchmark?.cagr_pct, fmt: (v) => <SignedNum v={v} why="" />, why: "Benchmark missing for the period" },
  { label: "CAGR above benchmark", get: (s) => s.excess_cagr_pct, fmt: (v) => <SignedNum v={v} suffix=" pt" why="" />, why: "Needs both CAGRs" },
  { label: "Maximum drawdown", formula: "bt_max_dd", get: (s) => s.max_drawdown_pct, fmt: (v) => <SignedNum v={v} why="" />, why: "Fewer than two sessions" },
  { label: "Annual volatility", get: (s) => s.ann_vol_pct, fmt: (v) => `${fmtNumber(v, 1)}%`, why: "Too few sessions" },
  { label: "Sharpe", formula: "bt_sharpe", get: (s) => s.sharpe, fmt: (v) => fmtNumber(v, 2, "international"), why: "No variation in returns" },
  { label: "Sortino", formula: "bt_sortino", get: (s) => s.sortino, fmt: (v) => fmtNumber(v, 2, "international"), why: "No falling sessions" },
  { label: "Trades", get: (s) => s.trades?.trades, fmt: (v) => fmtNumber(v, 0), why: "" },
  { label: "Win rate (after costs)", formula: "bt_win_rate", get: (s) => s.trades?.win_rate_pct, fmt: (v) => `${fmtNumber(v, 1)}%`, why: "No trades" },
  { label: "Average return per trade (net)", get: (s) => s.trades?.avg_return_pct, fmt: (v) => <SignedNum v={v} decimals={2} why="" />, why: "No trades" },
  { label: "Average return per trade (before costs)", get: (s) => s.gross_avg_return_pct, fmt: (v) => <SignedNum v={v} decimals={2} why="" />, why: "No trades" },
  { label: "Median return per trade (net)", get: (s) => s.trades?.median_return_pct, fmt: (v) => <SignedNum v={v} decimals={2} why="" />, why: "No trades" },
  { label: "Average holding (sessions)", get: (s) => s.trades?.avg_sessions_held, fmt: (v) => fmtNumber(v, 1), why: "No trades" },
  { label: "Turnover per year", formula: "bt_turnover", get: (s) => s.turnover_x, fmt: (v) => `${fmtNumber(v, 1)}×`, why: "Period too short" },
  { label: "Sessions with a position open", get: (s) => s.exposure_pct, fmt: (v) => `${fmtNumber(v, 0)}%`, why: "Shown for the whole period" },
  { label: "Average share of capital invested", get: (s) => s.avg_invested_pct, fmt: (v) => `${fmtNumber(v, 0)}%`, why: "Shown for the whole period" },
  { label: "Costs paid (charges + slippage)", formula: "bt_costs", get: (s) => s.costs_total, fmt: (v) => rupees(v), why: "" },
];

function SectionsTable({ sections }: { sections: BacktestSection[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-separate border-spacing-0">
        <caption className="sr-only">Statistics for the whole period, in-sample and out-of-sample</caption>
        <thead><tr>
          <th scope="col" className={cn(th, "text-left")}>Statistic</th>
          {sections.map((s) => (
            <th key={s.name} scope="col" className={cn(th, s.name === "Out-of-sample" && "text-accent")}>
              {s.name}<div className="font-normal normal-case tracking-normal text-faint">{fmtDate(s.from)} – {fmtDate(s.to)}</div>
            </th>
          ))}
        </tr></thead>
        <tbody>
          {ROWS.map((r) => (
            <tr key={r.label}>
              <th scope="row" className={cn(td, "text-left font-normal text-muted")}>
                {r.formula ? <Tip content={<FormulaTip id={r.formula} />}><span tabIndex={0} className="cursor-help underline decoration-dotted underline-offset-4">{r.label}</span></Tip> : r.label}
              </th>
              {sections.map((s) => {
                const v = r.get(s);
                return <td key={s.name} className={cn(td, s.name === "Out-of-sample" && "bg-accent-soft/40")}>{isNum(v) ? r.fmt(v) : <Dash why={s.reason ?? r.why} />}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Report({ r }: { r: BacktestResult }) {
  const curve = useMemo(() => r.curve.map((c) => ({ ...c, eq: c.equity, bm: c.benchmark })), [r.curve]);
  const car = useMemo(() => r.car_curve.map((p) => ({ day: p.day, car: isNum(p.car) ? p.car * 100 : null, lo: isNum(p.lo) ? p.lo * 100 : null, hi: isNum(p.hi) ? p.hi * 100 : null })), [r.car_curve]);
  const trades = useMemo(() => [...r.trades].sort((a, b) => b.entry_date.localeCompare(a.entry_date)), [r.trades]);
  const columns = useMemo<Column<BacktestTrade>[]>(() => [
    { key: "symbol", header: "Stock", unit: "text", width: 110, pinned: true },
    { key: "entry_date", header: "Entry", unit: "text", width: 96, cell: (t) => <span className="num">{fmtDate(t.entry_date)}</span> },
    { key: "entry_price", header: "Entry price", width: 92, cell: (t) => <span className="num" title="Split/bonus adjusted, after slippage">{fmtPrice(t.entry_price)}</span> },
    { key: "exit_date", header: "Exit", unit: "text", width: 96, cell: (t) => <span className="num">{fmtDate(t.exit_date)}</span> },
    { key: "exit_price", header: "Exit price", width: 92, cell: (t) => <span className="num">{fmtPrice(t.exit_price)}</span> },
    { key: "exit_reason", header: "Why it exited", unit: "text", width: 130, cell: (t) => <span className={cn("text-[11.5px]", t.exit_reason === "stopped_trading" || t.exit_reason === "end_of_test" || t.exit_reason === "price_break" ? "text-warn" : "text-muted")} title={(t.flags ?? []).join("; ") || undefined}>{EXIT[t.exit_reason] ?? t.exit_reason}</span> },
    { key: "sessions_held", header: "Sessions", width: 70 },
    { key: "qty", header: "Shares", width: 70, cell: (t) => <span className="num">{fmtNumber(t.qty, 0)}</span> },
    { key: "gross_return_pct", header: "Before costs", width: 92, cell: (t) => <SignedNum v={t.gross_return_pct} decimals={2} why="" /> },
    { key: "net_return_pct", header: "After costs", width: 92, cell: (t) => <SignedNum v={t.net_return_pct} decimals={2} why="" /> },
    { key: "costs", header: "Costs", width: 80, cell: (t) => <span className="num">{rupees(t.costs)}</span> },
    { key: "m_quarter", header: "Signal", unit: "text", width: 150, value: (t) => String(t.m_quarter ?? t.m_signal_date ?? ""),
      cell: (t) => <span className="text-[11.5px] text-muted">{t.m_quarter ? `${t.m_quarter} · SUE ${fmtNumber(Number(t.m_sue), 2)}` : t.m_signal_date ? `rank ${t.m_rank} on ${fmtDate(String(t.m_signal_date))}` : DASH}</span> },
  ], []);
  const whole = r.sections[0];
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
        {r.run_id ? <span>Run #{r.run_id}{r.name ? ` · ${r.name}` : ""}</span> : null}
        <span title="A fingerprint of the exact specification that ran">Specification {r.spec_hash}</span>
        <span>Engine v{r.engine_version}</span>
        <span>Prices to {fmtDate(r.data_as_of)}</span>
        {r.events_built_at ? <span>Events built {r.events_built_at.replace("T", " ")}</span> : null}
        <span>Split {r.split_date ? fmtDate(r.split_date) : DASH}</span>
        <span title="Charges plus slippage for buying and selling Rs 1 lakh with these settings">Round trip on ₹1 lakh: {fmtNumber(r.round_trip_cost_pct_1_lakh, 3)}%</span>
      </div>
      {r.warnings.length ? (
        <div className="rounded-xl border border-warn/40 bg-warn-soft px-3.5 py-2.5 text-[12px] text-warn" role="note">
          <div className="mb-1 flex items-center gap-1.5 font-semibold"><AlertTriangle className="size-3.5" />Warnings: read before trusting these numbers</div>
          <ul className="list-disc space-y-0.5 pl-4">{r.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      ) : null}
      <Card title="Results: whole period, in-sample and out-of-sample" right={<span>Choose settings by looking at in-sample only; out-of-sample is the honest test</span>} bodyClassName="p-0">
        <SectionsTable sections={r.sections} />
      </Card>
      <div className="grid gap-3 xl:grid-cols-2">
        <Card title={<span>Equity after costs vs {r.spec.benchmark ?? "Nifty 500"}</span>}>
          <div className="mb-1 flex gap-3 text-[11.5px]">
            <span className="flex items-center gap-1"><span className="h-0.5 w-3 rounded" style={{ background: SERIES[0] }} />Strategy</span>
            <span className="flex items-center gap-1"><span className="h-0.5 w-3 rounded" style={{ background: SERIES[1] }} />{r.spec.benchmark ?? "Nifty 500"} (same starting capital)</span>
            {r.split_date ? <span className="text-muted">Dashed line: start of out-of-sample</span> : null}
          </div>
          <div className="h-[250px]" role="img" aria-label="Equity curve of the strategy against the benchmark">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={curve} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="date" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={40} tickFormatter={(d: string) => fmtDate(d).replace(/^\d+ /, "")} />
                <YAxis width={70} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={(v: number) => `₹${fmtNumber(v / 1e5, v >= 1e7 ? 0 : 1)} L`} domain={["auto", "auto"]} />
                {r.split_date ? <ReferenceLine x={curve.find((c) => c.date >= (r.split_date as string))?.date} stroke="var(--border-strong)" strokeDasharray="4 3" /> : null}
                <Tooltip isAnimationActive={false} formatter={(v, n) => [rupees(Number(v)), n === "eq" ? "Strategy" : "Benchmark"]} labelFormatter={(d) => fmtDate(String(d))}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", fontSize: 12 }} />
                <Line dataKey="eq" stroke={SERIES[0]} dot={false} strokeWidth={1.8} isAnimationActive={false} />
                <Line dataKey="bm" stroke={SERIES[1]} dot={false} strokeWidth={1.4} isAnimationActive={false} connectNulls />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card title={<span>Drawdown <span className="font-normal text-muted">· worst {isNum(whole?.max_drawdown_pct) ? PCT_TICK(whole.max_drawdown_pct as number) : DASH}{whole?.max_drawdown_peak ? `, ${fmtDate(whole.max_drawdown_peak)} to ${fmtDate(whole.max_drawdown_trough)}` : ""}</span></span>}>
          <div className="h-[250px]" role="img" aria-label="Drawdown from the previous peak">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={curve} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="date" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={40} tickFormatter={(d: string) => fmtDate(d).replace(/^\d+ /, "")} />
                <YAxis width={48} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={PCT_TICK} />
                <Tooltip isAnimationActive={false} formatter={(v) => [PCT_TICK(Number(v)), "Drawdown"]} labelFormatter={(d) => fmtDate(String(d))}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", fontSize: 12 }} />
                <Area dataKey="drawdown" stroke="var(--down)" fill="var(--down)" fillOpacity={0.15} isAnimationActive={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>
      {car.length ? (
        <Card title="Average abnormal path of the results that gave signals (vs Nifty 500)">
          <div className="h-[220px]" role="img" aria-label="Average cumulative abnormal return of the signalled results">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={car} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid stroke="var(--grid)" vertical={false} />
                <XAxis dataKey="day" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={16} />
                <YAxis width={48} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={PCT_TICK} />
                <ReferenceLine x={0} stroke="var(--border-strong)" strokeDasharray="3 3" />
                <ReferenceLine y={0} stroke="var(--border-strong)" />
                <Tooltip isAnimationActive={false} formatter={(v, n) => [PCT_TICK(Number(v)), n === "car" ? "CAR" : n === "lo" ? "95% low" : "95% high"]} labelFormatter={(d) => `Day ${d}`}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", fontSize: 12 }} />
                <Line dataKey="hi" stroke={SERIES[0]} strokeOpacity={0.35} strokeDasharray="3 3" dot={false} isAnimationActive={false} />
                <Line dataKey="lo" stroke={SERIES[0]} strokeOpacity={0.35} strokeDasharray="3 3" dot={false} isAnimationActive={false} />
                <Line dataKey="car" stroke={SERIES[0]} strokeWidth={2} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <p className="text-[11px] text-muted">Before costs and before the capital limits of the portfolio; dashed lines are the 95% band.</p>
        </Card>
      ) : null}
      <div className="grid gap-3 lg:grid-cols-3">
        <Card title="Signals">
          <ul className="space-y-0.5 text-[12px]">{Object.entries(r.signals).map(([k, v]) => <li key={k} className="flex justify-between gap-3"><span className="text-muted">{k.replaceAll("_", " ")}</span><span className="num">{fmtNumber(v, 0)}</span></li>)}</ul>
        </Card>
        <Card title="Signals not taken by the portfolio">
          {Object.keys(r.skipped).length ? (
            <ul className="space-y-0.5 text-[12px]">{Object.entries(r.skipped).map(([k, v]) => <li key={k} className="flex justify-between gap-3"><span className="text-muted">{k}</span><span className="num">{fmtNumber(v, 0)}</span></li>)}</ul>
          ) : <p className="text-[12px] text-muted">Every signal was traded.</p>}
        </Card>
        <Card title="Data gaps">
          {r.data_gaps.length ? (
            <ul className="space-y-0.5 text-[12px]">{r.data_gaps.map((g) => <li key={g.what} className={g.incomplete ? "text-warn" : "text-muted"}>{g.what}{g.sessions ? ` (${g.sessions} sessions)` : ""}</li>)}</ul>
          ) : <p className="text-[12px] text-muted">No gaps found in the benchmark or the event coverage for this period.</p>}
        </Card>
      </div>
      <Card title={<span>Trades <span className="font-normal text-muted">· {r.trades.length}, newest first</span></span>} bodyClassName="p-0">
        <DataTable columns={columns} rows={trades} rowKey={(t) => `${t.id}${t.entry_date}`} height={420} emptyText="No trades." />
      </Card>
      <Card title="How this test works">
        <ul className="list-disc space-y-1 pl-4 text-[12px] text-muted">
          {Object.entries(r.method).map(([k, v]) => <li key={k}><span className="font-medium text-ink capitalize">{k}:</span> {v}</li>)}
          <li><span className="font-medium text-ink">Costs used:</span> {Object.entries(r.costs).map(([k, v]) => `${k.replaceAll("_", " ")} ${fmtNumber(v, 5).replace(/\.?0+$/, "")}`).join(" · ")}</li>
          <li>Research only. Past results do not predict future returns, and nothing here is a recommendation.</li>
        </ul>
      </Card>
    </div>
  );
}
