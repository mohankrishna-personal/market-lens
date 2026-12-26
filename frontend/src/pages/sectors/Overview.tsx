import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { PieChart } from "lucide-react";
import { useMemo } from "react";
import { type Column, DataTable } from "@/components/DataTable";
import { Change } from "@/components/Num";
import { Card, EmptyState, ErrorState, FreshnessChip, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { DASH, fmtDate, isNum } from "@/lib/format";
import { useFormulas, useLocalState } from "@/lib/hooks";
import type { SectorsPayload, SectorSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FigureTip, MEDIAN_HOW, type PeriodKey, PERIODS, type ReturnMode, sectorReturn, signedPct, tint } from "./shared";

const MODES: { value: ReturnMode; label: string; title: string }[] = [
  { value: "absolute", label: "Absolute return", title: "Each sector's own market-cap weighted return" },
  { value: "relative", label: "Versus the market", title: "Each sector's return minus the market's: the rotation view" },
];

function benchValue(b: Record<string, number | string | null> | null | undefined, key: string): number | null {
  const v = b?.[key];
  return isNum(v) ? v : null;
}

function Heatmap({ data, mode, period, onPeriod }: { data: SectorsPayload; mode: ReturnMode; period: PeriodKey; onPeriod: (p: PeriodKey) => void }) {
  const scales = useMemo(() => {
    const out = {} as Record<PeriodKey, number>;
    for (const p of PERIODS) out[p.key] = Math.max(0, ...data.sectors.map((s) => Math.abs(sectorReturn(s, p.key, mode) ?? 0)));
    return out;
  }, [data.sectors, mode]);
  const benchName = typeof data.benchmark?.name === "string" ? data.benchmark.name : "The market";
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] border-separate border-spacing-[2px] text-[12px]">
        <caption className="sr-only">
          {mode === "relative" ? "Sector return minus the market's return" : "Sector return"} by period. Each cell prints the signed number.
        </caption>
        <thead>
          <tr>
            <th scope="col" className="px-2 py-1 text-left text-[10.5px] font-semibold uppercase tracking-wide text-muted">Sector</th>
            {PERIODS.map((p) => (
              <th key={p.key} scope="col" className="p-0">
                <button
                  type="button"
                  aria-pressed={p.key === period}
                  title={`${p.long}. Click to rank the sectors by this period below.`}
                  onClick={() => onPeriod(p.key)}
                  className={cn(
                    "h-6 w-full rounded px-2 text-right text-[10.5px] font-semibold uppercase tracking-wide",
                    p.key === period ? "bg-accent-soft text-accent" : "text-muted hover:bg-surface-2 hover:text-ink",
                  )}
                >
                  {p.label}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.sectors.map((s) => (
            <tr key={s.name}>
              <th scope="row" className="max-w-[240px] truncate px-2 py-0 text-left font-medium">
                <Link to="/sectors" search={{ name: s.name }} className="text-ink hover:text-accent hover:underline" title={`Open ${s.name}: ${s.companies} companies`}>{s.name}</Link>
              </th>
              {PERIODS.map((p) => {
                const v = sectorReturn(s, p.key, mode);
                const own = s[p.key];
                const rel = s[`${p.key}_vs_market`];
                return (
                  <td
                    key={p.key}
                    className={cn("num h-[26px] min-w-[76px] rounded px-2 text-right text-ink", p.key === period && "font-semibold")}
                    style={{ background: tint(v, scales[p.key]) }}
                    title={isNum(v)
                      ? `${s.name}, ${p.long}: ${signedPct(own)}; versus the market ${signedPct(rel)}`
                      : `${s.name}, ${p.long}: not enough price history is loaded for this period`}
                  >
                    {isNum(v) ? signedPct(v) : <span className="dash">{DASH}</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" className="px-2 pt-1.5 text-left font-medium text-muted" title="The yardstick for “versus the market”">{benchName}</th>
            {PERIODS.map((p) => {
              const v = benchValue(data.benchmark, p.key);
              return <td key={p.key} className="num px-2 pt-1.5 text-right text-muted">{isNum(v) ? signedPct(v) : <span className="dash" title="Not available for this period">{DASH}</span>}</td>;
            })}
          </tr>
          {data.nifty_500 ? (
            <tr>
              <th scope="row" className="px-2 text-left font-medium text-muted" title="The Nifty 500 index as published by NSE, for reference">Nifty 500 index</th>
              {PERIODS.map((p) => {
                const v = data.nifty_500?.[p.key];
                return <td key={p.key} className="num px-2 text-right text-muted">{isNum(v) ? signedPct(v) : <span className="dash" title="Not published for this period">{DASH}</span>}</td>;
              })}
            </tr>
          ) : null}
        </tfoot>
      </table>
    </div>
  );
}

/** Sectors ranked for one period. Bar length and the printed number carry the value; colour only repeats the sign. */
function RankedBars({ sectors, mode, period }: { sectors: SectorSummary[]; mode: ReturnMode; period: PeriodKey }) {
  const rows = sectors.map((s) => ({ name: s.name, v: sectorReturn(s, period, mode) })).filter((r): r is { name: string; v: number } => r.v !== null)
    .sort((a, b) => b.v - a.v);
  const missing = sectors.length - rows.length;
  const max = Math.max(0, ...rows.map((r) => Math.abs(r.v)));
  if (!rows.length) return <div className="py-6 text-center text-[12px] text-muted">Not enough price history is loaded for this period yet.</div>;
  return (
    <div>
      <ol className="space-y-1">
        {rows.map((r) => {
          const w = max > 0 ? (Math.abs(r.v) / max) * 50 : 0;
          return (
            <li key={r.name} className="grid grid-cols-[minmax(110px,200px)_1fr_76px] items-center gap-2 text-[12px]" title={`${r.name}: ${signedPct(r.v)}`}>
              <Link to="/sectors" search={{ name: r.name }} className="truncate text-muted hover:text-accent hover:underline">{r.name}</Link>
              <div className="relative h-3.5" aria-hidden>
                <div className="absolute inset-y-0 left-1/2 w-px bg-line-strong" />
                <div
                  className={cn("absolute inset-y-0.5", r.v >= 0 ? "rounded-r-[4px]" : "rounded-l-[4px]")}
                  style={r.v >= 0 ? { left: "50%", width: `${w}%`, background: "var(--up-fill)" } : { right: "50%", width: `${w}%`, background: "var(--down-fill)" }}
                />
              </div>
              <span className="text-right"><Change v={r.v} /></span>
            </li>
          );
        })}
      </ol>
      {missing ? <div className="mt-2 text-[11px] text-faint">{missing} sector{missing > 1 ? "s" : ""} without enough history for this period {missing > 1 ? "are" : "is"} not shown.</div> : null}
    </div>
  );
}

export function SectorsOverview() {
  const navigate = useNavigate();
  const formulas = useFormulas();
  const [mode, setMode] = useLocalState<ReturnMode>("ml.sectors.mode", "absolute");
  const [storedPeriod, setPeriod] = useLocalState<PeriodKey>("ml.sectors.period", "return_1m");
  const q = useQuery({ queryKey: ["sectors"], queryFn: () => api<SectorsPayload>("/api/sectors") });
  const data = q.data;
  const periodDef = PERIODS.find((p) => p.key === storedPeriod) ?? PERIODS[2];
  const period = periodDef.key;
  const relative = mode === "relative";

  const columns = useMemo<Column<SectorSummary>[]>(() => {
    const few = () => "Fewer than three companies in this sector have this figure";
    const median = (key: keyof SectorSummary & string, header: string, unit: string, formulaId: string, extra: Partial<Column<SectorSummary>> = {}): Column<SectorSummary> => ({
      key, header, unit, missingReason: few, tip: <FigureTip title={header} formula={formulas[formulaId]} how={MEDIAN_HOW} />, ...extra,
    });
    return [
      {
        key: "name", header: "Sector", unit: "text", width: 250, pinned: true, tip: "NSE's industry classification. Click a name to open the sector.",
        cell: (s) => <Link to="/sectors" search={{ name: s.name }} className="font-semibold text-ink hover:text-accent hover:underline">{s.name}</Link>,
      },
      { key: "companies", header: "Companies", unit: "count", width: 100, tip: "Companies classified in this sector (from the Nifty Total Market list)." },
      { key: "market_cap", header: "Market cap", unit: "INR_CR", width: 136, tip: "Total market value of the sector's companies.", missingReason: () => "No market value is loaded for this sector" },
      median("pe", "Median P/E", "x", "pe", { width: 108 }),
      {
        key: "pe_aggregate", header: "Sector P/E", unit: "x", width: 104, missingReason: () => "Needs at least three companies with profit figures and a positive total profit",
        tip: <FigureTip title="Sector P/E (whole sector)" formula={formulas.pe} how="For the sector as a whole: the total market value of its companies divided by their total net profit, profit and loss makers alike. Large companies dominate it; the median does not." />,
      },
      median("pb", "Median P/B", "x", "pb", { width: 108 }),
      median("roe", "ROE", "pct", "roe", { width: 84 }),
      median("roce", "ROCE", "pct", "roce", { width: 84 }),
      median("sales_growth", "Sales growth", "pct", "growth_yoy", { width: 116, colored: true }),
      median("profit_growth", "Profit growth", "pct", "growth_yoy", { width: 118, colored: true }),
      median("debt_to_equity", "Debt to equity", "x", "debt_to_equity", { width: 124 }),
      {
        key: "above_200dma_pct", header: "Above 200-day avg", unit: "pct", width: 146, missingReason: () => "Fewer than three companies have 200 sessions of prices loaded",
        tip: "Share of the sector's companies whose latest close is above their 200-day average price.",
      },
      median("composite_score", "Score", "score", "composite_score", { width: 84 }),
    ];
  }, [formulas]);

  if (q.isLoading) {
    return (
      <div className="space-y-3 p-4">
        <PageHeader title="Sectors" />
        <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>
      </div>
    );
  }
  if (q.isError) {
    return (
      <div className="space-y-3 p-4">
        <PageHeader title="Sectors" />
        <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>
      </div>
    );
  }
  if (!data || !data.available) {
    return (
      <div className="space-y-3 p-4">
        <PageHeader title="Sectors" />
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState icon={<PieChart className="size-5" />} title="Sectors are not available yet" action={<Button asChild><Link to="/data">Open Data Management</Link></Button>}>
            {data?.reason ?? "The sector data has not been built yet."}
          </EmptyState>
        </div>
      </div>
    );
  }

  const benchName = typeof data.benchmark?.name === "string" ? data.benchmark.name : "the market";
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Sectors"
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            {data.as_of ? <FreshnessChip label="end-of-day" date={fmtDate(data.as_of)} /> : null}
            <span><span className="num">{data.companies.toLocaleString("en-IN")}</span> companies in <span className="num">{data.sectors.length}</span> sectors, at the last close.</span>
          </span>
        }
        right={<>
          <Button asChild title="Which sectors and industries are basing, advancing, topping or declining, each with its chart"><Link to="/sectors" search={{ view: "stages" }}>Stages</Link></Button>
          <Button asChild title="Macro, commodity and production series linked to stocks"><Link to="/sectors" search={{ view: "trackers" }}>Trackers</Link></Button>
          <Segmented label="Return shown" size="md" value={mode} onChange={setMode} options={MODES} />
        </>}
      />

      <div className="grid grid-cols-1 items-start gap-3 2xl:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
        <Card
          title={relative ? "Return versus the market, by period" : "Return by period"}
          right={<span>largest sectors first · shading follows the sign and size of each number</span>}
          bodyClassName="p-2.5"
        >
          <Heatmap data={data} mode={mode} period={period} onPeriod={setPeriod} />
          <p className="mt-2 px-1 text-[11px] leading-snug text-faint">
            {relative
              ? `Each number is the sector's return minus the market's, in percentage points: + means it did better than the market, − worse. The market here is: ${benchName}.`
              : `Returns are market-cap weighted, with each company at its value when the period began. Switch to “Versus the market” to see which sectors are leading and lagging.`}
          </p>
        </Card>

        <Card
          title={relative ? `Sector rotation: ${periodDef.long} return versus the market` : `Sectors ranked by ${periodDef.long} return`}
          right={<Segmented label="Period" value={period} onChange={setPeriod} options={PERIODS.map((p) => ({ value: p.key, label: p.label, title: p.long }))} />}
        >
          <RankedBars sectors={data.sectors} mode={mode} period={period} />
        </Card>
      </div>

      <DataTable
        columns={columns}
        rows={data.sectors}
        rowKey={(s) => s.name}
        initialSort={{ key: "market_cap", desc: true }}
        onRowOpen={(s) => void navigate({ to: "/sectors", search: { name: s.name } })}
        height={data.sectors.length * 30 + 70}
        emptyText="No sectors to show."
        footer={<span>Click a column to sort. Ratios are medians of each sector's companies; “{DASH}” means fewer than three companies have the figure.</span>}
      />

      <div className="space-y-1 pb-2 text-[11px] leading-snug text-faint">
        <p>{data.note}</p>
        <p>Benchmark for “versus the market”: {benchName}.</p>
        <p>Source: {data.source}.</p>
      </div>
    </div>
  );
}
