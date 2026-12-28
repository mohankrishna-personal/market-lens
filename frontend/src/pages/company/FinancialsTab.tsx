import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { BarChart3, ChevronDown, ChevronRight, Download } from "lucide-react";
import { Fragment, type ReactNode, useEffect, useMemo, useState } from "react";
import { FinChart } from "@/components/FinChart";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, download, qs } from "@/lib/api";
import { fmtDate, statementUnit } from "@/lib/format";
import { useFormulas, useLocalState } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { Basis, CompanyHeader, Financials, Period, Statement, StatementRow } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { BASIS_NAME, cellText, Growth, tdBase, thBase } from "./shared";

type View = "annual" | "quarterly" | "ttm";
interface Options {
  yoy: boolean;
  qoq: boolean;
  common: boolean;
  cagr: boolean;
}

function PeriodTip({ p }: { p: Period }) {
  return (
    <div className="space-y-1">
      <div className="font-semibold">{p.type === "TTM" ? "Trailing twelve months" : p.fiscal ?? p.label}</div>
      {p.period_end ? <div className="text-muted">Period ending {fmtDate(p.period_end)}</div> : null}
      {p.note ? <div className="text-muted">{p.note}</div> : null}
      <div>Source: {p.sources.length ? p.sources.join(", ") : "not recorded"}</div>
      {p.filed_at ? (
        <div className="text-muted">
          {p.filed_at_basis === "estimated_lag"
            ? `Public by about ${fmtDate(p.filed_at)} (estimated from the regulatory deadline; the exact filing time is not loaded).`
            : `Filed on ${fmtDate(p.filed_at)}.`}
        </div>
      ) : null}
    </div>
  );
}

function ToggleChip({ on, onClick, children, title }: { on: boolean; onClick: () => void; children: ReactNode; title?: string }) {
  return (
    <Button variant={on ? "soft" : "outline"} size="sm" aria-pressed={on} onClick={onClick} title={title} className="h-6 px-2 text-[11.5px]">
      {children}
    </Button>
  );
}

function StatementTable({ st, periods, opts, view, basis, held, picked, onPick }: {
  st: Statement; periods: Period[]; opts: Options; view: View; basis: Basis | undefined; held: Financials["held_back"];
  picked: string | null; onPick: (row: StatementRow) => void;
}) {
  const formulas = useFormulas();
  const [open, setOpen] = useState<Set<string>>(new Set());
  const showQoq = opts.qoq && view === "quarterly";
  const showCagr = opts.cagr && view === "annual" && st.key !== "bs";

  // Schedule lines (indent > 0) hang under the row above them and start collapsed.
  const { parentOf, hasChildren } = useMemo(() => {
    const parent: Record<string, string> = {};
    const kids = new Set<string>();
    let current = "";
    for (const r of st.rows) {
      if (r.indent === 0) current = r.key;
      else if (current) {
        parent[r.key] = current;
        kids.add(current);
      }
    }
    return { parentOf: parent, hasChildren: kids };
  }, [st.rows]);

  const toggle = (key: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  const basisName = BASIS_NAME[basis ?? "C"] ?? "";

  return (
    <div className="max-h-[72vh] overflow-auto">
      <table className="w-max min-w-full border-separate border-spacing-0">
        <thead className="sticky top-0 z-20">
          <tr>
            <th scope="col" className={cn(thBase, "sticky left-0 z-30 min-w-[240px] border-r text-left")}>
              {st.title} <span className="font-normal normal-case tracking-normal text-faint">· {statementUnit()}</span>
            </th>
            {periods.map((p, i) => (
              <Fragment key={`${p.label}-${i}`}>
                <th scope="col" className={cn(thBase, "text-right")}>
                  <Tip content={<PeriodTip p={p} />} side="bottom"><span className="cursor-help">{p.label}</span></Tip>
                </th>
                {opts.yoy ? <th scope="col" className={cn(thBase, "text-right font-normal normal-case text-faint")} title="Change vs the same period a year earlier">YoY</th> : null}
                {showQoq ? <th scope="col" className={cn(thBase, "text-right font-normal normal-case text-faint")} title="Change vs the previous quarter">QoQ</th> : null}
                {opts.common && st.key !== "cf" ? (
                  <th scope="col" className={cn(thBase, "text-right font-normal normal-case text-faint")} title={`As a percentage of ${st.common_base}`}>% of {st.common_base === "sales" ? "sales" : "assets"}</th>
                ) : null}
              </Fragment>
            ))}
            {showCagr ? ["3", "5", "10"].map((n) => (
              <th key={n} scope="col" className={cn(thBase, "border-l text-right")} title={`Compound annual growth over ${n} years, ending at the latest year`}>{n}Y CAGR</th>
            )) : null}
          </tr>
        </thead>
        <tbody>
          {st.rows.map((row) => {
            const parent = parentOf[row.key];
            if (parent && !open.has(parent)) return null;
            const expandable = hasChildren.has(row.key);
            const f = formulas[row.key];
            const isPicked = picked === row.key;
            const total = row.kind === "total";
            return (
              <tr key={row.key} onClick={() => onPick(row)} className={cn("group cursor-pointer", isPicked ? "bg-accent-soft" : "hover:bg-surface-2")}
                title="Click to chart this row">
                <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r text-left font-normal", isPicked ? "bg-accent-soft" : "bg-surface group-hover:bg-surface-2", total && "font-semibold text-ink", row.kind === "pct" && "text-muted")}>
                  <span className="flex items-center gap-1" style={{ paddingLeft: row.indent * 18 }}>
                    {expandable ? (
                      <button type="button" aria-expanded={open.has(row.key)} aria-label={`${open.has(row.key) ? "Hide" : "Show"} breakdown of ${row.label}`}
                        className="-ml-1 rounded p-0.5 text-muted hover:bg-surface-3 hover:text-ink"
                        onClick={(e) => { e.stopPropagation(); toggle(row.key); }}>
                        {open.has(row.key) ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
                      </button>
                    ) : <span className="inline-block w-[14px]" />}
                    {f ? (
                      <Tip side="right" content={<div className="space-y-1"><div className="font-semibold">{f.name}</div><div className="text-muted">{f.meaning}</div><div><span className="text-faint">Formula: </span>{f.formula}</div>{f.notes ? <div className="text-faint">{f.notes}</div> : null}</div>}>
                        <span className="cursor-help underline decoration-dotted underline-offset-4">{row.label}</span>
                      </Tip>
                    ) : row.label}
                    {isPicked ? <BarChart3 className="size-3 text-accent" aria-label="Charted" /> : null}
                  </span>
                </th>
                {periods.map((p, i) => {
                  const v = row.values[i];
                  const src = p.sources.length ? p.sources.join(", ") : "not recorded";
                  const base = `${row.label} · ${p.type === "TTM" ? "TTM" : p.label} · ${basisName} · source: ${src}`;
                  // Yearly sales held back as wrong: say so on the sales line and on the margin worked out from it.
                  const why = held && p.type === "A" && (held.scope === "all" || row.key === "revenue" || row.key === "opm")
                    ? held.reason : "not reported by the loaded source for this period";
                  return (
                    <Fragment key={`${p.label}-${i}`}>
                      <td className={cn(tdBase, "num text-right", total && "font-semibold", row.kind === "pct" && "text-muted", v === null && "dash")}
                        title={v === null ? `${base} · ${why}` : base}>
                        {cellText(v, row.unit)}
                      </td>
                      {opts.yoy ? <td className={cn(tdBase, "text-right text-[11.5px]")}>{row.yoy ? <Growth v={row.yoy[i]} /> : null}</td> : null}
                      {showQoq ? <td className={cn(tdBase, "text-right text-[11.5px]")}>{row.qoq ? <Growth v={row.qoq[i]} reason="Needs the previous quarter with a positive base" /> : null}</td> : null}
                      {opts.common && st.key !== "cf" ? (
                        <td className={cn(tdBase, "num text-right text-[11.5px] text-muted")} title={`${row.label} as a percentage of ${st.common_base}, ${p.label}`}>
                          {row.common ? cellText(row.common[i], "pct") : ""}
                        </td>
                      ) : null}
                    </Fragment>
                  );
                })}
                {showCagr ? ["3", "5", "10"].map((n) => (
                  <td key={n} className={cn(tdBase, "border-l text-right text-[11.5px]")}>
                    {row.cagr ? <Growth v={row.cagr[n]} reason={`Needs ${Number(n) + 1} years of annual data with positive start and end values`} /> : null}
                  </td>
                )) : null}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function FinancialsTab({ head, basis, onBasis }: { head: CompanyHeader; basis: Basis | undefined; onBasis: (b: Basis) => void }) {
  useSettings();
  const [view, setView] = useLocalState<View>("ml.fin.view", "annual");
  const [opts, setOpts] = useLocalState<Options>("ml.fin.opts", { yoy: false, qoq: false, common: false, cagr: true });
  const [picked, setPicked] = useState<{ stmt: string; key: string } | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["financials", head.isin, basis ?? "auto", view],
    queryFn: () => api<Financials>(`/api/company/${head.isin}/financials${qs({ basis, view })}`),
    placeholderData: keepPreviousData,
  });
  useEffect(() => setPicked(null), [head.isin]);
  const fin = q.data;
  const symbol = head.nse_symbol ?? head.bse_code ?? head.isin;

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!fin) return null;
  if (!fin.available) {
    const others = fin.bases_available ?? [];
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No statements to show"
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              {others.length ? <Button onClick={() => onBasis(others[0])}>Show {BASIS_NAME[others[0]].toLowerCase()}</Button> : null}
              <RefreshButton head={head} variant="primary" label="Fetch statements now" />
              <Button asChild><Link to="/data">Import a file instead</Link></Button>
            </div>
          }>
          {fin.reason}
        </EmptyState>
      </div>
    );
  }

  const periods = fin.periods ?? [];
  const statements = fin.statements ?? [];
  const bases = fin.bases_available ?? [];
  const activeBasis = fin.basis;
  const defaultPick = statements[0]?.rows[0] ? { stmt: statements[0].key, key: statements[0].rows[0].key } : null;
  const pick = picked && statements.some((s) => s.key === picked.stmt && s.rows.some((r) => r.key === picked.key)) ? picked : defaultPick;
  const labels = periods.map((p) => p.label);

  const onExport = async () => {
    setExporting(true);
    setExportError(null);
    try {
      await download(`/api/company/${head.isin}/export.xlsx${qs({ basis: activeBasis })}`, `${symbol}_financials.xlsx`);
    } catch (e) {
      setExportError(e instanceof Error ? e.message : "Export failed.");
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Period view" value={view} onChange={setView} size="md"
          options={[
            { value: "annual", label: "Annual" },
            { value: "quarterly", label: "Quarterly" },
            { value: "ttm", label: "Annual + TTM", title: "Annual history with a trailing-twelve-months column (sum of the last four quarters for P&L; latest balance sheet)" },
          ]} />
        {bases.length > 1 ? (
          <Segmented label="Basis" value={activeBasis ?? "C"} onChange={(v) => onBasis(v)} size="md"
            options={(["C", "S"] as Basis[]).map((b) => ({ value: b, label: BASIS_NAME[b], disabled: !bases.includes(b) }))} />
        ) : (
          <span className="inline-flex items-center gap-1.5 text-[12px] text-muted">
            <BasisBadge basis={activeBasis} /> {BASIS_NAME[activeBasis ?? "C"]} only
          </span>
        )}
        <div className="flex flex-wrap items-center gap-1.5">
          <ToggleChip on={opts.yoy} onClick={() => setOpts({ ...opts, yoy: !opts.yoy })} title="Show year-on-year growth beside each period">YoY %</ToggleChip>
          {view === "quarterly" ? <ToggleChip on={opts.qoq} onClick={() => setOpts({ ...opts, qoq: !opts.qoq })} title="Show quarter-on-quarter growth beside each quarter">QoQ %</ToggleChip> : null}
          <ToggleChip on={opts.common} onClick={() => setOpts({ ...opts, common: !opts.common })} title="Common size: P&L as % of sales, balance sheet as % of total assets">Common size</ToggleChip>
          {view === "annual" ? <ToggleChip on={opts.cagr} onClick={() => setOpts({ ...opts, cagr: !opts.cagr })} title="3, 5 and 10-year compound growth columns">CAGR</ToggleChip> : null}
        </div>
        <div className="ml-auto flex items-center gap-2 text-[11.5px] text-muted">
          <span>{statementUnit()} · {fin.layout === "bank" ? "bank / NBFC layout" : "standard layout"} · source: {fin.source ?? "not recorded"}{q.isFetching ? " · updating…" : ""}</span>
          <Button onClick={onExport} disabled={exporting}><Download />{exporting ? "Exporting…" : "Export to Excel"}</Button>
        </div>
      </div>
      {exportError ? <div className="text-[12px] text-down">Export failed: {exportError}</div> : null}
      {periods.length === 0 ? (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState title={`No ${view === "quarterly" ? "quarterly" : "annual"} periods loaded`}>
            {view !== "quarterly" && fin.held_back
              ? `${fin.held_back.reason} The quarterly results are not affected.`
              : `The loaded source has no ${view === "quarterly" ? "quarterly results" : "annual statements"} for this company on a ${BASIS_NAME[activeBasis ?? "C"].toLowerCase()} basis.`}
          </EmptyState>
        </div>
      ) : null}

      {periods.length ? statements.map((st) => {
        const row = pick && pick.stmt === st.key ? st.rows.find((r) => r.key === pick.key) : undefined;
        return (
          <Card key={st.key} title={st.title} right={<span>{row ? `Charted: ${row.label}` : "Click a row to chart it"}</span>} bodyClassName="p-0">
            {row ? (
              <div className="border-b border-line px-3.5 pb-2 pt-3">
                <FinChart title={row.label} unit={row.unit} labels={labels} values={row.values} />
              </div>
            ) : null}
            <StatementTable st={st} periods={periods} opts={opts} view={view} basis={activeBasis} held={fin.held_back} picked={row ? row.key : null}
              onPick={(r) => setPicked({ stmt: st.key, key: r.key })} />
          </Card>
        );
      }) : null}

      {fin.notes?.length ? (
        <ul className="list-disc space-y-0.5 pl-5 text-[11.5px] leading-relaxed text-faint">
          {fin.notes.map((n) => <li key={n}>{n}</li>)}
          <li>“—” means the loaded source did not report that line for that period. It is never treated as zero.</li>
        </ul>
      ) : (
        <p className="text-[11.5px] text-faint">“—” means the loaded source did not report that line for that period. It is never treated as zero.</p>
      )}
    </div>
  );
}
