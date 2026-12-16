import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Loader2, Minus, Plus, RotateCcw, Trash2, TrendingDown, TrendingUp } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ShareMenu } from "@/components/ShareMenu";
import { Card, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { ApiError, post } from "@/lib/api";
import { DASH, fmtCount, fmtCrore, fmtDate, fmtNumber, fmtPct, fmtStatement, isNum, statementUnit } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { dcfSpec } from "@/lib/share/specs";
import type { DcfInputs, DcfResult, ValuationSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import {
  type DcfAmountKey, type DcfForm, type DcfPctKey, formFromInputs, FormulaTip, fracPct, inputsFromForm, Mos, mosWords, NumberField,
  rupees, type Saveable, Tile, useDebounced,
} from "./shared";

const FROM_LABELS: Record<string, string> = {
  sales: "Starting sales", balance_sheet: "Net debt and minority interest", history: "Margins and investment",
  sales_growth_3y_pct: "Sales growth over the last 3 years", discount_rate: "Discount rate",
};
const MAX_STAGES = 6;

function fromValue(key: string, v: string | number | null): string {
  if (v === null || v === undefined) return DASH;
  if (typeof v === "string") return v;
  return key.endsWith("_pct") ? `${fmtPct(v, 1, true)} a year` : fmtNumber(v, 2);
}

// ----------------------------------------------------------------------------- the form

function AssumptionsForm({ summary, method, form, onForm, invalid, message, keptResult }: {
  summary: ValuationSummary; method: "fcff" | "fcfe"; form: DcfForm; onForm: (f: DcfForm) => void; invalid: Set<string>;
  message: string | null; keptResult: boolean;
}) {
  const prefill = summary.prefill;
  const equity = method === "fcfe";
  const set = (key: DcfPctKey | DcfAmountKey | "shares") => (v: string) => onForm({ ...form, [key]: v });
  const setStage = (i: number, part: "years" | "growth", v: string) =>
    onForm({ ...form, stages: form.stages.map((s, j) => (j === i ? { ...s, [part]: v } : s)) });
  const pct = (key: DcfPctKey, label: string, hint?: string) => (
    <NumberField label={label} unit="%" value={form[key]} onChange={set(key)} invalid={invalid.has(key)} hint={hint} />
  );
  return (
    <Card
      title="Assumptions"
      right={
        <Button
          size="sm"
          variant="ghost"
          disabled={!prefill}
          onClick={() => prefill && onForm(formFromInputs(prefill.inputs))}
          title="Put back the starting values taken from the company's own statements"
        >
          <RotateCcw /> Reset to history-based inputs
        </Button>
      }
    >
      <div className="space-y-3">
        <div className="text-[12px] text-muted">
          Starting sales: <span className="num font-medium text-ink">{fmtCrore(form.base_revenue)}</span>
          {prefill && form.base_revenue !== prefill.inputs.base_revenue ? (
            <span className="text-warn"> (from the saved valuation you loaded; Reset returns to the latest statements)</span>
          ) : prefill?.from.sales ? <span className="text-faint"> ({String(prefill.from.sales)})</span> : null}
        </div>

        <fieldset className="space-y-1.5">
          <legend className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-faint">Sales growth, in stages</legend>
          {form.stages.map((s, i) => (
            <div key={i} className="flex items-end gap-1.5">
              <NumberField className="w-[104px]" label={`Stage ${i + 1}`} unit="years" value={s.years} onChange={(v) => setStage(i, "years", v)} invalid={invalid.has(`stage-${i}-years`)} />
              <NumberField className="min-w-0 flex-1" label="Sales growth a year" unit="%" value={s.growth} onChange={(v) => setStage(i, "growth", v)} invalid={invalid.has(`stage-${i}-growth`)} />
              <Button
                size="icon"
                variant="ghost"
                disabled={form.stages.length <= 1}
                aria-label={`Remove stage ${i + 1}`}
                title={form.stages.length <= 1 ? "At least one stage is needed" : `Remove stage ${i + 1}`}
                onClick={() => onForm({ ...form, stages: form.stages.filter((_, j) => j !== i) })}
              >
                <Trash2 />
              </Button>
            </div>
          ))}
          <Button
            size="sm"
            variant="ghost"
            disabled={form.stages.length >= MAX_STAGES}
            onClick={() => onForm({ ...form, stages: [...form.stages, { years: "5", growth: form.stages[form.stages.length - 1]?.growth ?? form.terminal_growth }] })}
          >
            <Plus /> Add a stage
          </Button>
        </fieldset>

        <div className="grid grid-cols-2 gap-x-2.5 gap-y-2">
          {pct("ebitda_margin", "EBITDA margin")}
          {pct("tax_rate", "Tax rate")}
          {pct("depreciation_pct", "Depreciation, % of sales")}
          {pct("capex_pct", "Capital expenditure, % of sales")}
          {pct("wc_pct", "Working capital, % of extra sales", "Extra working capital for each rupee of extra sales")}
          {pct("terminal_growth", "Terminal growth", "Growth assumed for ever after the last stage")}
          <NumberField
            className="col-span-2"
            label={equity ? "Cost of equity (discount rate)" : "WACC (discount rate)"}
            unit="%"
            value={form.discount_rate}
            onChange={set("discount_rate")}
            invalid={invalid.has("discount_rate")}
            hint={equity ? "FCFE is discounted at the return shareholders require" : "FCFF is discounted at the blended cost of debt and equity"}
          />
          <NumberField label="Net debt" unit="Rs crore" value={form.net_debt} onChange={set("net_debt")} invalid={invalid.has("net_debt")} disabled={equity}
            hint={equity ? "Not used by FCFE: its cash flows are already after interest" : "Borrowings less cash; negative when cash exceeds debt"} />
          <NumberField label="Minority interest" unit="Rs crore" value={form.minority_interest} onChange={set("minority_interest")} invalid={invalid.has("minority_interest")}
            disabled={equity} hint={equity ? "Not used by FCFE" : undefined} />
          {equity ? (
            <>
              <NumberField label="Interest a year" unit="Rs crore" value={form.interest} onChange={set("interest")} invalid={invalid.has("interest")} hint="Held at today's level for the whole forecast" />
              {pct("debt_funding", "Reinvestment funded by debt", "Share of capex and working capital met by new borrowing")}
            </>
          ) : null}
          <NumberField className="col-span-2" label="Shares outstanding" unit="crore" value={form.shares} onChange={set("shares")} invalid={invalid.has("shares")} />
        </div>

        {message ? (
          <div role="alert" className="flex items-start gap-2 rounded-lg border border-down/40 bg-down-soft px-3 py-2 text-[12px] leading-snug text-down">
            <AlertTriangle className="mt-px size-4 shrink-0" />
            <span>
              <span className="font-semibold">These assumptions cannot be valued. </span>{message}
              {keptResult ? <span className="block text-[11.5px] opacity-90">The figures alongside are from the last assumptions that worked.</span> : null}
            </span>
          </div>
        ) : null}

        {prefill ? (
          <div className="rounded-lg bg-surface-2 px-3 py-2">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">Where the starting values came from</div>
            <dl className="mt-1 space-y-0.5 text-[11.5px]">
              {Object.entries(prefill.from).map(([k, v]) => (
                <div key={k} className="flex gap-2">
                  <dt className="w-[42%] shrink-0 text-muted">{FROM_LABELS[k] ?? k.replace(/_/g, " ")}</dt>
                  <dd className="min-w-0 text-ink">{fromValue(k, v)}</dd>
                </div>
              ))}
            </dl>
            {prefill.notes.map((n) => (
              <div key={n} className="mt-1.5 flex items-start gap-1.5 text-[11.5px] leading-snug text-warn">
                <AlertTriangle className="mt-px size-3.5 shrink-0" /> <span>{n}</span>
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </Card>
  );
}

// ----------------------------------------------------------------------------- the outputs

const thCls = "whitespace-nowrap border-b border-line bg-surface-2 px-2 py-1.5 text-right text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const tdCls = "num whitespace-nowrap border-b border-line/70 px-2 py-[5px] text-right text-[12px]";

function Bridge({ r }: { r: DcfResult }) {
  const firm = r.method === "fcff";
  const years = r.rows.length;
  const lines: { op: string; label: string; value: string; strong?: boolean }[] = [
    { op: "", label: `Present value of ${years} years of cash flows`, value: fmtCrore(r.pv_cash_flows) },
    { op: "+", label: "Present value of the terminal value", value: fmtCrore(r.pv_terminal) },
  ];
  if (firm) {
    lines.push({ op: "=", label: "Enterprise value", value: fmtCrore(r.enterprise_value), strong: true });
    lines.push({ op: "−", label: "Net debt", value: fmtCrore(r.inputs.net_debt) });
    lines.push({ op: "−", label: "Minority interest", value: fmtCrore(r.inputs.minority_interest) });
  }
  lines.push({ op: "=", label: "Equity value", value: fmtCrore(r.equity_value), strong: true });
  lines.push({ op: "÷", label: "Shares outstanding", value: fmtCount(r.inputs.shares) });
  lines.push({ op: "=", label: "Estimated value per share", value: rupees(r.value_per_share), strong: true });
  return (
    <table className="w-full text-[12.5px]">
      <caption className="sr-only">From cash flows to value per share</caption>
      <tbody>
        {lines.map((l) => (
          <tr key={l.label} className={cn(l.strong && "border-t border-line")}>
            <td className="num w-5 py-1 text-center text-faint" aria-hidden>{l.op}</td>
            <th scope="row" className={cn("py-1 text-left font-normal text-muted", l.strong && "font-semibold text-ink")}>
              {l.op === "−" ? <span className="sr-only">less </span> : l.op === "+" ? <span className="sr-only">plus </span> : null}
              {l.label}
            </th>
            <td className={cn("num py-1 text-right text-ink", l.strong && "font-semibold")}>{l.value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function TerminalShare({ share, years }: { share: number | null; years: number }) {
  if (!isNum(share)) {
    return <div className="text-[12px] text-muted">Share of value from the terminal value: <span className="num dash" title="The total value is zero, so a share cannot be measured">{DASH}</span></div>;
  }
  const high = share > 0.75;
  const width = Math.max(0, Math.min(1, share)) * 100;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-3 text-[12px]">
        <span className="text-muted">Share of value that comes from the terminal value (everything after year {years})</span>
        <span className="num font-semibold text-ink">{fracPct(share, 0)}</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-3" role="img" aria-label={`${fracPct(share, 0)} of the value comes from the terminal value`}>
        <div className="h-full rounded-full" style={{ width: `${width}%`, background: high ? "var(--warn)" : "var(--s1)" }} />
      </div>
      {high ? (
        <div className="mt-1.5 flex items-start gap-1.5 rounded bg-warn-soft px-2 py-1.5 text-[11.5px] leading-snug text-warn">
          <AlertTriangle className="mt-px size-3.5 shrink-0" />
          <span>
            More than three quarters of this estimate rests on the terminal value: cash flows beyond the forecast, which are the hardest to
            judge. Small changes to the discount rate or terminal growth will move the result a lot (see the table below).
          </span>
        </div>
      ) : null}
    </div>
  );
}

function CashFlowTable({ r }: { r: DcfResult }) {
  const firm = r.method === "fcff";
  const cols = ["Year", "Growth", "Sales", "EBITDA", "Depreciation", "EBIT", "Tax", "Capex", "Working capital", firm ? "Cash flow (FCFF)" : "Cash flow (FCFE)", "Discount factor", "Present value"];
  return (
    <div className="max-h-[340px] overflow-auto">
      <table className="w-full min-w-[860px] border-separate border-spacing-0">
        <caption className="sr-only">Year-by-year forecast, {statementUnit()}</caption>
        <thead className="sticky top-0 z-10">
          <tr>{cols.map((c, i) => <th key={c} scope="col" className={cn(thCls, i === 0 && "text-left")}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {r.rows.map((row) => (
            <tr key={row.year} className="hover:bg-surface-2">
              <th scope="row" className={cn(tdCls, "text-left font-medium text-ink")}>{row.year}</th>
              <td className={tdCls}>{fracPct(row.growth, 1, true)}</td>
              <td className={tdCls}>{fmtStatement(row.revenue)}</td>
              <td className={tdCls}>{fmtStatement(row.ebitda)}</td>
              <td className={tdCls}>{fmtStatement(row.depreciation)}</td>
              <td className={tdCls}>{fmtStatement(row.ebit)}</td>
              <td className={tdCls}>{fmtStatement(row.tax)}</td>
              <td className={tdCls}>{fmtStatement(row.capex)}</td>
              <td className={tdCls}>{fmtStatement(row.working_capital)}</td>
              <td className={cn(tdCls, "font-semibold text-ink")}>{fmtStatement(row.cash_flow)}</td>
              <td className={tdCls}>{fmtNumber(row.discount_factor, 3)}</td>
              <td className={tdCls}>{fmtStatement(row.present_value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const SCENARIOS = [
  { key: "bear", title: "Bear", icon: TrendingDown, what: "lower growth and margin, higher discount rate" },
  { key: "base", title: "Base", icon: Minus, what: "your assumptions as entered" },
  { key: "bull", title: "Bull", icon: TrendingUp, what: "higher growth and margin, lower discount rate" },
] as const;

function Scenarios({ r }: { r: DcfResult }) {
  return (
    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
      {SCENARIOS.map(({ key, title, icon: Icon, what }) => {
        const s = r.scenarios[key];
        const a = s?.assumptions;
        return (
          <div key={key} className={cn("rounded-lg border border-line p-2.5", key === "base" && "border-line-strong bg-surface-2")}>
            <div className="flex items-center gap-1.5 text-[11.5px] font-semibold text-ink"><Icon className="size-3.5 text-muted" /> {title} case</div>
            <div className="num mt-1 text-[16px] font-semibold text-ink">
              {isNum(s?.value_per_share) ? rupees(s.value_per_share) : <span className="dash" title={s?.reason ?? "Not available with these assumptions"}>{DASH}</span>}
            </div>
            {!isNum(s?.value_per_share) && s?.reason ? <div className="text-[11px] leading-snug text-warn">{s.reason}</div> : null}
            {a ? (
              <ul className="mt-1 space-y-0.5 text-[11px] leading-snug text-muted">
                <li>Sales growth <span className="num text-ink">{a.growth_shift === 0 ? "as entered" : `${fracPct(a.growth_shift, 1, true).replace("%", "")} pts a year`}</span></li>
                <li>EBITDA margin <span className="num text-ink">{a.margin_shift === 0 ? "as entered" : `${fracPct(a.margin_shift, 1, true).replace("%", "")} pts`}</span></li>
                <li>Discount rate <span className="num text-ink">{fracPct(a.discount_rate, 1)}</span></li>
              </ul>
            ) : <div className="mt-1 text-[11px] text-faint">{what}</div>}
          </div>
        );
      })}
    </div>
  );
}

function Sensitivity({ r }: { r: DcfResult }) {
  const s = r.sensitivity;
  const midRow = Math.floor(s.discount_rates.length / 2);
  const midCol = Math.floor(s.terminal_growths.length / 2);
  const price = r.price;
  const rateName = r.method === "fcfe" ? "Cost of equity" : "WACC";
  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] border-separate border-spacing-0">
          <caption className="sr-only">Estimated value per share for each discount rate (rows) and terminal growth (columns)</caption>
          <thead>
            <tr>
              <th scope="col" className={cn(thCls, "text-left normal-case tracking-normal")}>{rateName} ↓ · Terminal growth →</th>
              {s.terminal_growths.map((g, j) => (
                <th key={j} scope="col" className={cn(thCls, j === midCol && "text-ink")}>{fracPct(g, 1)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {s.discount_rates.map((rate, i) => (
              <tr key={i}>
                <th scope="row" className={cn(tdCls, "bg-surface-2 text-left font-semibold", i === midRow ? "text-ink" : "text-muted")}>{fracPct(rate, 1)}</th>
                {s.terminal_growths.map((_, j) => {
                  const v = s.values[i]?.[j];
                  const centre = i === midRow && j === midCol;
                  const above = isNum(v) && isNum(price) && v >= price;
                  return (
                    <td
                      key={j}
                      className={cn(tdCls, above && "bg-up-soft", centre && "font-semibold text-ink outline-2 -outline-offset-2 outline-accent")}
                    >
                      {isNum(v) ? (
                        <>
                          {above ? <span className="mr-1 text-[9px] text-up" aria-hidden>▲</span> : null}
                          {rupees(v)}
                          {above ? <span className="sr-only"> (above the price)</span> : null}
                        </>
                      ) : <span className="dash" title="No value: the discount rate must be above the terminal growth rate">{DASH}</span>}
                      {centre ? <span className="sr-only"> (your inputs)</span> : null}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-1.5 text-[11px] leading-snug text-faint">
        The outlined cell uses your inputs.{isNum(price) ? ` ▲ and shading mark estimates at or above the last close of ${rupees(price)}.` : ""}
        {" "}“{DASH}” means the combination has no value (the discount rate is not above the terminal growth).
      </div>
    </div>
  );
}

function ReverseDcf({ r }: { r: DcfResult }) {
  const rev = r.reverse;
  let sentence: string;
  if (!rev) sentence = "A reverse DCF needs the latest price, which is not available for this company.";
  else if (isNum(rev.implied_growth)) {
    const years = rev.years ?? r.inputs.stages[0]?.[0];
    sentence = `Today's price assumes sales growth of ${fracPct(rev.implied_growth, 1)} a year for the first ${years} years.`;
  } else sentence = `No single growth rate explains today's price: ${rev.reason ?? "the model could not solve for it"}.`;
  return (
    <div className="rounded-lg border border-line px-3 py-2.5">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-faint"><FormulaTip id="reverse_dcf">Reverse DCF</FormulaTip></div>
      <div className="mt-0.5 text-[13px] font-medium text-ink">{sentence}</div>
      <div className="mt-0.5 text-[11.5px] leading-snug text-muted">
        Every other assumption is kept as you entered it. Compare this with the growth the company has actually delivered.
      </div>
    </div>
  );
}

function Outputs({ r, asOf }: { r: DcfResult; asOf: string | null }) {
  const positive = r.value_per_share > 0;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        <Tile label={<FormulaTip id={r.method === "fcfe" ? "dcf_fcfe" : "dcf_fcff"}>Estimated value per share</FormulaTip>} note="An estimate from your assumptions">
          {rupees(r.value_per_share)}
        </Tile>
        <Tile label="Price, last close" note={asOf ? fmtDate(asOf) : undefined}>
          {isNum(r.price) ? rupees(r.price) : <span className="dash" title="No price is loaded for this company">{DASH}</span>}
        </Tile>
        <Tile label={<FormulaTip id="margin_of_safety">Margin of safety</FormulaTip>} note={isNum(r.margin_of_safety) ? mosWords(r.margin_of_safety) : positive ? "needs the latest price" : "not measured when the estimate is zero or negative"}>
          <Mos v={r.margin_of_safety} reason={positive ? "The latest price is missing" : "The model gives no positive value, so a margin of safety cannot be measured"} />
        </Tile>
      </div>
      {r.warning ? (
        <div className="flex items-start gap-2 rounded-lg bg-warn-soft px-3 py-2 text-[12px] leading-snug text-warn" role="status">
          <AlertTriangle className="mt-px size-4 shrink-0" /> <span>{r.warning}</span>
        </div>
      ) : null}
      <Card title="From cash flows to value per share">
        <div className="space-y-3">
          <Bridge r={r} />
          <TerminalShare share={r.terminal_share} years={r.rows.length} />
        </div>
      </Card>
      <ReverseDcf r={r} />
      <Card title="Bear, base and bull" right={<span>growth, margin and discount rate shifted together</span>}>
        <Scenarios r={r} />
      </Card>
      <Card title="Sensitivity: value per share" bodyClassName="p-2.5">
        <Sensitivity r={r} />
      </Card>
      <Card title="Year-by-year forecast" right={<span>{statementUnit()}</span>} bodyClassName="p-0">
        <CashFlowTable r={r} />
      </Card>
    </div>
  );
}

// ----------------------------------------------------------------------------- the panel

export function DcfPanel({ id, summary, method, form, onForm, onCurrent }: {
  id: string; summary: ValuationSummary; method: "fcff" | "fcfe"; form: DcfForm; onForm: (f: DcfForm) => void;
  onCurrent: (s: Saveable | null) => void;
}) {
  useSettings();
  const { inputs, invalid, problem } = useMemo(() => inputsFromForm(form, method), [form, method]);
  const body = useMemo(() => (inputs ? JSON.stringify({ method, inputs }) : null), [method, inputs]);
  const sent = useDebounced(body, 300);
  const q = useQuery({
    queryKey: ["valuation-dcf", id, sent],
    queryFn: () => post<DcfResult>(`/api/company/${encodeURIComponent(id)}/valuation/dcf`, JSON.parse(sent as string) as { method: string; inputs: DcfInputs }),
    enabled: sent !== null,
    retry: false,
    staleTime: 5 * 60_000,
  });
  const [lastGood, setLastGood] = useState<DcfResult | null>(null);
  useEffect(() => {
    if (q.data) setLastGood(q.data);
  }, [q.data]);

  const fresh = body !== null && body === sent ? q.data ?? null : null;
  const shown = fresh ?? lastGood;
  const waiting = body !== null && (body !== sent || q.isFetching);
  const rejected = q.error instanceof ApiError && q.error.status === 422 ? q.error.message : null;
  const failed = q.isError && !rejected ? q.error : null;
  const message = problem ?? rejected;

  useEffect(() => {
    onCurrent(fresh && inputs ? {
      method: fresh.method, inputs: inputs as unknown as Record<string, unknown>,
      result: { value_per_share: fresh.value_per_share, equity_value: fresh.equity_value, enterprise_value: fresh.enterprise_value, margin_of_safety: fresh.margin_of_safety, terminal_share: fresh.terminal_share },
      price: fresh.price, data_as_of: fresh.data_as_of,
    } : null);
  }, [fresh, inputs, onCurrent]);

  return (
    <div className="grid grid-cols-1 items-start gap-3 xl:grid-cols-[400px_minmax(0,1fr)]">
      <AssumptionsForm summary={summary} method={method} form={form} onForm={onForm} invalid={invalid} message={message} keptResult={shown !== null} />
      <div className="min-w-0">
        <div className="mb-1.5 flex min-h-5 items-center justify-between gap-2 text-[11.5px] text-muted" aria-live="polite">
          <span>
            {shown ? `${shown.method === "fcfe" ? "Free cash flow to equity" : "Free cash flow to the firm"}, ${shown.rows.length}-year forecast` : ""}
            {shown && !fresh && message ? <span className="ml-2 font-medium text-warn">Showing the last result that worked, not your current inputs.</span> : null}
          </span>
          <span className="flex items-center gap-2">
            {waiting ? <span className="flex items-center gap-1 text-faint"><Loader2 className="size-3.5 animate-spin" /> Recalculating…</span> : null}
            <ShareMenu size="sm" className="h-6 px-2 text-[11.5px]" what="this valuation (an estimate under your assumptions, not a target)"
              disabled={!fresh} spec={() => dcfSpec(summary, fresh as DcfResult)}
              filename={`${(summary.symbol || id).replace(/[^A-Za-z0-9]+/g, "_")}_DCF_${method}`} />
          </span>
        </div>
        {failed ? <ErrorState error={failed} retry={() => q.refetch()} className="rounded-xl border border-line bg-surface py-8" /> : null}
        {shown ? (
          <div className={cn("transition-opacity", !fresh && "opacity-50")} aria-busy={!fresh} data-stale={!fresh || undefined}>
            <Outputs r={shown} asOf={shown.data_as_of ?? summary.data_as_of} />
          </div>
        ) : failed || message ? null : (
          <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={10} /></div>
        )}
      </div>
    </div>
  );
}
