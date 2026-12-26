import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Check, Minus, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { type Column, DataTable } from "@/components/DataTable";
import { Card, EmptyState, ErrorState, FreshnessChip } from "@/components/States";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { api, qs } from "@/lib/api";
import { fmtCount, fmtDate, fmtNumber, isNum } from "@/lib/format";
import { useWatchlists } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { signed } from "@/pages/pead/shared";
import { Dash, FormulaTip, Price, StockLinks } from "./shared";
import type { CheckKey, CheckResult, ChecklistRow, TechChecklist } from "./types";

const STAGES: Record<number, string> = { 1: "Basing", 2: "Advancing", 3: "Topping", 4: "Declining" };
const KEYS: { key: CheckKey; label: string }[] = [
  { key: "trend", label: "Above 200-day" },
  { key: "volume", label: "Higher volume" },
  { key: "industry", label: "Hot industry" },
  { key: "strength", label: "Relative strength" },
];

/** Pass or fail as an icon with a word for screen readers, then the figure behind it; "—" with the reason when unknown. */
function Result({ check, children }: { check: CheckResult; children: ReactNode }) {
  if (check.passed === null) return <Dash why={check.reason ?? "Not available"} />;
  const Icon = check.passed ? Check : X;
  return (
    <span className="inline-flex items-center gap-1.5">
      <Icon className={cn("size-3.5 shrink-0", check.passed ? "text-up" : "text-down")} aria-label={check.passed ? "Pass" : "Fail"} />
      {children}
    </span>
  );
}

const pct = (v: number | null, suffix = "%") => (isNum(v) ? signed(v, 1, suffix) : "—");

function columns(d: TechChecklist): Column<ChecklistRow>[] {
  return [
    { key: "symbol", header: "Company", unit: "text", width: 170, pinned: true, value: (r) => r.symbol,
      cell: (r) => <StockLinks symbol={r.symbol} name={r.name} isin={r.isin} /> },
    { key: "passed", header: "Passed", width: 92, tip: "How many of the four checks passed. When a check cannot be worked out, the total is smaller.",
      value: (r) => (r.known ? r.passed : null),
      cell: (r) => (r.known ? <span className="num font-semibold">{r.passed} of {r.known}</span> : <Dash why="None of the checks can be worked out" />) },
    { key: "trend", header: "Vs 200-day avg", width: 138, tip: "Passes when the close is above its 200-session average. The figure is how far above or below.",
      value: (r) => r.checks.trend.value, cell: (r) => <Result check={r.checks.trend}>{pct(r.checks.trend.value)}</Result> },
    { key: "volume", header: "Volume", width: 110, tip: <FormulaTip id="check_volume" />,
      value: (r) => r.checks.volume.value, cell: (r) => <Result check={r.checks.volume}>{isNum(r.checks.volume.value) ? `${fmtNumber(r.checks.volume.value, 2)}×` : "—"}</Result> },
    { key: "strength", header: `RS vs ${d.params.benchmark}`, width: 146, tip: <FormulaTip id="check_strength" />,
      value: (r) => r.checks.strength.value, cell: (r) => <Result check={r.checks.strength}>{pct(r.checks.strength.value, " pts")}</Result> },
    { key: "industry", header: "Industry", unit: "text", width: 430, tip: <FormulaTip id="check_industry" />,
      value: (r) => r.group?.name,
      cell: (r) => (
        <Result check={r.checks.industry}>
          <span className="truncate" title={r.group ? `${r.group.name}: ${pct(r.group.vs_benchmark, " pts")} against the Nifty 500 over 3 months` : undefined}>
            {r.group?.name}<span className="text-faint"> · {r.group?.stage ? STAGES[r.group.stage] : ""} · {pct(r.group?.vs_benchmark ?? null, " pts")}</span>
          </span>
        </Result>
      ) },
    { key: "close", header: "Close", width: 104, value: (r) => r.close, cell: (r) => <Price v={r.close} /> },
    { key: "tv", header: "Avg traded value", unit: "INR_CR", width: 140, tip: "Average traded value a day over the last 21 sessions.",
      value: (r) => r.traded_value_cr, missingReason: () => "No turnover published" },
  ];
}

export function Checklist({ watchlist, onWatchlist }: { watchlist: number | undefined; onWatchlist: (id: number | undefined) => void }) {
  const [window, setWindow] = useState("55");
  const [benchmark, setBenchmark] = useState("Nifty 50");
  const [minVolume, setMinVolume] = useState("1");
  const [least, setLeast] = useState(4);
  const [must, setMust] = useState<CheckKey[]>([]);
  const [liquid, setLiquid] = useState(true);
  const [text, setText] = useState("");
  const lists = useWatchlists();
  const q = useQuery({
    queryKey: ["technicals", "checklist", watchlist ?? null, window, benchmark, minVolume],
    queryFn: () => api<TechChecklist>(`/api/technicals/checklist${qs({ watchlist, window, benchmark, min_volume: minVolume })}`),
    placeholderData: keepPreviousData,
  });
  const d = q.data;
  const cols = useMemo(() => (d ? columns(d) : []), [d]);
  const pool = useMemo(() => (d?.rows ?? []).filter((r) => !liquid || r.liquid), [d, liquid]);
  const rows = useMemo(() => {
    const t = text.trim().toLowerCase();
    return pool.filter((r) => r.passed >= least && must.every((k) => r.checks[k].passed === true)
      && (!t || `${r.symbol} ${r.name ?? ""} ${r.group?.name ?? ""}`.toLowerCase().includes(t)));
  }, [pool, least, must, text]);

  const controls = (
    <Card bodyClassName="flex flex-wrap items-center gap-2 px-3.5 py-2">
      <Select aria-label="Which stocks" value={watchlist === undefined ? "" : String(watchlist)} className="w-[210px]"
        onChange={(e) => onWatchlist(e.target.value ? Number(e.target.value) : undefined)}>
        <option value="">All NSE ordinary shares</option>
        {(lists.data?.watchlists ?? []).map((l) => <option key={l.id} value={l.id}>Watchlist: {l.name}</option>)}
      </Select>
      <Select aria-label="Relative strength period" value={window} onChange={(e) => setWindow(e.target.value)} className="w-[170px]">
        <option value="55">Strength: 55 sessions</option>
        <option value="123">Strength: 123 sessions</option>
        <option value="252">Strength: 252 sessions</option>
      </Select>
      <Select aria-label="Compare with" value={benchmark} onChange={(e) => setBenchmark(e.target.value)} className="w-[130px]">
        <option value="Nifty 50">vs Nifty 50</option>
        <option value="Nifty 500">vs Nifty 500</option>
      </Select>
      <Select aria-label="Volume rise" value={minVolume} onChange={(e) => setMinVolume(e.target.value)} className="w-[190px]">
        <option value="1">Volume above usual</option>
        <option value="1.5">Volume above 1.5× usual</option>
        <option value="2">Volume above 2× usual</option>
      </Select>
      <label className="flex items-center gap-2 text-[12px] text-muted" title={`Average traded value of at least Rs ${d?.params.liquid_cr ?? 1} crore a day over the last 21 sessions`}>
        <Switch checked={liquid} onCheckedChange={setLiquid} label="Liquid stocks only" />
        Liquid stocks only
      </label>
      {d?.as_of ? <span className="ml-auto"><FreshnessChip label="end-of-day" date={fmtDate(d.as_of)} /></span> : null}
    </Card>
  );

  if (q.isLoading) return <div className="space-y-3">{controls}<Card><SkeletonRows rows={8} /></Card></div>;
  if (q.error) return <div className="space-y-3">{controls}<Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card></div>;
  if (!d) return null;
  if (!d.available) return <div className="space-y-3">{controls}<Card><EmptyState title="Nothing to check">{d.reason}</EmptyState></Card></div>;

  const chip = "h-7 rounded-md border px-2.5 text-[12px] font-medium";
  const on = "border-accent bg-accent-soft text-accent";
  const off = "border-line-strong bg-surface text-muted hover:text-ink";
  return (
    <div className={cn("space-y-3", q.isFetching && "opacity-80")}>
      {controls}
      <div className="flex flex-wrap items-center gap-1.5">
        <div role="radiogroup" aria-label="Checks passed" className="flex flex-wrap gap-1.5">
          {[4, 3, 2, 0].map((n) => (
            <button key={n} type="button" role="radio" aria-checked={least === n} onClick={() => setLeast(n)} className={cn(chip, least === n ? on : off)}>
              {n === 4 ? "All four" : n === 0 ? "Every stock" : `${n} or more`} <span className="num text-faint">{fmtCount(pool.filter((r) => r.passed >= n).length)}</span>
            </button>
          ))}
        </div>
        <span className="mx-1 text-[12px] text-faint">Must pass:</span>
        {KEYS.map(({ key, label }) => (
          <button key={key} type="button" aria-pressed={must.includes(key)} className={cn(chip, must.includes(key) ? on : off)}
            onClick={() => setMust((m) => (m.includes(key) ? m.filter((k) => k !== key) : [...m, key]))}>
            {label} <span className="num text-faint">{fmtCount(pool.filter((r) => r.checks[key].passed === true).length)}</span>
          </button>
        ))}
        <input value={text} onChange={(e) => setText(e.target.value)} aria-label="Find a stock or industry" placeholder="Find a stock or industry"
          className="h-7 w-[200px] rounded-md border border-line-strong bg-surface px-2 text-[12px] text-ink placeholder:text-faint focus:border-accent focus:outline-none" />
        <span className="text-[12px] text-muted">{fmtCount(rows.length)} of {fmtCount(pool.length)} shown</span>
      </div>
      <DataTable columns={cols} rows={rows} rowKey={(r) => r.isin} initialSort={{ key: "strength", desc: true }}
        height={Math.min(620, Math.max(150, rows.length * 30 + 50))} emptyText="No stock matches these choices." />
      <p className="flex flex-wrap items-center gap-x-3 px-1 text-[11.5px] text-muted">
        <span className="inline-flex items-center gap-1"><Check className="size-3 text-up" />passes</span>
        <span className="inline-flex items-center gap-1"><X className="size-3 text-down" />fails</span>
        <span className="inline-flex items-center gap-1"><Minus className="size-3" />cannot be worked out (hover for why)</span>
      </p>
      <p className="px-1 text-[11.5px] text-muted">{d.note} Source: {d.source}.</p>
    </div>
  );
}
