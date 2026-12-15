import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Trash2 } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useMemo, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { FinChart } from "@/components/FinChart";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, ApiError, del, put, qs } from "@/lib/api";
import { DASH, fmtDate, fmtPct, fmtStatement, getNumberFormat, isNum, statementUnit } from "@/lib/format";
import { useLocalState } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { Basis, CompanyHeader, CustomKpis, SegmentPeriod, SegmentsPayload, SegmentTable } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { BASIS_NAME, cellText, Growth, tdBase, thBase } from "./shared";

type View = "annual" | "quarterly";
type Mode = "value" | "mix" | "growth";
type CellKind = "amount" | "pct" | "growth";
interface Picked {
  table: string;
  row: string;
}
interface GridRow {
  name: string;
  values: (number | null)[];
}

/** The app's chart series colours, in their fixed order. A ninth segment never gets an invented colour. */
const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"];
const REST_COLOUR = "var(--text-faint)";

const MODE_UNIT: Record<Mode, () => string> = {
  value: () => statementUnit(),
  mix: () => "% of the total",
  growth: () => "growth vs a year earlier, %",
};

/** What FastAPI sends on a failed request, in words: its own message, or the field errors of a 422. */
function errorText(e: unknown): string {
  if (e instanceof ApiError && Array.isArray(e.detail)) {
    const parts = e.detail
      .map((d: unknown) => {
        if (!d || typeof d !== "object" || !("msg" in d)) return "";
        const loc = "loc" in d && Array.isArray(d.loc) ? d.loc.filter((x: unknown) => x !== "body").join(".") : "";
        return `${loc ? `${loc}: ` : ""}${String(d.msg)}`;
      })
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  return e instanceof Error ? e.message : "The change could not be saved.";
}

/** One colour per segment name for the whole page. Beyond eight names, the smallest ones share a neutral colour. */
function segmentColours(tables: SegmentTable[]): Map<string, string> {
  const peak = new Map<string, number>(); // insertion order = first appearance
  for (const t of tables) {
    for (const r of t.rows) {
      const top = Math.max(0, ...r.mix.filter(isNum).map((v) => Math.abs(v)));
      peak.set(r.name, Math.max(peak.get(r.name) ?? 0, top));
    }
  }
  const names = [...peak.keys()];
  const keep = new Set(
    names.length <= SERIES.length ? names : [...names].sort((a, b) => (peak.get(b) ?? 0) - (peak.get(a) ?? 0)).slice(0, SERIES.length),
  );
  const out = new Map<string, string>();
  let n = 0;
  for (const name of names) if (keep.has(name)) out.set(name, SERIES[n++]);
  return out;
}

type MixPoint = { i: number; label: string } & Record<string, number | string | null>;

function MixTip({ active, payload, table, colours }: {
  active?: boolean; payload?: { payload?: MixPoint }[]; table: SegmentTable; colours: Map<string, string>;
}) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  const rows = table.rows.filter((r) => isNum(r.mix[p.i]) || isNum(r.values[p.i]));
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="mb-1 text-muted">{table.title} · {p.label}</div>
      <div className="grid grid-cols-[auto_auto_auto] items-center gap-x-3 gap-y-0.5">
        {rows.map((r) => (
          <div key={r.name} className="contents">
            <span className="inline-flex items-center gap-1.5 text-ink">
              <span aria-hidden className="inline-block size-2 rounded-[2px]" style={{ background: colours.get(r.name) ?? REST_COLOUR }} />
              {r.name}
            </span>
            <span className="num text-right font-semibold text-ink">{isNum(r.mix[p.i]) ? fmtPct(r.mix[p.i], 1) : DASH}</span>
            <span className="num text-right text-muted">{fmtStatement(r.values[p.i])}</span>
          </div>
        ))}
        <div className="contents">
          <span className="border-t border-line pt-0.5 text-muted">Total of segments</span>
          <span className="border-t border-line pt-0.5" />
          <span className="num border-t border-line pt-0.5 text-right text-muted">{fmtStatement(table.totals[p.i])}</span>
        </div>
      </div>
      <div className="mt-1 text-faint">Share of the total · {statementUnit()}</div>
    </div>
  );
}

/** Stacked bars: each segment's share of the total of all segments, period by period. The table below it has every number. */
function MixChart({ table, colours, view }: { table: SegmentTable; colours: Map<string, string>; view: View }) {
  const indexed = table.rows.map((row, idx) => ({ row, idx, colour: colours.get(row.name) }));
  const coloured = indexed.filter((s) => s.colour);
  const rest = indexed.filter((s) => !s.colour);
  const data: MixPoint[] = table.periods.map((p, i) => {
    const point: MixPoint = { i, label: p.label };
    for (const s of coloured) point[`m${s.idx}`] = isNum(s.row.mix[i]) ? s.row.mix[i] : null;
    const others = rest.map((s) => s.row.mix[i]).filter(isNum);
    point.rest = others.length ? others.reduce((a, b) => a + b, 0) : null;
    return point;
  });
  const hasAny = table.rows.some((r) => r.mix.some(isNum));
  const hasNegative = table.rows.some((r) => r.mix.some((v) => isNum(v) && v < 0));
  if (!hasAny) {
    return <div className="flex h-[120px] items-center justify-center text-[12px] text-muted">No segment shares to chart for these periods.</div>;
  }
  return (
    <figure className="m-0">
      <div style={{ height: 230 }} role="img" aria-label={`${table.title}: share of each segment by ${view === "annual" ? "year" : "quarter"}. The table below has the same figures.`}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 10, bottom: 0, left: 4 }} barCategoryGap="22%" stackOffset="sign">
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="label" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} interval="preserveStartEnd" minTickGap={8} />
            <YAxis width={44} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false}
              domain={[(min: number) => (min < -0.5 ? Math.floor(min / 10) * 10 : 0), (max: number) => (max > 100.5 ? Math.ceil(max / 10) * 10 : 100)]}
              tickFormatter={(v: number) => `${Math.round(v)}%`} />
            {hasNegative ? <ReferenceLine y={0} stroke="var(--border-strong)" /> : null}
            <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<MixTip table={table} colours={colours} />} isAnimationActive={false} />
            {coloured.map((s) => (
              <Bar key={s.row.name} dataKey={`m${s.idx}`} name={s.row.name} stackId="mix" fill={s.colour} stroke="var(--surface)" strokeWidth={1}
                maxBarSize={34} isAnimationActive={false} />
            ))}
            {rest.length ? (
              <Bar dataKey="rest" name="Other segments" stackId="mix" fill={REST_COLOUR} stroke="var(--surface)" strokeWidth={1} maxBarSize={34} isAnimationActive={false} />
            ) : null}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <ul aria-label="Chart legend" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
        {coloured.map((s) => (
          <li key={s.row.name} className="inline-flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2.5 rounded-[2px]" style={{ background: s.colour }} />
            {s.row.name}
          </li>
        ))}
        {rest.length ? (
          <li className="inline-flex items-center gap-1.5">
            <span aria-hidden className="inline-block size-2.5 rounded-[2px]" style={{ background: REST_COLOUR }} />
            Other segments, grouped ({rest.map((s) => s.row.name).join(", ")})
          </li>
        ) : null}
      </ul>
      <figcaption className="mt-1 text-[10.5px] text-faint">
        Each segment as a share of the total of all segments, %, by {view === "annual" ? "year" : "quarter"}. A segment with no figure in a period is
        left out of that bar, not drawn as zero. Every number is in the “{table.title}” table below (switch it to Mix %).
      </figcaption>
    </figure>
  );
}

/** Rows down, periods across. Sticky header and first column; clicking a row (or its name, by keyboard) charts it. */
function MatrixTable({ title, rowsLabel, unitNote, periods, rows, kind, totals, totalLabel, picked, onPick, context, missing }: {
  title: string; rowsLabel: string; unitNote: string; periods: SegmentPeriod[]; rows: GridRow[]; kind: CellKind;
  totals?: (number | null)[]; totalLabel?: string; picked: string | null; onPick: (name: string) => void; context: string; missing: string;
}) {
  return (
    <div className="max-h-[72vh] overflow-auto">
      <table className="w-max min-w-full border-separate border-spacing-0">
        <caption className="sr-only">{title}, {unitNote}. {context}.</caption>
        <thead className="sticky top-0 z-20">
          <tr>
            <th scope="col" className={cn(thBase, "sticky left-0 z-30 min-w-[240px] border-r text-left")}>
              {rowsLabel} <span className="font-normal normal-case tracking-normal text-faint">· {unitNote}</span>
            </th>
            {periods.map((p) => (
              <th key={p.period_end} scope="col" className={cn(thBase, "text-right")} title={`${p.fiscal} · period ending ${fmtDate(p.period_end)}`}>{p.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const on = picked === row.name;
            return (
              <tr key={row.name} onClick={() => onPick(row.name)} className={cn("group cursor-pointer", on ? "bg-accent-soft" : "hover:bg-surface-2")}>
                <th scope="row" className={cn(tdBase, "sticky left-0 z-10 max-w-[340px] whitespace-normal border-r text-left font-normal", on ? "bg-accent-soft" : "bg-surface group-hover:bg-surface-2")}>
                  {/* The click is handled by the row; the button makes the same action reachable from the keyboard. */}
                  <button type="button" aria-pressed={on} title={on ? "Charted above. Click to hide the chart." : "Click to chart this row"}
                    className="inline-flex items-center gap-1.5 rounded-sm text-left text-ink">
                    {row.name}
                    {on ? <BarChart3 className="size-3 shrink-0 text-accent" aria-hidden /> : null}
                  </button>
                </th>
                {periods.map((p, i) => {
                  const v = row.values[i];
                  const base = `${row.name} · ${p.label} (${p.fiscal}) · ${context}`;
                  if (kind === "growth") {
                    return (
                      <td key={p.period_end} className={cn(tdBase, "text-right")}>
                        <Growth v={v} reason={`${base} · needs the same period a year earlier, with a positive figure, under the same segment name`} />
                      </td>
                    );
                  }
                  return (
                    <td key={p.period_end} className={cn(tdBase, "num text-right", !isNum(v) && "dash")} title={isNum(v) ? base : `${base} · ${missing}`}>
                      {cellText(v, kind === "pct" ? "pct" : "INR_CR")}
                    </td>
                  );
                })}
              </tr>
            );
          })}
          {totals ? (
            <tr className="bg-surface-2">
              <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r border-t border-line-strong bg-surface-2 text-left font-semibold text-ink")}>
                {totalLabel ?? "Total"}
                {kind !== "amount" ? <span className="font-normal text-muted"> · {statementUnit()}</span> : null}
              </th>
              {periods.map((p, i) => (
                <td key={p.period_end} className={cn(tdBase, "num border-t border-line-strong text-right font-semibold", !isNum(totals[i]) && "dash")}
                  title={isNum(totals[i]) ? `${totalLabel ?? "Total"} · ${p.label} · ${statementUnit()} · ${context}` : `${totalLabel ?? "Total"} · ${p.label} · nothing was filed for this period`}>
                  {cellText(totals[i], "INR_CR")}
                </td>
              ))}
            </tr>
          ) : null}
        </tbody>
      </table>
    </div>
  );
}

function SegmentCard({ id, table, rowsLabel, mode, picked, onPick, context, totalLabel, tag }: {
  id: string; table: SegmentTable; rowsLabel: string; mode: Mode; picked: Picked | null; onPick: (p: Picked | null) => void; context: string; totalLabel: string; tag?: string;
}) {
  const rows: GridRow[] = table.rows.map((r) => ({ name: r.name, values: mode === "mix" ? r.mix : mode === "growth" ? r.growth : r.values }));
  const row = picked?.table === id ? rows.find((r) => r.name === picked.row) : undefined;
  const chartTitle = row
    ? mode === "value" ? `${row.name} · ${table.title}` : mode === "mix" ? `${row.name} · share of the total, ${table.title}` : `${row.name} · ${table.title}, growth vs a year earlier`
    : "";
  return (
    <Card title={table.title} right={<span>{tag ? `${tag} · ` : ""}{row ? `Charted: ${row.name}` : "Click a row to chart it"}</span>} bodyClassName="p-0">
      {row ? (
        <div className="border-b border-line px-3.5 pb-2 pt-3">
          <FinChart title={chartTitle} unit={mode === "value" ? "INR_CR" : "pct"} kind={mode === "mix" ? "line" : "bar"} labels={table.periods.map((p) => p.label)} values={row.values} />
        </div>
      ) : null}
      <MatrixTable title={table.title} rowsLabel={rowsLabel} unitNote={MODE_UNIT[mode]()} periods={table.periods} rows={rows} kind={mode === "value" ? "amount" : mode === "mix" ? "pct" : "growth"}
        totals={table.totals} totalLabel={totalLabel} picked={row ? row.name : null}
        onPick={(name) => onPick(row?.name === name ? null : { table: id, row: name })} context={context}
        missing="nothing was filed under this name for this period (the company may have renamed or regrouped it); not treated as zero" />
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ my own KPI rows

interface KpiBody {
  name: string;
  period_end: string;
  value: number | null;
  unit: string | null;
  note: string | null;
}
interface KpiForm {
  name: string;
  unit: string;
  period: string;
  value: string;
  note: string;
}

/** "1,250", "12.5" or "−3" as a number; anything else is refused rather than guessed. */
function parseAmount(text: string): number | null {
  const t = text.replace(/[,\s]/g, "").replace(/^−/, "-");
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(t)) return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : null;
}

/** A typed-in value exactly as entered (no forced decimals), grouped in the chosen number format. */
function fmtKpi(v: number): string {
  return new Intl.NumberFormat(getNumberFormat() === "indian" ? "en-IN" : "en-US", { maximumFractionDigits: 6 }).format(v);
}

function Field({ label, hint, children, className }: { label: string; hint?: string; children: (id: string) => ReactNode; className?: string }) {
  const id = useId();
  return (
    <div className={cn("min-w-0", className)}>
      <label htmlFor={id} className="mb-1 block text-[11px] font-semibold uppercase tracking-wide text-muted">
        {label}{hint ? <span className="font-normal normal-case tracking-normal text-faint"> · {hint}</span> : null}
      </label>
      {children(id)}
    </div>
  );
}

function KpiSection({ isin, kpis, suggestedPeriod }: { isin: string; kpis: CustomKpis; suggestedPeriod: string }) {
  const qc = useQueryClient();
  const listId = useId();
  const valueRef = useRef<HTMLInputElement>(null);
  const [form, setForm] = useState<KpiForm>({ name: "", unit: "", period: suggestedPeriod, value: "", note: "" });
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);

  const apply = (next: CustomKpis) => {
    qc.setQueriesData<SegmentsPayload>({ queryKey: ["segments", isin] }, (old) => (old ? { ...old, kpis: next } : old));
    void qc.invalidateQueries({ queryKey: ["segments", isin] });
  };
  const save = useMutation({
    mutationFn: (body: KpiBody) => put<CustomKpis>(`/api/company/${isin}/kpis`, body),
    onSuccess: (next, body) => {
      apply(next);
      setSaved(body.value === null ? `Removed ${body.name} for ${fmtDate(body.period_end)}.` : `Saved ${body.name} for ${fmtDate(body.period_end)}.`);
      setForm((f) => ({ ...f, value: "", note: "" }));
    },
  });
  const remove = useMutation({
    mutationFn: (name: string) => del<CustomKpis>(`/api/company/${isin}/kpis${qs({ name })}`),
    onSuccess: (next, name) => {
      apply(next);
      setConfirm(null);
      setSaved(`Removed the row ${name}.`);
    },
  });

  const name = form.name.trim();
  const existing = kpis.rows.find((r) => r.name === name);
  const existingValue = existing && form.period ? existing.values[form.period] : undefined;
  const busy = save.isPending || remove.isPending;
  const serverError = save.error ?? remove.error;
  const notes = kpis.rows.flatMap((r) => kpis.periods.filter((p) => r.notes[p]).map((p) => ({ key: `${r.name}|${p}`, text: `${r.name}, ${fmtDate(p)}: ${r.notes[p]}` })));

  const set = (patch: Partial<KpiForm>) => {
    setForm((f) => ({ ...f, ...patch }));
    setProblem(null);
    setSaved(null);
  };
  const onName = (value: string) => {
    // Typing the name of a row that already exists brings its unit along, so it is not wiped by accident.
    const hit = kpis.rows.find((r) => r.name === value.trim());
    set({ name: value, ...(form.unit === "" && hit?.unit ? { unit: hit.unit } : {}) });
  };
  const edit = (rowName: string, period: string) => {
    const row = kpis.rows.find((r) => r.name === rowName);
    if (!row) return;
    set({ name: row.name, unit: row.unit ?? "", period, value: isNum(row.values[period]) ? String(row.values[period]) : "", note: row.notes[period] ?? "" });
    save.reset();
    remove.reset();
    valueRef.current?.focus();
  };
  const send = (value: number | null) => {
    const unit = form.unit.trim();
    // A blank unit on a row that had one clears it (""), otherwise no unit is recorded (null).
    save.mutate({ name, period_end: form.period, value, unit: unit || (existing?.unit ? "" : null), note: value === null ? null : form.note.trim() || null });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setSaved(null);
    remove.reset();
    const value = parseAmount(form.value);
    if (!name) return setProblem("Give the row a name, for example “Retail stores”.");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(form.period)) return setProblem("Choose the date the period ends on.");
    if (value === null) return setProblem("Type the value as a plain number, for example 1250 or 12.5.");
    setProblem(null);
    send(value);
  };

  return (
    <Card
      title={<span className="inline-flex items-center gap-2">My own KPI rows <Badge tone="accent">{kpis.status} · mine</Badge></span>}
      right={<span>not from a filing</span>}
      bodyClassName="p-0"
    >
      <div className="border-b border-line px-3.5 py-2 text-[12px] leading-relaxed text-muted">
        <span className="font-semibold text-ink">{kpis.label}</span>
        <span> · Nothing here comes from the exchange or the company. These rows are kept apart from filed figures and are not used in ratios, scores or screens.</span>
      </div>

      {kpis.rows.length ? (
        <div className="overflow-auto">
          <table className="w-max min-w-full border-separate border-spacing-0">
            <caption className="sr-only">{kpis.label}</caption>
            <thead>
              <tr>
                <th scope="col" className={cn(thBase, "sticky left-0 z-10 min-w-[240px] border-r text-left")}>
                  My row <span className="font-normal normal-case tracking-normal text-faint">· typed in by me</span>
                </th>
                {kpis.periods.map((p) => <th key={p} scope="col" className={cn(thBase, "text-right")} title={`Period ending ${fmtDate(p)}`}>{fmtDate(p)}</th>)}
                <th scope="col" className={cn(thBase, "text-right")}><span className="sr-only">Remove</span></th>
              </tr>
            </thead>
            <tbody>
              {kpis.rows.map((r) => {
                const count = Object.keys(r.values).length;
                return (
                  <tr key={r.name} className="group hover:bg-surface-2">
                    <th scope="row" className={cn(tdBase, "sticky left-0 z-10 max-w-[340px] whitespace-normal border-r bg-surface text-left font-normal group-hover:bg-surface-2")}>
                      {r.name}{r.unit ? <span className="ml-1.5 text-[10.5px] text-faint">{r.unit}</span> : null}
                    </th>
                    {kpis.periods.map((p) => {
                      const v = r.values[p];
                      const note = r.notes[p];
                      if (!isNum(v)) {
                        return <td key={p} className={cn(tdBase, "num dash text-right")} title={`${r.name} · ${fmtDate(p)} · no value typed in for this period`}>{DASH}</td>;
                      }
                      return (
                        <td key={p} className={cn(tdBase, "num text-right")}>
                          <button type="button" className="rounded-sm decoration-dotted underline-offset-4 hover:underline" onClick={() => edit(r.name, p)}
                            aria-label={`Edit ${r.name}, ${fmtDate(p)}: ${fmtKpi(v)}${r.unit ? ` ${r.unit}` : ""}`}
                            title={`${r.name} · ${fmtDate(p)} · typed in by me${note ? ` · note: ${note}` : ""} · click to edit`}>
                            {fmtKpi(v)}{note ? <sup className="ml-0.5 text-[9px] text-faint">note</sup> : null}
                          </button>
                        </td>
                      );
                    })}
                    <td className={cn(tdBase, "text-right")}>
                      {confirm === r.name ? (
                        <span className="inline-flex items-center gap-1">
                          <Button variant="danger" disabled={busy} onClick={() => remove.mutate(r.name)}>
                            {remove.isPending ? "Removing…" : `Remove ${count} value${count === 1 ? "" : "s"}`}
                          </Button>
                          <Button variant="ghost" disabled={busy} onClick={() => setConfirm(null)}>Keep</Button>
                        </span>
                      ) : (
                        <Button variant="ghost" size="icon" aria-label={`Remove ${r.name}`} title="Remove this row and every value in it" disabled={busy}
                          onClick={() => { setConfirm(r.name); setSaved(null); }}>
                          <Trash2 />
                        </Button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="px-3.5 py-3 text-[12.5px] text-muted">
          No rows yet. Use the form below for figures the filings do not carry, such as store counts, volumes or subscribers.
        </div>
      )}
      {notes.length ? (
        <ul className="space-y-0.5 border-t border-line px-3.5 py-2 text-[11.5px] text-faint">
          {notes.map((n) => <li key={n.key}>Note · {n.text}</li>)}
        </ul>
      ) : null}

      <form onSubmit={submit} noValidate aria-label="Add or change a value in my own KPI rows" className="border-t border-line bg-surface-2/50 px-3.5 py-3">
        <div className="grid items-end gap-2.5 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,0.9fr)_150px_minmax(0,0.9fr)_minmax(0,1.8fr)_auto]">
          <Field label="Row name">
            {(id) => (
              <>
                <Input id={id} value={form.name} onChange={(e) => onName(e.target.value)} maxLength={80} list={listId} placeholder="e.g. Retail stores" autoComplete="off" />
                <datalist id={listId}>{kpis.rows.map((r) => <option key={r.name} value={r.name} />)}</datalist>
              </>
            )}
          </Field>
          <Field label="Unit" hint="optional">
            {(id) => <Input id={id} value={form.unit} onChange={(e) => set({ unit: e.target.value })} maxLength={20} placeholder="e.g. stores" autoComplete="off" />}
          </Field>
          <Field label="Period end">
            {(id) => <Input id={id} type="date" value={form.period} onChange={(e) => set({ period: e.target.value })} />}
          </Field>
          <Field label="Value">
            {(id) => <Input id={id} ref={valueRef} value={form.value} onChange={(e) => set({ value: e.target.value })} inputMode="decimal" placeholder="e.g. 1250" autoComplete="off" className="num text-right" />}
          </Field>
          <Field label="Note" hint="optional">
            {(id) => <Input id={id} value={form.note} onChange={(e) => set({ note: e.target.value })} maxLength={300} placeholder="Where the figure came from" autoComplete="off" />}
          </Field>
          <div className="flex items-center gap-1.5">
            <Button type="submit" variant="primary" size="md" disabled={busy}>
              {save.isPending ? "Saving…" : isNum(existingValue) ? "Update value" : "Save value"}
            </Button>
            {isNum(existingValue) ? (
              <Button type="button" variant="danger" size="md" disabled={busy} title={`Remove the value for ${fmtDate(form.period)} only; the rest of the row stays`} onClick={() => send(null)}>
                Clear this value
              </Button>
            ) : null}
          </div>
        </div>
        <div className="mt-2 min-h-[18px] text-[11.5px]">
          {problem ? <span role="alert" className="text-down">{problem}</span> : null}
          {!problem && serverError ? <span role="alert" className="text-down">Not saved: {errorText(serverError)}</span> : null}
          {!problem && !serverError && saved ? <span role="status" className="text-muted">{saved}</span> : null}
          {!problem && !serverError && !saved ? (
            <span className="text-faint">
              {isNum(existingValue)
                ? `${name} already has ${fmtKpi(existingValue)} for ${fmtDate(form.period)}; saving replaces it.`
                : "Saving a name that already exists adds the period to that row. Click a value in the table to change it."}
            </span>
          ) : null}
        </div>
      </form>
    </Card>
  );
}

// ------------------------------------------------------------------------------------------------ the tab

export function SegmentsTab({ head, basis, onBasis }: { head: CompanyHeader; basis?: Basis; onBasis: (b: Basis) => void }) {
  useSettings();
  const [storedView, setView] = useLocalState<View>("ml.seg.view", "annual");
  const [storedMode, setMode] = useLocalState<Mode>("ml.seg.mode", "value");
  const view: View = storedView === "quarterly" ? "quarterly" : "annual";
  const mode: Mode = storedMode === "mix" || storedMode === "growth" ? storedMode : "value";
  const [picked, setPicked] = useState<Picked | null>(null);
  const q = useQuery({
    queryKey: ["segments", head.isin, basis ?? "auto"],
    queryFn: () => api<SegmentsPayload>(`/api/company/${head.isin}/segments${qs({ basis })}`),
    // Keep the table on screen while the other basis loads, but never show another company's figures.
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[1] === head.isin ? prev : undefined),
  });
  useEffect(() => setPicked(null), [head.isin]);
  const data = q.data;

  const annualRevenue = data?.annual?.find((t) => t.dimension === "segment_revenue");
  const quarterlyRevenue = data?.quarterly?.find((t) => t.dimension === "segment_revenue");
  const colours = useMemo(
    () => segmentColours([annualRevenue, quarterlyRevenue].filter((t): t is SegmentTable => Boolean(t))),
    [annualRevenue, quarterlyRevenue],
  );

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!data) return null;

  const latestAnnual = annualRevenue?.periods[annualRevenue.periods.length - 1]?.period_end;
  const kpiSection = <KpiSection key={head.isin} isin={head.isin} kpis={data.kpis} suggestedPeriod={data.kpis.periods[data.kpis.periods.length - 1] ?? latestAnnual ?? ""} />;

  if (!data.available) {
    return (
      <div className="space-y-3">
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState title="No segment breakdown to show" action={<RefreshButton head={head} variant="primary" label="Refresh this company" />}>
            {data.reason ?? "No segment data is available for this company."}
          </EmptyState>
        </div>
        {kpiSection}
      </div>
    );
  }

  const bases = data.bases_available ?? [];
  const basisName = BASIS_NAME[data.basis ?? "C"] ?? "";
  const source = data.source ?? "not recorded";
  const context = `${basisName} · source: ${source}`;
  const tables = (view === "annual" ? data.annual : data.quarterly) ?? [];
  const mixTable = view === "annual" ? annualRevenue : quarterlyRevenue;
  const margin = data.margin;
  const marginRow = margin && picked?.table === "margin" ? margin.rows.find((r) => r.name === picked.row) : undefined;
  const converted = getNumberFormat() !== "indian";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Period view" value={view} onChange={setView} size="md"
          options={[{ value: "annual", label: "Annual" }, { value: "quarterly", label: "Quarterly" }]} />
        {bases.length > 1 ? (
          <Segmented label="Basis" value={data.basis ?? "C"} onChange={(v) => onBasis(v)} size="md"
            options={(["C", "S"] as Basis[]).map((b) => ({ value: b, label: BASIS_NAME[b], disabled: !bases.includes(b) }))} />
        ) : null}
        <span className="inline-flex items-center gap-1.5 text-[12px] text-muted">
          <BasisBadge basis={data.basis} /> {basisName}{bases.length > 1 ? " figures" : " only"}
        </span>
        <Segmented label="Figures shown" value={mode} onChange={setMode} size="md"
          options={[
            { value: "value", label: "Value", title: `The filed figure, ${statementUnit()}` },
            { value: "mix", label: "Mix %", title: "Each row as a share of the total of all rows in its table" },
            { value: "growth", label: "Growth %", title: "Year on year: change against the same period a year earlier" },
          ]} />
        <span className="ml-auto text-[11.5px] text-muted">{statementUnit()} · source: {source}{q.isFetching ? " · updating…" : ""}</span>
      </div>

      {mixTable ? (
        <Card title={`Revenue mix by segment, ${view === "annual" ? "by year" : "by quarter"}`} right={<span>share of the total of all segments</span>}>
          <MixChart table={mixTable} colours={colours} view={view} />
        </Card>
      ) : null}

      {tables.length === 0 ? (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState title={`No ${view} segment figures loaded`}>
            The loaded filings carry no {view} segment figures for this company on a {basisName.toLowerCase()} basis.
          </EmptyState>
        </div>
      ) : null}
      {tables.map((t) => (
        <SegmentCard key={`${view}:${t.dimension}`} id={`${view}:${t.dimension}`} table={t} rowsLabel="Segment" mode={mode} picked={picked} onPick={setPicked} context={context} totalLabel="Total of segments" />
      ))}

      {margin && margin.rows.length ? (
        <Card title={margin.title} right={<span>Annual · {marginRow ? `Charted: ${marginRow.name}` : "Click a row to chart it"}</span>} bodyClassName="p-0">
          {marginRow ? (
            <div className="border-b border-line px-3.5 pb-2 pt-3">
              <FinChart kind="line" title={`${marginRow.name} · ${margin.title}`} unit="pct" labels={margin.periods.map((p) => p.label)} values={marginRow.values} height={170} />
            </div>
          ) : null}
          <MatrixTable title={margin.title} rowsLabel="Segment" unitNote="%" periods={margin.periods} rows={margin.rows} kind="pct" picked={marginRow ? marginRow.name : null}
            onPick={(name) => setPicked(marginRow?.name === name ? null : { table: "margin", row: name })} context={context}
            missing="needs both the segment result and a non-zero segment revenue for this period" />
          <div className="border-t border-line px-3.5 py-2 text-[11.5px] text-faint">
            Segment result divided by segment revenue, × 100. Segment result is profit before tax and finance costs, as the company reports it for each segment.
          </div>
        </Card>
      ) : null}

      {(data.schedules ?? []).map((t) => (
        <SegmentCard key={`schedule:${t.dimension}`} id={`schedule:${t.dimension}`} table={t} rowsLabel="Line" mode={mode} picked={picked} onPick={setPicked} context={context} totalLabel="Total" tag="Annual" />
      ))}

      {kpiSection}

      <div className="space-y-1 text-[11.5px] leading-relaxed text-faint">
        <ul className="list-disc space-y-0.5 pl-5">
          {(data.notes ?? []).map((n) => <li key={n}>{n}</li>)}
          <li>“—” means nothing was filed for that segment name in that period. It is never treated as zero.</li>
        </ul>
        <div>
          Source: {source} · Status: {data.status ?? "not recorded"} · Unit: {data.unit ?? "not recorded"}
          {converted ? ` (shown here in ${statementUnit()}, the number format chosen in Settings)` : ""} · Basis: {basisName}
        </div>
      </div>
    </div>
  );
}
