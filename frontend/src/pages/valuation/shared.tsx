import { type ReactNode, useEffect, useState } from "react";
import { Tip } from "@/components/ui/tooltip";
import { arrow, DASH, fmtNumber, isNum, trend } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import type { DcfInputs } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Methods the Lab can show, in the words used on screen. "reverse" is part of the DCF output, not a tab. */
export const METHOD_LABEL: Record<string, string> = {
  fcff: "DCF (FCFF)", fcfe: "DCF (FCFE)", eps_multiple: "EPS growth and exit multiple", book_value: "Book value model",
  ddm: "Dividend discount", graham: "Graham number", residual_income: "Residual income", pb_roe: "P/B justified by ROE",
};
export const METHOD_FORMULA: Record<string, string> = {
  fcff: "dcf_fcff", fcfe: "dcf_fcfe", eps_multiple: "eps_multiple", book_value: "book_value_model", ddm: "ddm",
  graham: "graham_number", residual_income: "residual_income", pb_roe: "justified_pb",
};
export const isDcf = (method: string): method is "fcff" | "fcfe" => method === "fcff" || method === "fcfe";
export const methodLabel = (method: string) => METHOD_LABEL[method] ?? method.replace(/_/g, " ");

/** What a panel hands to "Save": the assumptions and the result they produced. */
export interface Saveable {
  method: string;
  inputs: Record<string, unknown>;
  result: { value_per_share: number | null; equity_value?: number | null; enterprise_value?: number | null; margin_of_safety: number | null; terminal_share?: number | null };
  price: number | null;
  data_as_of: string | null;
}

// ----------------------------------------------------------------------------- numbers in forms

/** 0.1877 -> "18.77": the form works in percentages, the API in fractions. */
export const pctText = (fraction: number) => String(Number((fraction * 100).toFixed(6)));
/** 18.77 -> 0.1877 without floating-point dust. */
export const toFraction = (pct: number) => Number((pct / 100).toFixed(8));
export const plainText = (v: number, decimals = 4) => String(Number(v.toFixed(decimals)));

export function parseNum(text: string): number | null {
  const t = text.trim().replace(/,/g, "").replace(/−/g, "-");
  if (t === "") return null;
  const v = Number(t);
  return Number.isFinite(v) ? v : null;
}

/** A rupee amount per share; a negative estimate keeps its sign in front of the symbol. */
export function rupees(v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  return `${v < 0 ? "−" : ""}₹${fmtNumber(Math.abs(v), 2)}`;
}

/** A fraction shown as a percentage, e.g. 0.12 -> "12.0%". */
export function fracPct(v: number | null | undefined, decimals = 1, signed = false): string {
  if (!isNum(v)) return DASH;
  const p = v * 100;
  const sign = p < 0 ? "−" : signed && p > 0 ? "+" : "";
  return `${sign}${fmtNumber(Math.abs(p), decimals, "international")}%`;
}

// ----------------------------------------------------------------------------- the DCF form

export interface DcfForm {
  base_revenue: number;                 // starting sales from the statements; not edited here
  stages: { years: string; growth: string }[];
  ebitda_margin: string;
  tax_rate: string;
  depreciation_pct: string;
  capex_pct: string;
  wc_pct: string;
  discount_rate: string;
  terminal_growth: string;
  net_debt: string;                     // Rs crore
  minority_interest: string;            // Rs crore
  shares: string;                       // crore shares
  interest: string;                     // Rs crore a year (FCFE)
  debt_funding: string;                 // % of reinvestment funded by debt (FCFE)
}

export const DCF_PCT_KEYS = ["ebitda_margin", "tax_rate", "depreciation_pct", "capex_pct", "wc_pct", "discount_rate", "terminal_growth", "debt_funding"] as const;
export const DCF_AMOUNT_KEYS = ["net_debt", "minority_interest", "interest"] as const;
export type DcfPctKey = (typeof DCF_PCT_KEYS)[number];
export type DcfAmountKey = (typeof DCF_AMOUNT_KEYS)[number];
export type DcfFieldKey = DcfPctKey | DcfAmountKey | "shares";

export function formFromInputs(i: DcfInputs): DcfForm {
  return {
    base_revenue: i.base_revenue,
    stages: i.stages.map(([years, growth]) => ({ years: String(years), growth: pctText(growth) })),
    ebitda_margin: pctText(i.ebitda_margin), tax_rate: pctText(i.tax_rate), depreciation_pct: pctText(i.depreciation_pct),
    capex_pct: pctText(i.capex_pct), wc_pct: pctText(i.wc_pct), discount_rate: pctText(i.discount_rate),
    terminal_growth: pctText(i.terminal_growth), debt_funding: pctText(i.debt_funding),
    net_debt: plainText(i.net_debt, 2), minority_interest: plainText(i.minority_interest, 2), interest: plainText(i.interest, 2),
    shares: plainText(i.shares / 1e7, 7),
  };
}

const FIELD_NAMES: Record<DcfFieldKey, string> = {
  ebitda_margin: "EBITDA margin", tax_rate: "the tax rate", depreciation_pct: "depreciation", capex_pct: "capital expenditure",
  wc_pct: "working capital", discount_rate: "the discount rate", terminal_growth: "terminal growth", debt_funding: "the share funded by debt",
  net_debt: "net debt", minority_interest: "minority interest", interest: "interest", shares: "the share count",
};

/** Inputs one method does not use (their boxes are hidden or greyed out), so a blank there never blocks the other method. */
const UNUSED: Record<"fcff" | "fcfe", DcfFieldKey[]> = { fcff: ["interest", "debt_funding"], fcfe: ["net_debt", "minority_interest"] };

/** The form as the API wants it (fractions, a share count), or the fields that are not numbers yet. */
export function inputsFromForm(f: DcfForm, method: "fcff" | "fcfe"): { inputs: DcfInputs | null; invalid: Set<string>; problem: string | null } {
  const invalid = new Set<string>();
  const need = (key: DcfFieldKey): number => {
    const v = parseNum(f[key]);
    if (v === null && !UNUSED[method].includes(key)) invalid.add(key);
    return v ?? 0;
  };
  const stages: [number, number][] = f.stages.map((s, i) => {
    const years = parseNum(s.years);
    const growth = parseNum(s.growth);
    if (years === null || !Number.isInteger(years)) invalid.add(`stage-${i}-years`);
    if (growth === null) invalid.add(`stage-${i}-growth`);
    return [years ?? 0, toFraction(growth ?? 0)];
  });
  const inputs: DcfInputs = {
    base_revenue: f.base_revenue, stages,
    ebitda_margin: toFraction(need("ebitda_margin")), tax_rate: toFraction(need("tax_rate")),
    depreciation_pct: toFraction(need("depreciation_pct")), capex_pct: toFraction(need("capex_pct")), wc_pct: toFraction(need("wc_pct")),
    discount_rate: toFraction(need("discount_rate")), terminal_growth: toFraction(need("terminal_growth")),
    net_debt: need("net_debt"), minority_interest: need("minority_interest"), shares: Math.round(need("shares") * 1e7),
    debt_funding: toFraction(need("debt_funding")), interest: need("interest"),
  };
  if (invalid.size === 0) return { inputs, invalid, problem: null };
  const first = [...invalid][0];
  const stage = /^stage-(\d+)-(years|growth)$/.exec(first);
  const what = stage
    ? stage[2] === "years" ? `a whole number of years for stage ${Number(stage[1]) + 1}` : `a growth rate for stage ${Number(stage[1]) + 1}`
    : `a number for ${FIELD_NAMES[first as DcfFieldKey]}`;
  return { inputs: null, invalid, problem: `Enter ${what} to recalculate.` };
}

/** A saved snapshot's inputs, checked before they are put back into the form. */
export function asDcfInputs(raw: Record<string, unknown>): DcfInputs | null {
  const n = (k: string) => (isNum(raw[k]) ? (raw[k] as number) : null);
  const stages = Array.isArray(raw.stages) ? raw.stages : null;
  if (!stages || !stages.length || !stages.every((s) => Array.isArray(s) && isNum(s[0]) && isNum(s[1]))) return null;
  const keys = ["base_revenue", "ebitda_margin", "tax_rate", "depreciation_pct", "capex_pct", "wc_pct", "discount_rate", "terminal_growth"];
  if (keys.some((k) => n(k) === null)) return null;
  return {
    base_revenue: n("base_revenue")!, stages: (stages as [number, number][]).map(([y, g]) => [y, g]),
    ebitda_margin: n("ebitda_margin")!, tax_rate: n("tax_rate")!, depreciation_pct: n("depreciation_pct")!, capex_pct: n("capex_pct")!,
    wc_pct: n("wc_pct")!, discount_rate: n("discount_rate")!, terminal_growth: n("terminal_growth")!,
    net_debt: n("net_debt") ?? 0, minority_interest: n("minority_interest") ?? 0, shares: n("shares") ?? 0,
    debt_funding: n("debt_funding") ?? 0, interest: n("interest") ?? 0,
  };
}

// ----------------------------------------------------------------------------- small display pieces

/** A label whose hover card gives the meaning and formula from the formula catalogue. */
export function FormulaTip({ id, children, extra, className }: { id: string; children: ReactNode; extra?: ReactNode; className?: string }) {
  const f = useFormulas()[id];
  if (!f && !extra) return <span className={className}>{children}</span>;
  return (
    <Tip
      content={
        <div className="space-y-1.5">
          {f ? <div className="font-semibold">{f.name}</div> : null}
          {f ? <div className="text-muted">{f.meaning}</div> : null}
          {f ? <div><span className="text-faint">Formula: </span>{f.formula}</div> : null}
          {f?.notes ? <div className="text-faint">{f.notes}</div> : null}
          {extra ? <div className={cn(f && "border-t border-line pt-1.5", "text-muted")}>{extra}</div> : null}
        </div>
      }
    >
      <span tabIndex={0} className={cn("cursor-help rounded-sm decoration-dotted underline-offset-4 hover:underline", className)}>{children}</span>
    </Tip>
  );
}

/** Margin of safety: arrow, sign and colour together, so the direction never depends on colour alone. */
export function Mos({ v, reason, className }: { v: number | null | undefined; reason?: string | null; className?: string }) {
  if (!isNum(v)) {
    return <span className={cn("num dash", className)} title={reason ?? "Needs a positive estimate and today's price"}>{DASH}</span>;
  }
  const t = trend(v);
  return (
    <span className={cn("num whitespace-nowrap", t === "up" && "text-up", t === "down" && "text-down", className)}>
      {arrow(v)} {v > 0 ? "+" : v < 0 ? "−" : ""}{fmtNumber(Math.abs(v), Math.abs(v) >= 100 ? 0 : 1, "international")}%
    </span>
  );
}

export function mosWords(v: number | null | undefined): string {
  if (!isNum(v)) return "";
  if (v > 0) return "today's price is below this estimate";
  if (v < 0) return "today's price is above this estimate";
  return "today's price equals this estimate";
}

/** One labelled number box in a form. The unit sits inside the box and in the accessible name. */
export function NumberField({ label, unit, value, onChange, invalid, disabled, hint, placeholder, className }: {
  label: string; unit: string; value: string; onChange: (v: string) => void; invalid?: boolean; disabled?: boolean; hint?: ReactNode;
  placeholder?: string; className?: string;
}) {
  return (
    <label className={cn("block", className)}>
      <span className="mb-0.5 block text-[11.5px] leading-tight text-muted">{label}</span>
      <span className="relative block">
        <input
          type="text"
          inputMode="decimal"
          autoComplete="off"
          spellCheck={false}
          aria-label={`${label} (${unit})`}
          aria-invalid={invalid || undefined}
          disabled={disabled}
          placeholder={placeholder}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className={cn(
            "num h-7 w-full rounded-md border border-line-strong bg-surface pl-2 pr-[52px] text-right text-[12.5px] text-ink placeholder:text-faint",
            "focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 disabled:bg-surface-2 disabled:text-faint",
            invalid && "border-down",
          )}
        />
        <span className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-[10.5px] text-faint" aria-hidden>{unit}</span>
      </span>
      {hint ? <span className="mt-0.5 block text-[10.5px] leading-snug text-faint">{hint}</span> : null}
    </label>
  );
}

/** The latest value, but only after it has stopped changing for `ms` (the first value passes straight through). */
export function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

/** A headline figure with its label above and a short note below. */
export function Tile({ label, children, note, className }: { label: ReactNode; children: ReactNode; note?: ReactNode; className?: string }) {
  return (
    <div className={cn("rounded-lg bg-surface-2 px-3 py-2", className)}>
      <div className="text-[11px] text-muted">{label}</div>
      <div className="num mt-0.5 text-[17px] font-semibold leading-tight text-ink">{children}</div>
      {note ? <div className="mt-0.5 text-[11px] leading-snug text-faint">{note}</div> : null}
    </div>
  );
}
