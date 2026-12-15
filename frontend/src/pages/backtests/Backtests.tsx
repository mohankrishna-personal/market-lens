import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { FlaskConical, Play, Save, Trash2 } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, post, put } from "@/lib/api";
import { fmtDate, fmtNumber, isNum } from "@/lib/format";
import type { BacktestDefaults, BacktestResult, BacktestRunSummary, SavedStrategy } from "@/lib/types";
import { cn } from "@/lib/utils";
import { TIMING } from "../pead/shared";
import { Report } from "./Report";

type Spec = Record<string, any>;
type Kind = "pead" | "momentum";

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v)) as T;
}

function Field({ label, hint, children, className }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block space-y-1 text-[12px]", className)} title={hint}>
      <span className="text-muted">{label}</span>
      {children}
    </label>
  );
}

function NumIn({ value, onChange, label, step = "any", placeholder }: {
  value: number | null | undefined; onChange: (v: number | null) => void; label: string; step?: string; placeholder?: string;
}) {
  return (
    <Input type="number" step={step} aria-label={label} placeholder={placeholder ?? "off"} value={isNum(value) ? String(value) : ""}
      onChange={(e) => onChange(e.target.value.trim() === "" ? null : Number(e.target.value))} />
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-2 border-t border-line pt-2.5">
      <legend className="pr-2 text-[11px] font-semibold uppercase tracking-wide text-faint">{title}</legend>
      {children}
    </fieldset>
  );
}

function Editor({ spec, setSpec, defaults }: { spec: Spec; setSpec: (s: Spec) => void; defaults: BacktestDefaults }) {
  const set = (path: string[], v: unknown) => {
    const next = clone(spec);
    let o = next;
    for (const k of path.slice(0, -1)) o = o[k] ??= {};
    o[path[path.length - 1]] = v;
    setSpec(next);
  };
  const f = spec.filters ?? {};
  const r = spec.rules ?? {};
  const p = spec.portfolio ?? {};
  const c = { ...defaults.costs, ...(spec.costs ?? {}) };
  const closeOnly = spec.entry === "open" && (isNum(f.vol_ratio_min) || isNum(f.day0_ret_min));
  return (
    <div className="space-y-3">
      {spec.kind === "pead" ? (
        <>
          <Section title="Which results">
            <Field label="Surprise rule">
              <Segmented label="Surprise rule" value={f.sue_rule ?? "threshold"} onChange={(v) => set(["filters", "sue_rule"], v)} options={[
                { value: "threshold", label: "SUE threshold", title: "Fixed SUE limits you choose" },
                { value: "rolling_top_decile", label: "Rolling top %", title: "SUE in the top X% of results from the previous year (breakpoints from earlier events only)" }]} />
            </Field>
            {f.sue_rule === "rolling_top_decile" ? (
              <div className="grid grid-cols-3 gap-2">
                <Field label="Top %"><NumIn label="Top percent" value={f.rolling_top_pct} onChange={(v) => set(["filters", "rolling_top_pct"], v)} /></Field>
                <Field label="Look back (days)"><NumIn label="Lookback days" value={f.rolling_lookback_days} onChange={(v) => set(["filters", "rolling_lookback_days"], v)} /></Field>
                <Field label="Min. earlier events"><NumIn label="Minimum earlier events" value={f.rolling_min_events} onChange={(v) => set(["filters", "rolling_min_events"], v)} /></Field>
              </div>
            ) : (
              <div className="grid grid-cols-2 gap-2">
                <Field label="SUE at least"><NumIn label="SUE at least" value={f.sue_min} onChange={(v) => set(["filters", "sue_min"], v)} /></Field>
                <Field label="SUE at most"><NumIn label="SUE at most" value={f.sue_max} onChange={(v) => set(["filters", "sue_max"], v)} /></Field>
              </div>
            )}
            <div className="grid grid-cols-2 gap-2">
              <Field label="Sales growth YoY ≥ %"><NumIn label="Sales growth at least" value={f.rev_yoy_min} onChange={(v) => set(["filters", "rev_yoy_min"], v)} /></Field>
              <Field label="PAT growth YoY ≥ %"><NumIn label="PAT growth at least" value={f.pat_yoy_min} onChange={(v) => set(["filters", "pat_yoy_min"], v)} /></Field>
              <Field label="ROCE ≥ % (last filed year)"><NumIn label="ROCE at least" value={f.roce_min} onChange={(v) => set(["filters", "roce_min"], v)} /></Field>
              <Field label="Market cap range (Rs cr)">
                <div className="flex gap-1"><NumIn label="Market cap at least" placeholder="min" value={f.mcap_min_cr} onChange={(v) => set(["filters", "mcap_min_cr"], v)} />
                  <NumIn label="Market cap at most" placeholder="max" value={f.mcap_max_cr} onChange={(v) => set(["filters", "mcap_max_cr"], v)} /></div>
              </Field>
              <Field label="Gap at Day 0 open, % range" hint="Known at the open; results filed during market hours have no meaningful gap and drop out">
                <div className="flex gap-1"><NumIn label="Gap at least" placeholder="min" value={f.gap_min} onChange={(v) => set(["filters", "gap_min"], v)} />
                  <NumIn label="Gap at most" placeholder="max" value={f.gap_max} onChange={(v) => set(["filters", "gap_max"], v)} /></div>
              </Field>
              <Field label="Day 0 volume ≥ × average" hint="Only known at the Day 0 close"><NumIn label="Day 0 volume ratio at least" value={f.vol_ratio_min} onChange={(v) => set(["filters", "vol_ratio_min"], v)} /></Field>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted">
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={Boolean(f.margin_expansion)} onChange={(e) => set(["filters", "margin_expansion"], e.target.checked)} />EBITDA margin up YoY</label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={Boolean(f.exclude_lenders)} onChange={(e) => set(["filters", "exclude_lenders"], e.target.checked)} />Leave out banks and NBFCs</label>
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-muted">
              <span>Filing time:</span>
              {(Object.keys(TIMING) as (keyof typeof TIMING)[]).map((k) => (
                <label key={k} className="flex items-center gap-1" title={TIMING[k].note}>
                  <input type="checkbox" checked={(f.timing ?? []).includes(k)}
                    onChange={(e) => set(["filters", "timing"], e.target.checked ? [...(f.timing ?? []), k] : (f.timing ?? []).filter((t: string) => t !== k))} />
                  {TIMING[k].label}
                </label>
              ))}
              <span className="text-faint">(none ticked = all)</span>
            </div>
          </Section>
          <Section title="Entry and exit">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Enter at">
                <Segmented label="Entry" value={spec.entry} onChange={(v) => set(["entry"], v)} options={[
                  { value: "open", label: "Day 0 open", title: "Results filed during market hours wait for the Day +1 open" }, { value: "close", label: "Day 0 close" }]} />
              </Field>
              <Field label="Hold for (sessions, 1-120)"><NumIn label="Holding sessions" step="1" value={spec.hold_sessions} onChange={(v) => set(["hold_sessions"], v)} /></Field>
            </div>
            {closeOnly ? <p className="rounded bg-warn-soft px-2 py-1 text-[11.5px] text-warn">Day 0 volume and return are only known at the close: switch entry to the Day 0 close or remove that condition.</p> : null}
          </Section>
        </>
      ) : (
        <Section title="Selection (every NSE equity, including ones that later stopped trading)">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Rank on return over (sessions)"><NumIn label="Lookback sessions" step="1" value={r.lookback_sessions} onChange={(v) => set(["rules", "lookback_sessions"], v)} /></Field>
            <Field label="Skipping the latest (sessions)"><NumIn label="Skip sessions" step="1" value={r.skip_sessions} onChange={(v) => set(["rules", "skip_sessions"], v)} /></Field>
            <Field label="Hold the top"><NumIn label="Top N" step="1" value={r.top_n} onChange={(v) => set(["rules", "top_n"], v)} /></Field>
            <Field label="Rebalance every (sessions)"><NumIn label="Rebalance sessions" step="1" value={r.rebalance_sessions} onChange={(v) => set(["rules", "rebalance_sessions"], v)} /></Field>
            <Field label="Traded value ≥ Rs cr / day (20-day avg)"><NumIn label="Minimum traded value" value={r.min_adv_cr} onChange={(v) => set(["rules", "min_adv_cr"], v)} /></Field>
            <Field label="Price above its N-day average"><NumIn label="Moving average days" step="1" value={r.above_sma} onChange={(v) => set(["rules", "above_sma"], v)} /></Field>
            <Field label="Price at least (Rs)"><NumIn label="Minimum price" value={r.min_price} onChange={(v) => set(["rules", "min_price"], v)} /></Field>
          </div>
        </Section>
      )}
      <Section title="Portfolio">
        <div className="grid grid-cols-2 gap-2">
          <Field label="Starting capital (Rs)"><NumIn label="Capital" value={p.capital} onChange={(v) => set(["portfolio", "capital"], v)} /></Field>
          {spec.kind === "pead" ? <Field label="Maximum positions"><NumIn label="Maximum positions" step="1" value={p.max_positions} onChange={(v) => set(["portfolio", "max_positions"], v)} /></Field> : <div />}
          <Field label="Position size, % of equity"><NumIn label="Position size" value={p.position_pct} onChange={(v) => set(["portfolio", "position_pct"], v)} /></Field>
          <Field label="Cap per position, % of equity"><NumIn label="Maximum allocation" value={p.max_alloc_pct} onChange={(v) => set(["portfolio", "max_alloc_pct"], v)} /></Field>
          <Field label="Cap, % of 20-day traded value" hint="Keeps orders small relative to what trades in the stock"><NumIn label="Liquidity cap" value={p.adv_cap_pct} onChange={(v) => set(["portfolio", "adv_cap_pct"], v)} /></Field>
          <Field label="Stop-loss, % below entry" hint="Checked on the close, sold at the next open"><NumIn label="Stop-loss" value={p.stop_loss_pct} onChange={(v) => set(["portfolio", "stop_loss_pct"], v)} /></Field>
        </div>
      </Section>
      <Section title="Period and benchmark">
        <div className="grid grid-cols-3 gap-2">
          <Field label="From"><Input type="date" aria-label="Start date" value={spec.period?.start ?? ""} onChange={(e) => set(["period", "start"], e.target.value || null)} /></Field>
          <Field label="To"><Input type="date" aria-label="End date" value={spec.period?.end ?? ""} onChange={(e) => set(["period", "end"], e.target.value || null)} /></Field>
          <Field label="Out-of-sample from" hint="Empty = the last 30% of the period"><Input type="date" aria-label="Out-of-sample start" value={spec.period?.split_date ?? ""} onChange={(e) => set(["period", "split_date"], e.target.value || null)} /></Field>
          <Field label="Benchmark">
            <Select aria-label="Benchmark" value={spec.benchmark} onChange={(e) => set(["benchmark"], e.target.value)}>
              {defaults.benchmarks.map((b) => <option key={b}>{b}</option>)}
            </Select>
          </Field>
          <Field label="Risk-free rate % (for Sharpe)"><NumIn label="Risk-free rate" value={spec.rf_pct} onChange={(v) => set(["rf_pct"], v ?? 0)} /></Field>
        </div>
      </Section>
      <details className="border-t border-line pt-2.5">
        <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wide text-faint">Costs and slippage (Indian delivery charges)</summary>
        <p className="mt-1 text-[11.5px] text-muted">{defaults.cost_disclaimer}</p>
        <div className="mt-2 grid grid-cols-2 gap-2">
          {Object.keys(defaults.costs).map((k) => (
            <Field key={k} label={defaults.cost_notes[k] ?? k}>
              <NumIn label={k} value={c[k]} onChange={(v) => set(["costs", k], v ?? 0)} />
            </Field>
          ))}
        </div>
      </details>
    </div>
  );
}

export function Backtests() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { run?: number };
  const defaults = useQuery({ queryKey: ["backtests", "defaults"], queryFn: () => api<BacktestDefaults>("/api/backtests/defaults") });
  const strategies = useQuery({ queryKey: ["backtests", "strategies"], queryFn: () => api<{ strategies: SavedStrategy[] }>("/api/backtests/strategies") });
  const runs = useQuery({ queryKey: ["backtests", "runs"], queryFn: () => api<{ runs: BacktestRunSummary[] }>("/api/backtests/runs") });
  const [spec, setSpec] = useState<Spec | null>(null);
  const [name, setName] = useState("");
  const [current, setCurrent] = useState<{ id: number; version: number } | null>(null);
  const [result, setResult] = useState<BacktestResult | null>(null);
  const runQuery = useQuery({
    queryKey: ["backtests", "run", search.run],
    queryFn: () => api<BacktestResult>(`/api/backtests/runs/${search.run}`),
    enabled: isNum(search.run),
  });
  useEffect(() => {
    if (runQuery.data) setResult(runQuery.data);
  }, [runQuery.data]);
  useEffect(() => {
    if (!spec && defaults.data) setSpec(clone(defaults.data.pead));
  }, [defaults.data, spec]);

  const run = useMutation({
    mutationFn: () => post<BacktestResult>("/api/backtests/run", { spec }),
    onSuccess: (r) => {
      setResult(r);
      void qc.invalidateQueries({ queryKey: ["backtests", "runs"] });
      if (r.run_id) navigate({ to: "/backtests", search: { run: r.run_id }, replace: true });
    },
  });
  const save = useMutation({
    mutationFn: () => (current
      ? put<{ id: number; version: number }>(`/api/backtests/strategies/${current.id}`, { name, spec })
      : post<{ id: number; version: number }>("/api/backtests/strategies", { name, spec })),
    onSuccess: (s) => {
      setCurrent({ id: s.id, version: s.version });
      void qc.invalidateQueries({ queryKey: ["backtests", "strategies"] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/backtests/strategies/${id}`),
    onSuccess: () => { setCurrent(null); void qc.invalidateQueries({ queryKey: ["backtests", "strategies"] }); },
  });

  if (defaults.isLoading || !spec) return <div className="p-4"><SkeletonRows rows={10} /></div>;
  if (defaults.isError || !defaults.data) return <div className="p-4"><ErrorState error={defaults.error} retry={() => defaults.refetch()} /></div>;
  const d = defaults.data;
  const setKind = (k: Kind) => { setSpec(clone(k === "pead" ? d.pead : d.momentum)); setCurrent(null); setName(""); };

  return (
    <div className="space-y-3 p-4">
      <PageHeader title="Backtests"
        subtitle="Test a rule on past data the way it could really have been traded: only information public at the time, Indian costs, delisted stocks kept, and a separate out-of-sample period." />
      <div className="grid gap-3 xl:grid-cols-[400px_minmax(0,1fr)]">
        <div className="space-y-3">
          <Card title="Strategy" right={<Segmented<Kind> label="Strategy kind" value={spec.kind} onChange={setKind} options={[{ value: "pead", label: "Earnings drift" }, { value: "momentum", label: "Momentum" }]} />}>
            <Editor spec={spec} setSpec={setSpec} defaults={d} />
            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3">
              <Button variant="primary" onClick={() => run.mutate()} disabled={run.isPending}><Play />{run.isPending ? "Running…" : "Run backtest"}</Button>
              <Input aria-label="Strategy name" placeholder="Name to save as" value={name} onChange={(e) => setName(e.target.value)} className="h-7 w-[150px]" />
              <Button onClick={() => save.mutate()} disabled={!name.trim() || save.isPending}><Save />{current ? `Save v${current.version + 1}` : "Save"}</Button>
            </div>
            {run.isError ? <p className="mt-2 text-[12px] text-down">{(run.error as Error).message}</p> : null}
            {save.isError ? <p className="mt-2 text-[12px] text-down">{(save.error as Error).message}</p> : null}
            {current ? <p className="mt-1 text-[11.5px] text-muted">Editing saved strategy “{name}”, version {current.version}. Saving a change makes a new version; old versions stay.</p> : null}
          </Card>
          <Card title="Saved strategies" bodyClassName="p-0">
            {strategies.data?.strategies.length ? (
              <ul className="divide-y divide-line text-[12.5px]">
                {strategies.data.strategies.map((s) => (
                  <li key={s.id} className={cn("flex items-center justify-between gap-2 px-3 py-1.5", current?.id === s.id && "bg-accent-soft")}>
                    <button type="button" className="min-w-0 flex-1 truncate text-left text-ink hover:text-accent"
                      onClick={() => { setSpec(clone(s.spec)); setName(s.name); setCurrent({ id: s.id, version: s.version }); }}>
                      {s.name} <span className="text-[11px] text-muted">· {s.kind === "pead" ? "earnings drift" : "momentum"} · v{s.version}</span>
                    </button>
                    <Button variant="ghost" size="icon" aria-label={`Delete ${s.name}`} onClick={() => remove.mutate(s.id)}><Trash2 /></Button>
                  </li>
                ))}
              </ul>
            ) : <p className="px-3 py-2 text-[12px] text-muted">None yet. Every saved change becomes a new version, so any result can be reproduced.</p>}
          </Card>
          <Card title="Recent runs" bodyClassName="p-0">
            {runs.data?.runs.length ? (
              <ul className="max-h-[300px] divide-y divide-line overflow-y-auto text-[12px]">
                {runs.data.runs.map((r) => (
                  <li key={r.id}>
                    <button type="button" className={cn("grid w-full grid-cols-[1fr_auto] gap-x-2 px-3 py-1.5 text-left hover:bg-surface-2", search.run === r.id && "bg-accent-soft")}
                      onClick={() => navigate({ to: "/backtests", search: { run: r.id } })}>
                      <span className="truncate text-ink">#{r.id} {r.name ?? (r.kind === "pead" ? "Earnings drift" : "Momentum")}{r.version ? ` v${r.version}` : ""}</span>
                      <span className="num text-muted">{isNum(r.summary.cagr_pct) ? `${fmtNumber(r.summary.cagr_pct, 1)}% CAGR` : "—"}</span>
                      <span className="text-[11px] text-faint">{fmtDate(r.ran_at)} · {r.summary.trades ?? 0} trades</span>
                      <span className="num text-[11px] text-faint">OOS {isNum(r.summary.oos_cagr_pct) ? `${fmtNumber(r.summary.oos_cagr_pct, 1)}%` : "—"}</span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="px-3 py-2 text-[12px] text-muted">No runs yet.</p>}
          </Card>
        </div>
        <div className="min-w-0">
          {run.isPending ? <Card><SkeletonRows rows={12} /></Card> : result ? <Report r={result} /> : (
            <Card>
              <EmptyState icon={<FlaskConical className="size-5" />} title="Run a backtest to see its report">
                The report shows results after Indian transaction costs, split into in-sample and out-of-sample periods, with every trade,
                the equity curve against the benchmark, drawdowns and warnings about gaps in the data. Do not treat a good in-sample result as proof.
              </EmptyState>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
