import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Loader2, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Num } from "@/components/Num";
import { Card, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { ApiError, post } from "@/lib/api";
import { DASH, fmtDate, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { Metric, ModelValue, ValuationSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FormulaTip, METHOD_FORMULA, methodLabel, Mos, mosWords, NumberField, parseNum, pctText, plainText, rupees, type Saveable, Tile, toFraction, useDebounced } from "./shared";

type Kind = "pct" | "years" | "x";
interface ModelField {
  key: string;
  label: string;
  kind: Kind;
  start: string | ((s: ValuationSummary) => string);   // "" leaves the field to the model's own default
  blank?: string;                                      // what a blank field means, in words
  hint?: string;
}
export type ModelForm = Record<string, string>;

const ownRoe = (s: ValuationSummary) => (isNum(s.per_share.roe.v) ? plainText(s.per_share.roe.v, 2) : "");
const ownPb = (s: ValuationSummary) => {
  const pb = s.bands.find((b) => b.key === "pb")?.current;
  return isNum(pb) ? plainText(pb, 2) : "";
};
const coe: ModelField = { key: "discount_rate", label: "Cost of equity", kind: "pct", start: "13", hint: "The yearly return you require" };

/** Each model's inputs. Starting values are neutral placeholders or the company's own latest figures; every one is editable. */
export const MODELS: Record<string, { about: string; fields: ModelField[] }> = {
  eps_multiple: {
    about: "Grow earnings per share for a few years, value them at an exit P/E, and discount that back to today.",
    fields: [
      { key: "growth", label: "EPS growth a year", kind: "pct", start: "10" },
      { key: "years", label: "Years of growth", kind: "years", start: "5" },
      { key: "exit_pe", label: "Exit P/E", kind: "x", start: "15", hint: "The multiple assumed at the end" },
      { key: "discount_rate", label: "Discount rate", kind: "pct", start: "13", hint: "The yearly return you require" },
    ],
  },
  book_value: {
    about: "Compound book value at the retained part of ROE, value it at an exit P/B, add the dividends paid on the way, and discount to today.",
    fields: [
      { key: "roe", label: "Return on equity", kind: "pct", start: ownRoe, blank: "12% is assumed", hint: "Starts at the company's latest ROE" },
      { key: "payout", label: "Dividend payout", kind: "pct", start: "20", hint: "Share of profit paid out" },
      { key: "years", label: "Years", kind: "years", start: "5" },
      { key: "exit_pb", label: "Exit P/B", kind: "x", start: ownPb, blank: "2.0 is assumed", hint: "Starts at today's P/B" },
      { key: "discount_rate", label: "Discount rate", kind: "pct", start: "13", hint: "The yearly return you require" },
    ],
  },
  ddm: {
    about: "The present value of all future dividends, starting from the latest dividend per share.",
    fields: [
      { key: "growth", label: "Dividend growth a year, for ever", kind: "pct", start: "5" },
      coe,
      { key: "high_growth", label: "Faster growth at first (optional)", kind: "pct", start: "", blank: "one growth rate throughout" },
      { key: "high_years", label: "Years of faster growth (optional)", kind: "years", start: "", blank: "none" },
    ],
  },
  graham: { about: "Benjamin Graham's ceiling for a defensive investor. It has no assumptions to set: only earnings and book value per share.", fields: [] },
  residual_income: {
    about: "Book value plus the value of the profit earned above the cost of equity. Used for banks and other lenders.",
    fields: [
      { key: "roe", label: "Return on equity", kind: "pct", start: ownRoe, blank: "12% is assumed", hint: "Starts at the company's latest ROE" },
      coe,
      { key: "years", label: "Years the ROE is held", kind: "years", start: "10" },
      { key: "payout", label: "Dividend payout", kind: "pct", start: "20", hint: "Share of profit paid out" },
      { key: "terminal_growth", label: "Growth afterwards", kind: "pct", start: "0" },
    ],
  },
  pb_roe: {
    about: "The price-to-book multiple that a lender's ROE supports, applied to its book value per share.",
    fields: [
      { key: "roe", label: "Return on equity", kind: "pct", start: ownRoe, blank: "12% is assumed", hint: "Starts at the company's latest ROE" },
      coe,
      { key: "growth", label: "Long-run growth", kind: "pct", start: "5" },
    ],
  },
};

const UNIT: Record<Kind, string> = { pct: "%", years: "years", x: "x" };

export function startingForm(method: string, summary: ValuationSummary): ModelForm {
  const out: ModelForm = {};
  for (const f of MODELS[method]?.fields ?? []) out[f.key] = typeof f.start === "function" ? f.start(summary) : f.start;
  return out;
}

/** A saved snapshot's params (fractions) back as form text (percentages). */
export function formFromParams(method: string, params: Record<string, unknown>): ModelForm {
  const out: ModelForm = {};
  for (const f of MODELS[method]?.fields ?? []) {
    const v = params[f.key];
    out[f.key] = isNum(v) ? (f.kind === "pct" ? pctText(v) : plainText(v, 4)) : "";
  }
  return out;
}

function paramsFromForm(method: string, form: ModelForm): { params: Record<string, number> | null; invalid: Set<string>; problem: string | null } {
  const params: Record<string, number> = {};
  const invalid = new Set<string>();
  let problem: string | null = null;
  for (const f of MODELS[method]?.fields ?? []) {
    const text = (form[f.key] ?? "").trim();
    if (text === "") continue;                               // omitted: the model's default applies
    const v = parseNum(text);
    if (v === null || (f.kind === "years" && (!Number.isInteger(v) || v < 0))) {
      invalid.add(f.key);
      problem ??= f.kind === "years" ? `Enter a whole number for “${f.label}”.` : `Enter a number for “${f.label}”.`;
      continue;
    }
    params[f.key] = f.kind === "pct" ? toFraction(v) : v;
  }
  return { params: invalid.size ? null : params, invalid, problem };
}

function PerShare({ label, metric, value }: { label: string; metric: Metric; value: number | null }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-line/70 py-1 last:border-b-0">
      <span className="text-muted">{label}</span>
      <Num m={{ ...metric, v: value }} title={label} className="text-ink" />
    </div>
  );
}

export function ModelPanel({ id, summary, method, form, onForm, onCurrent }: {
  id: string; summary: ValuationSummary; method: string; form: ModelForm; onForm: (f: ModelForm) => void;
  onCurrent: (s: Saveable | null) => void;
}) {
  useSettings();
  const formulas = useFormulas();
  const model = MODELS[method];
  const { params, invalid, problem } = useMemo(() => paramsFromForm(method, form), [method, form]);
  const body = useMemo(() => (params ? JSON.stringify({ method, params }) : null), [method, params]);
  const sent = useDebounced(body, 300);
  const q = useQuery({
    queryKey: ["valuation-model", id, sent],
    queryFn: () => post<ModelValue>(`/api/company/${encodeURIComponent(id)}/valuation/model`, JSON.parse(sent as string) as { method: string; params: Record<string, number> }),
    enabled: sent !== null && Boolean(model),
    retry: false,
    staleTime: 5 * 60_000,
  });
  const [lastGood, setLastGood] = useState<ModelValue | null>(null);
  useEffect(() => {
    if (q.data) setLastGood(q.data);
  }, [q.data]);

  const fresh = body !== null && body === sent && q.data?.method === method ? q.data : null;
  const shown = fresh ?? (lastGood?.method === method ? lastGood : null);
  const waiting = body !== null && (body !== sent || q.isFetching);
  const rejected = q.error instanceof ApiError && q.error.status === 422 ? q.error.message : null;
  const failed = q.isError && !rejected ? q.error : null;
  const message = problem ?? rejected;

  useEffect(() => {
    onCurrent(fresh && params ? {
      method, inputs: params, result: { value_per_share: fresh.value_per_share, margin_of_safety: fresh.margin_of_safety },
      price: fresh.price, data_as_of: fresh.data_as_of,
    } : null);
  }, [fresh, params, method, onCurrent]);

  if (!model) {
    return <div className="rounded-xl border border-line bg-surface p-4 text-[12.5px] text-muted">This method is not available in the Lab yet.</div>;
  }
  const quick = summary.quick.find((x) => x.id === method);
  const formula = formulas[METHOD_FORMULA[method]];
  const blanks = model.fields.filter((f) => f.blank && (form[f.key] ?? "").trim() === "");

  return (
    <div className="grid grid-cols-1 items-start gap-3 xl:grid-cols-[400px_minmax(0,1fr)]">
      <div className="space-y-2">
        <Card
          title="Assumptions"
          right={model.fields.length ? (
            <Button size="sm" variant="ghost" onClick={() => onForm(startingForm(method, summary))} title="Put back the starting values">
              <RotateCcw /> Reset
            </Button>
          ) : null}
        >
          <div className="space-y-3">
            <p className="text-[12px] leading-snug text-muted">{model.about}</p>
            {model.fields.length ? (
              <div className="grid grid-cols-2 gap-x-2.5 gap-y-2">
                {model.fields.map((f) => (
                  <NumberField
                    key={f.key}
                    label={f.label}
                    unit={UNIT[f.kind]}
                    value={form[f.key] ?? ""}
                    onChange={(v) => onForm({ ...form, [f.key]: v })}
                    invalid={invalid.has(f.key)}
                    placeholder={f.blank ? "blank" : undefined}
                    hint={(form[f.key] ?? "").trim() === "" && f.blank ? `Blank: ${f.blank}` : f.hint}
                  />
                ))}
              </div>
            ) : (
              <div className="rounded-lg bg-surface-2 px-3 py-2 text-[12px] text-muted">Nothing to set: the result depends only on the per-share figures shown alongside.</div>
            )}
            {model.fields.length ? (
              <p className="text-[11px] leading-snug text-faint">
                The starting values are neutral placeholders or the company's own latest figures, not forecasts: set your own.
                {blanks.length ? " A blank field is left to the model's default." : ""}
              </p>
            ) : null}
          </div>
        </Card>
        {message ? (
          <div role="alert" className="flex items-start gap-2 rounded-lg border border-down/40 bg-down-soft px-3 py-2 text-[12px] leading-snug text-down">
            <AlertTriangle className="mt-px size-4 shrink-0" />
            <span><span className="font-semibold">These assumptions cannot be valued. </span>{message}</span>
          </div>
        ) : null}
      </div>

      <div className="min-w-0">
        <div className="mb-1.5 flex h-5 items-center justify-between gap-2 text-[11.5px] text-muted" aria-live="polite">
          <span>{methodLabel(method)}</span>
          {waiting ? <span className="flex items-center gap-1 text-faint"><Loader2 className="size-3.5 animate-spin" /> Recalculating…</span> : null}
        </div>
        {failed ? <ErrorState error={failed} retry={() => q.refetch()} className="rounded-xl border border-line bg-surface py-8" /> : null}
        {shown ? (
          <div className={cn("space-y-3 transition-opacity", !fresh && "opacity-50")} aria-busy={!fresh}>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <Tile label={<FormulaTip id={METHOD_FORMULA[method]}>Estimated value per share</FormulaTip>} note={isNum(shown.value_per_share) ? "An estimate from your assumptions" : undefined}>
                {isNum(shown.value_per_share) ? rupees(shown.value_per_share) : <span className="dash" title={shown.reason ?? "The model gives no value with these inputs"}>{DASH}</span>}
              </Tile>
              <Tile label="Price, last close" note={shown.data_as_of ? fmtDate(shown.data_as_of) : undefined}>
                {isNum(shown.price) ? rupees(shown.price) : <span className="dash" title="No price is loaded for this company">{DASH}</span>}
              </Tile>
              <Tile label={<FormulaTip id="margin_of_safety">Margin of safety</FormulaTip>} note={isNum(shown.margin_of_safety) ? mosWords(shown.margin_of_safety) : "needs a positive estimate and the latest price"}>
                <Mos v={shown.margin_of_safety} reason={shown.reason ?? undefined} />
              </Tile>
            </div>
            {!isNum(shown.value_per_share) ? (
              <div className="flex items-start gap-2 rounded-lg bg-warn-soft px-3 py-2 text-[12px] leading-snug text-warn" role="status">
                <AlertTriangle className="mt-px size-4 shrink-0" />
                <span>No value can be worked out: {shown.reason ?? "an input is missing"}.</span>
              </div>
            ) : null}
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              <Card title="Per-share figures the model used" right={<span>hover for the working</span>}>
                <div className="text-[12.5px]">
                  <PerShare label="Earnings per share (TTM)" metric={summary.per_share.eps} value={shown.per_share.eps} />
                  <PerShare label="Book value per share" metric={summary.per_share.bvps} value={shown.per_share.bvps} />
                  <PerShare label="Dividend per share" metric={summary.per_share.dps} value={shown.per_share.dps} />
                  <PerShare label="Return on equity" metric={summary.per_share.roe} value={shown.per_share.roe_pct} />
                </div>
              </Card>
              <Card title="How it is worked out">
                <div className="space-y-2 text-[12px] leading-snug">
                  {formula ? (
                    <>
                      <div className="text-muted">{formula.meaning}</div>
                      <div><span className="text-faint">Formula: </span><span className="text-ink">{formula.formula}</span></div>
                      {formula.notes ? <div className="text-faint">{formula.notes}</div> : null}
                    </>
                  ) : <div className="text-muted">{model.about}</div>}
                  {quick ? (
                    <div className="border-t border-line pt-2 text-muted">
                      For comparison, with history-based assumptions ({quick.assumptions}):{" "}
                      <span className="num font-medium text-ink">
                        {isNum(quick.value) ? rupees(quick.value) : <span className="dash" title={quick.reason ?? "Not available"}>{DASH}</span>}
                      </span>
                      {!isNum(quick.value) && quick.reason ? <span className="text-faint"> ({quick.reason})</span> : null}
                    </div>
                  ) : null}
                </div>
              </Card>
            </div>
          </div>
        ) : failed || message ? null : (
          <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={6} /></div>
        )}
      </div>
    </div>
  );
}
