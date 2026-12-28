import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { FinChart } from "@/components/FinChart";
import { BasisBadge, Num } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { Basis, CompanyHeader, RatioHistoryRow, RatiosView } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { BASIS_NAME, cellText, tdBase, thBase } from "./shared";

function RowTip({ r }: { r: RatioHistoryRow }) {
  return (
    <div className="space-y-1">
      <div className="font-semibold">{r.name}</div>
      <div className="text-muted">{r.meaning}</div>
      <div><span className="text-faint">Formula: </span>{r.formula}</div>
    </div>
  );
}

function HistoryTable({ title, periods, rows, picked, onPick, basis, unitNote }: {
  title: string; periods: { period_end: string; label: string }[]; rows: RatioHistoryRow[]; picked?: string | null;
  onPick?: (r: RatioHistoryRow) => void; basis: string; unitNote?: string;
}) {
  return (
    <div className="max-h-[70vh] overflow-auto">
      <table className="w-max min-w-full border-separate border-spacing-0">
        <thead className="sticky top-0 z-20">
          <tr>
            <th scope="col" className={cn(thBase, "sticky left-0 z-30 min-w-[220px] border-r text-left")}>
              {title}{unitNote ? <span className="font-normal normal-case tracking-normal text-faint"> · {unitNote}</span> : null}
            </th>
            {periods.map((p) => (
              <th key={p.period_end} scope="col" className={cn(thBase, "text-right")} title={`Financial year ending ${p.label}`}>{p.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const on = picked === r.id;
            return (
              <tr key={r.id} onClick={onPick ? () => onPick(r) : undefined}
                className={cn("group", onPick && "cursor-pointer", on ? "bg-accent-soft" : "hover:bg-surface-2")} title={onPick ? "Click to chart this ratio" : undefined}>
                <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r text-left font-normal", on ? "bg-accent-soft" : "bg-surface group-hover:bg-surface-2")}>
                  <Tip side="right" content={<RowTip r={r} />}>
                    <span className="cursor-help underline decoration-dotted underline-offset-4">{r.name}</span>
                  </Tip>
                  <span className="ml-1.5 text-[10.5px] text-faint">{r.unit === "pct" ? "%" : r.unit === "days" ? "days" : r.unit === "INR_CR" ? "Cr" : "×"}</span>
                </th>
                {r.values.map((v, i) => (
                  <td key={periods[i]?.period_end ?? i} className={cn(tdBase, "num text-right", v === null && "dash")}
                    title={`${r.name} · FY to ${periods[i]?.label ?? ""} · ${basis}${v === null ? " · not available: an input is missing for this year" : ""}`}>
                    {cellText(v, r.unit)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function RatiosTab({ head, basis, onBasis }: { head: CompanyHeader; basis: Basis | undefined; onBasis: (b: Basis) => void }) {
  useSettings();
  const [picked, setPicked] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["ratios", head.isin, basis ?? "auto"],
    queryFn: () => api<RatiosView>(`/api/company/${head.isin}/ratios${qs({ basis })}`),
    placeholderData: keepPreviousData,
  });
  useEffect(() => setPicked(null), [head.isin]);
  const r = q.data;

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!r) return null;
  if (!r.available) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState
          title="No ratios to show"
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <RefreshButton head={head} variant="primary" label="Fetch statements now" />
              <Button asChild><Link to="/data">Import a file instead</Link></Button>
            </div>
          }
        >
          {r.reason} Ratios are calculated from the company's statements. “Fetch statements now” downloads them for this
          company straight away.
        </EmptyState>
      </div>
    );
  }

  const bases = r.bases_available ?? [];
  const basisName = BASIS_NAME[r.basis ?? "C"];
  const history = r.history;
  const chartRow = history?.rows.find((x) => x.id === picked) ?? history?.rows[0];
  const growthYears = ["1", "3", "5", "10"];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[12px] text-muted">
        {bases.length > 1 ? (
          <Segmented label="Basis" value={r.basis ?? "C"} onChange={(v) => onBasis(v)} size="md"
            options={(["C", "S"] as Basis[]).map((b) => ({ value: b, label: BASIS_NAME[b], disabled: !bases.includes(b) }))} />
        ) : (
          <span className="inline-flex items-center gap-1.5"><BasisBadge basis={r.basis} /> {basisName} only</span>
        )}
        <span>P&amp;L: {r.pl_period ?? "not loaded"}</span>
        <span>· Balance sheet: {r.bs_period ?? "not loaded"}</span>
        <span>· Cash flow: {r.cf_period ?? "not loaded"}</span>
        <span>· Source: {r.source ?? "not recorded"}</span>
        <span>· {r.years_available ?? 0} annual year{(r.years_available ?? 0) === 1 ? "" : "s"} loaded</span>
        {r.layout === "bank" ? <span>· bank / NBFC metrics</span> : null}
        {r.retrieved_at ? <span>· statements last checked {fmtDateTime(r.retrieved_at)}</span> : null}
        <RefreshButton head={head} label="Refresh ratios" className="ml-auto" />
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {(r.groups ?? []).map((g) => (
          <Card key={g.title} title={g.title}>
            <div className="text-[12.5px]">
              {g.metrics.map((m) => (
                <div key={m.id} className="flex items-baseline justify-between gap-3 border-b border-line/70 py-1.5 last:border-0">
                  <span className="text-muted">{m.name ?? m.id}</span>
                  <Num m={m} className="font-semibold" />
                </div>
              ))}
            </div>
          </Card>
        ))}
        <Card title="Growth" right={<span>compound annual, latest year</span>}>
          <table className="w-full text-[12.5px]">
            <thead>
              <tr className="text-[11px] uppercase tracking-wide text-faint">
                <th scope="col" className="pb-1 text-left font-semibold">Measure</th>
                {growthYears.map((n) => <th key={n} scope="col" className="pb-1 text-right font-semibold" title={n === "1" ? "Latest year vs the year before" : `${n}-year CAGR`}>{n}Y</th>)}
              </tr>
            </thead>
            <tbody>
              {(r.growth ?? []).map((row) => (
                <tr key={row.label} className="border-t border-line/70">
                  <th scope="row" className="py-1.5 text-left font-normal text-muted">{row.label}</th>
                  {growthYears.map((n) => {
                    const cell = row.cells[n];
                    return (
                      <td key={n} className="py-1.5 text-right">
                        <Num m={cell ? { ...cell, name: `${row.label} growth, ${n === "1" ? "1 year" : `${n}-year CAGR`}`, id: cell.formula_id, basis: r.basis, source: r.source } : undefined} colored signed />
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {r.consistency ? <p className="mt-2 border-t border-line pt-2 text-[12px] leading-relaxed text-muted">{r.consistency.text}</p> : (
            <p className="mt-2 border-t border-line pt-2 text-[12px] text-faint">Earnings consistency needs at least three years of annual profit.</p>
          )}
        </Card>
      </div>

      {history && history.periods.length ? (
        <Card title="Ratios by year" right={<span>{chartRow ? `Charted: ${chartRow.name}` : ""} · click a row to chart it</span>} bodyClassName="p-0">
          {chartRow ? (
            <div className="border-b border-line px-3.5 pb-2 pt-3">
              <FinChart kind="line" title={chartRow.name} unit={chartRow.unit} labels={history.periods.map((p) => p.label)} values={chartRow.values} height={170} />
            </div>
          ) : null}
          <HistoryTable title="Ratio" periods={history.periods} rows={history.rows} picked={chartRow?.id} onPick={(row) => setPicked(row.id)} basis={basisName} />
        </Card>
      ) : (
        <div className="rounded-xl border border-line bg-surface"><EmptyState title="No annual history loaded">{r.held_back ?? "Yearly ratios appear once annual statements are loaded."}</EmptyState></div>
      )}

      {r.dupont && r.dupont.periods.length ? (
        <Card title="DuPont analysis (5-stage)" right={<span>what drives ROE</span>} bodyClassName="p-0">
          <HistoryTable title="Driver" periods={r.dupont.periods} rows={r.dupont.rows.map((d) => ({ ...d, higher_is_better: null }))} basis={basisName} />
          <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">{r.dupont.note} Averages of opening and closing balances are used for assets and equity.</div>
        </Card>
      ) : null}

      <p className="text-[11.5px] leading-relaxed text-faint">
        Hover any figure for its formula, the inputs used, the period and the source. “—” means an input is missing or the ratio is not
        meaningful (for example P/E with a loss); the tooltip says which. Every formula is listed in the <Link to="/formulas" className="text-accent hover:underline">Formula catalogue</Link>.
      </p>
    </div>
  );
}
