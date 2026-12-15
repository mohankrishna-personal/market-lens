import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, PieChart } from "lucide-react";
import { type ReactNode, useMemo } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { type Column, DataTable } from "@/components/DataTable";
import { Card, EmptyState, ErrorState, FreshnessChip, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, fmtUnit, isNum } from "@/lib/format";
import { useFields, useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { SectorDetail, SectorSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FieldTip, isSignedField } from "../screener/shared";
import { FigureTip, MEDIAN_HOW, PERIODS, signedPct } from "./shared";

type Row = SectorDetail["rows"][number];
type Series = NonNullable<SectorDetail["index_series"]>;

const LENDER_BLANKS = new Set(["roce", "opm", "npm", "debt_to_equity"]);
const KIND_NAME: Record<string, string> = { bank: "Bank", nbfc: "NBFC", insurance: "Insurer" };
const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-right text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "num whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-right text-[12.5px]";

function Figure({ label, value, unit, tip, reason }: { label: string; value: number | null; unit: string; tip: ReactNode; reason: string }) {
  return (
    <Tip content={tip}>
      <div className="rounded-lg bg-surface-2 px-3 py-2" tabIndex={0}>
        <div className="text-[11px] text-muted">{label}</div>
        <div className="num mt-0.5 text-[15px] font-semibold text-ink">
          {isNum(value) ? fmtUnit(value, unit) : <span className="dash" title={reason}>{DASH}</span>}
        </div>
      </div>
    </Tip>
  );
}

function ReturnsTable({ s, benchmark }: { s: SectorSummary; benchmark: Record<string, number | null> }) {
  const cell = (v: number | null | undefined, why: string) => (isNum(v) ? signedPct(v) : <span className="dash" title={why}>{DASH}</span>);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[560px] border-separate border-spacing-0">
        <caption className="sr-only">Returns of the sector, the market and the sector index by period</caption>
        <thead>
          <tr>
            <th scope="col" className={cn(th, "text-left")}>Return</th>
            {PERIODS.map((p) => <th key={p.key} scope="col" className={th} title={p.long}>{p.label}</th>)}
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row" className={cn(td, "text-left font-semibold text-ink")} title="Market-cap weighted return of the sector's companies">This sector</th>
            {PERIODS.map((p) => <td key={p.key} className={cn(td, "font-semibold text-ink")}>{cell(s[p.key], "Not enough price history for this period")}</td>)}
          </tr>
          <tr>
            <th scope="row" className={cn(td, "text-left text-muted")} title="Market-cap weighted return of every classified company">The market</th>
            {PERIODS.map((p) => <td key={p.key} className={cn(td, "text-muted")}>{cell(benchmark[p.key], "Not available for this period")}</td>)}
          </tr>
          <tr>
            <th scope="row" className={cn(td, "text-left text-muted")} title="The sector's return minus the market's, in percentage points">Versus the market</th>
            {PERIODS.map((p) => {
              const v = s[`${p.key}_vs_market`];
              return (
                <td key={p.key} className={td}>
                  {isNum(v) ? <span className={v > 0 ? "text-up" : v < 0 ? "text-down" : undefined}>{v > 0 ? "▲ " : v < 0 ? "▼ " : ""}{signedPct(v)}</span>
                    : <span className="dash" title="Not enough price history for this period">{DASH}</span>}
                </td>
              );
            })}
          </tr>
          {s.index ? (
            <tr>
              <th scope="row" className={cn(td, "text-left text-muted")} title="The NSE index that tracks this sector, as published">{s.index}</th>
              {PERIODS.map((p) => (
                <td key={p.key} className={cn(td, "text-muted")}>
                  {cell(s.index_returns?.[p.key], p.key === "change_pct" ? "The one-day change of the index is not part of this table" : "Not enough index history for this period")}
                </td>
              ))}
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}

function IndexTip({ active, payload, series }: { active?: boolean; payload?: { payload?: Series["points"][number] }[]; series: Series }) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="text-muted">{fmtDate(p.d)}</div>
      <div className="grid grid-cols-[auto_auto] gap-x-3">
        <span className="flex items-center gap-1.5 text-ink"><span className="h-0.5 w-3 rounded" style={{ background: "var(--s1)" }} />{series.index}</span>
        <span className="num text-right font-semibold text-ink">{fmtNumber(p.sector, 1)}</span>
        <span className="flex items-center gap-1.5 text-ink"><span className="h-0.5 w-3 rounded" style={{ background: "var(--s2)" }} />{series.benchmark}</span>
        <span className="num text-right font-semibold text-ink">{isNum(p.benchmark) ? fmtNumber(p.benchmark, 1) : DASH}</span>
      </div>
    </div>
  );
}

/** The sector index against the broad market, both rebased to 100 at the first date, on one axis. */
function IndexChart({ series }: { series: Series }) {
  const pts = series.points;
  const first = pts[0];
  const last = pts[pts.length - 1];
  const lastBench = [...pts].reverse().find((p) => isNum(p.benchmark));
  if (!first || !last) return <div className="py-6 text-center text-[12px] text-muted">No index history to draw.</div>;
  const summary = `${series.index} ${fmtNumber(last.sector, 1)}${lastBench ? `, ${series.benchmark} ${fmtNumber(lastBench.benchmark, 1)}` : ""} on ${fmtDate(last.d)}`;
  return (
    <figure className="m-0">
      <div className="mb-1.5 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px] text-ink">
        <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 rounded" style={{ background: "var(--s1)" }} aria-hidden />{series.index} <span className="num font-semibold">{fmtNumber(last.sector, 1)}</span></span>
        <span className="flex items-center gap-1.5">
          <span className="h-0.5 w-4 rounded" style={{ background: "var(--s2)" }} aria-hidden />{series.benchmark}{" "}
          <span className="num font-semibold">{lastBench ? fmtNumber(lastBench.benchmark, 1) : <span className="dash" title="No benchmark value on these dates">{DASH}</span>}</span>
        </span>
        <span className="text-faint">latest values, {fmtDate(last.d)}</span>
      </div>
      <div style={{ height: 240 }} role="img" aria-label={`${series.index} against ${series.benchmark}, both rebased to 100 on ${fmtDate(first.d)}. ${summary}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={pts} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="d" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }}
              tickFormatter={(d: string) => fmtDate(d, false)} interval="preserveStartEnd" minTickGap={56} />
            <YAxis width={44} domain={["auto", "auto"]} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false}
              tickFormatter={(v: number) => fmtNumber(v, 0)} />
            <ReferenceLine y={100} stroke="var(--border-strong)" strokeDasharray="3 3" />
            <Tooltip cursor={{ stroke: "var(--border-strong)" }} content={<IndexTip series={series} />} isAnimationActive={false} />
            <Line type="linear" dataKey="benchmark" name={series.benchmark} stroke="var(--s2)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />
            <Line type="linear" dataKey="sector" name={series.index} stroke="var(--s1)" strokeWidth={2} dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-1 text-[11px] leading-snug text-faint">
        Both lines are rebased to 100 on {fmtDate(first.d)}, so they show the change since that day (110 means up 10%). The dashed line marks the
        starting level. Index values as published by NSE at each close.
      </figcaption>
    </figure>
  );
}

export function SectorDetailView({ name }: { name: string }) {
  useSettings();
  const navigate = useNavigate();
  const fields = useFields();
  const formulas = useFormulas();
  const q = useQuery({ queryKey: ["sector", name], queryFn: () => api<SectorDetail>(`/api/sectors/${encodeURIComponent(name)}`) });
  const data = q.data;

  const columns = useMemo<Column<Row>[]>(() => {
    if (!data?.available) return [];
    const cols: Column<Row>[] = [
      {
        key: "symbol", header: "Symbol", unit: "text", width: 168, pinned: true, tip: "Click to open the company.",
        cell: (r) => (
          <span className="flex items-center gap-1.5">
            <Link to="/company/$id" params={{ id: r.isin }} className="font-semibold text-ink hover:text-accent hover:underline">{r.symbol}</Link>
            {typeof r.financial_kind === "string" && r.financial_kind ? <Badge tone="accent">{KIND_NAME[r.financial_kind] ?? r.financial_kind}</Badge> : null}
          </span>
        ),
      },
      {
        key: "name", header: "Name", unit: "text", width: 250, tip: "Company name. Click to open the company.",
        cell: (r) => <Link to="/company/$id" params={{ id: r.isin }} className="text-ink hover:text-accent hover:underline" tabIndex={-1}>{r.name}</Link>,
      },
      { key: "industry", header: "Sub-industry", unit: "text", width: 220, tip: "The finer industry group within this sector." },
    ];
    for (const key of data.columns) {
      const f = fields.byKey[key];
      const header = f?.name ?? key.replace(/_/g, " ");
      cols.push({
        key, header, unit: f ? (f.kind === "text" ? "text" : f.unit) : "x", width: Math.max(98, Math.min(170, header.length * 7.6 + 34)),
        tip: f ? <FieldTip field={f} formulas={formulas} /> : header, colored: f ? isSignedField(f) : false,
        missingReason: (r) => (typeof r.financial_kind === "string" && r.financial_kind && LENDER_BLANKS.has(key)
          ? "Not comparable for banks and other lenders, so it is left blank"
          : "Not available for this company: an input is missing or the figure does not apply"),
      });
    }
    return cols;
  }, [data, fields.byKey, formulas]);

  const back = (
    <Link to="/sectors" search={{}} className="mb-2 inline-flex items-center gap-1 text-[12px] text-accent hover:underline">
      <ArrowLeft className="size-3.5" /> All sectors
    </Link>
  );

  if (q.isLoading) {
    return (
      <div className="p-4">
        {back}
        <PageHeader title={name} />
        <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>
      </div>
    );
  }
  if (q.isError) {
    return (
      <div className="p-4">
        {back}
        <PageHeader title={name} />
        <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>
      </div>
    );
  }
  if (!data || !data.available) {
    return (
      <div className="p-4">
        {back}
        <PageHeader title={name} />
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState icon={<PieChart className="size-5" />} title="This sector cannot be shown" action={<Button asChild><Link to="/sectors" search={{}}>See all sectors</Link></Button>}>
            {data?.reason ?? "No data is available for this sector."}
          </EmptyState>
        </div>
      </div>
    );
  }

  const s = data.summary;
  const few = "Fewer than three companies in this sector have this figure";
  const medianTip = (title: string, id: string) => <FigureTip title={title} formula={formulas[id]} how={MEDIAN_HOW} />;
  return (
    <div className="p-4">
      {back}
      <div className="space-y-3">
        <PageHeader
          title={data.name}
          subtitle={
            <span className="flex flex-wrap items-center gap-2">
              {data.as_of ? <FreshnessChip label="end-of-day" date={fmtDate(data.as_of)} /> : null}
              <span><span className="num">{s.companies.toLocaleString("en-IN")}</span> companies{s.index ? <> · tracked by the {s.index} index</> : <> · no NSE sector index tracks this group</>}</span>
            </span>
          }
        />

        <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
          <Figure label="Market cap" value={s.market_cap} unit="INR_CR" reason="No market value is loaded" tip="Total market value of the sector's companies." />
          <Figure label="Median P/E" value={s.pe} unit="x" reason={few} tip={medianTip("Median P/E", "pe")} />
          <Figure label="Sector P/E" value={s.pe_aggregate} unit="x" reason="Needs at least three companies with profit figures and a positive total profit"
            tip={<FigureTip title="Sector P/E (whole sector)" formula={formulas.pe} how="Total market value of the sector's companies divided by their total net profit, profit and loss makers alike." />} />
          <Figure label="Median P/B" value={s.pb} unit="x" reason={few} tip={medianTip("Median P/B", "pb")} />
          <Figure label="ROE" value={s.roe} unit="pct" reason={few} tip={medianTip("ROE", "roe")} />
          <Figure label="ROCE" value={s.roce} unit="pct" reason={few} tip={medianTip("ROCE", "roce")} />
          <Figure label="Sales growth" value={s.sales_growth} unit="pct" reason={few} tip={medianTip("Sales growth (1 year)", "growth_yoy")} />
          <Figure label="Profit growth" value={s.profit_growth} unit="pct" reason={few} tip={medianTip("Profit growth (1 year)", "growth_yoy")} />
          <Figure label="Debt to equity" value={s.debt_to_equity} unit="x" reason={few} tip={medianTip("Debt to equity", "debt_to_equity")} />
          <Figure label="Operating margin" value={s.opm} unit="pct" reason={few} tip={medianTip("Operating margin", "opm")} />
          <Figure label="Above 200-day avg" value={s.above_200dma_pct} unit="pct" reason="Fewer than three companies have 200 sessions of prices loaded"
            tip="Share of the sector's companies whose latest close is above their 200-day average price." />
          <Figure label="Composite score" value={s.composite_score} unit="score" reason={few} tip={medianTip("Composite score", "composite_score")} />
        </div>

        <div className="grid grid-cols-1 items-start gap-3 2xl:grid-cols-2">
          <Card title="Returns" bodyClassName="p-0" right={<span>sector returns are market-cap weighted</span>}>
            <ReturnsTable s={s} benchmark={data.benchmark} />
          </Card>
          {data.index_series ? (
            <Card title={`${data.index_series.index} against ${data.index_series.benchmark}`} right={<span>both rebased to 100</span>}>
              <IndexChart series={data.index_series} />
            </Card>
          ) : (
            <Card title="Sector index">
              <div className="py-4 text-center text-[12px] leading-snug text-muted">
                {s.index ? `Not enough history of the ${s.index} index is loaded to draw it against the Nifty 500 yet.` : "NSE publishes no index for this sector, so there is no index chart."}
              </div>
            </Card>
          )}
        </div>

        <Card title="Sub-industries" bodyClassName="p-0" right={<span>{data.sub_industries.length} groups, largest first</span>}>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] border-separate border-spacing-0">
              <thead>
                <tr>
                  <th scope="col" className={cn(th, "text-left")}>Sub-industry</th>
                  <th scope="col" className={th}>Companies</th>
                  <th scope="col" className={th}>Market cap</th>
                  <th scope="col" className={th} title="Median of the group's companies (at least three)">Median P/E</th>
                  <th scope="col" className={th} title="Median of the group's companies (at least three)">Median ROCE</th>
                  <th scope="col" className={th} title="Market-cap weighted">1Y return</th>
                </tr>
              </thead>
              <tbody>
                {data.sub_industries.map((g) => (
                  <tr key={g.name} className="hover:bg-surface-2">
                    <th scope="row" className={cn(td, "text-left font-medium text-ink")}>{g.name}</th>
                    <td className={td}>{g.companies.toLocaleString("en-IN")}</td>
                    <td className={td}>{isNum(g.market_cap) ? fmtUnit(g.market_cap, "INR_CR") : <span className="dash" title="No market value is loaded">{DASH}</span>}</td>
                    <td className={td}>{isNum(g.pe) ? fmtUnit(g.pe, "x") : <span className="dash" title="Fewer than three companies in this group have a P/E">{DASH}</span>}</td>
                    <td className={td}>{isNum(g.roce) ? fmtUnit(g.roce, "pct") : <span className="dash" title="Fewer than three companies in this group have a ROCE">{DASH}</span>}</td>
                    <td className={td}>
                      {isNum(g.return_1y) ? <span className={g.return_1y > 0 ? "text-up" : g.return_1y < 0 ? "text-down" : undefined}>{signedPct(g.return_1y, 1)}</span>
                        : <span className="dash" title="Not enough price history">{DASH}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <div>
          <div className="mb-1.5 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-[13px] font-semibold text-ink">Companies in this sector</h2>
            <span className="text-[11.5px] text-muted">{data.rows.length.toLocaleString("en-IN")} companies, largest first. Click a column to sort.</span>
          </div>
          {fields.isLoading ? (
            <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={8} /></div>
          ) : fields.isError ? (
            <div className="rounded-xl border border-line bg-surface"><ErrorState error={fields.error} retry={() => fields.refetch()} /></div>
          ) : (
            <DataTable
              columns={columns}
              rows={data.rows}
              rowKey={(r) => r.isin}
              initialSort={{ key: "market_cap", desc: true }}
              onRowOpen={(r) => void navigate({ to: "/company/$id", params: { id: r.isin } })}
              height={Math.min(data.rows.length, 20) * 30 + 70}
              emptyText="No companies are classified in this sector."
              footer={<span>{data.note}</span>}
            />
          )}
        </div>
      </div>
    </div>
  );
}
