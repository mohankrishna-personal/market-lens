import type { ReactNode } from "react";
import { Tip } from "@/components/ui/tooltip";
import { arrow, DASH, fmtNumber, fmtUnit, isNum, trend } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { Metric } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS_NOTE: Record<string, string> = {
  estimated: "Estimated: an input was approximated (see the formula notes).",
  adjusted: "Adjusted: restated from the reported figure.",
  imported: "Imported from a file you supplied.",
  demo: "Demonstration data, not real.",
};

function label(key: string) {
  return key.replace(/_/g, " ");
}

/** The explanation shown on hover: meaning, formula, the inputs used, period, basis and source. */
export function MetricTip({ m, title }: { m: Metric; title?: string }) {
  const formulas = useFormulas();
  const f = formulas[m.id ?? m.formula_id ?? ""];
  const name = title ?? m.name ?? f?.name;
  const meaning = m.meaning ?? f?.meaning;
  const formula = m.formula ?? f?.formula;
  const notes = m.notes ?? f?.notes;
  const inputs = Object.entries(m.inputs ?? {});
  const meta = [m.period, m.basis === "C" ? "Consolidated" : m.basis === "S" ? "Standalone" : null].filter(Boolean).join(" · ");
  return (
    <div className="space-y-1.5">
      {name ? <div className="font-semibold">{name}</div> : null}
      {meaning ? <div className="text-muted">{meaning}</div> : null}
      {!isNum(m.v) ? (
        <div className="rounded bg-warn-soft px-1.5 py-1 text-warn">Not available: {(m.reason ?? "no data for this figure").replace(/\.$/, "")}.</div>
      ) : null}
      {formula ? (
        <div>
          <span className="text-faint">Formula: </span>
          <span>{formula}</span>
        </div>
      ) : null}
      {inputs.length ? (
        <div className="grid grid-cols-[1fr_auto] gap-x-3 border-t border-line pt-1.5">
          {inputs.map(([k, v]) => (
            <div key={k} className="contents">
              <span className="text-muted capitalize">{label(k)}</span>
              <span className="num text-right">{isNum(v) ? fmtNumber(v, Math.abs(v) >= 1000 ? 0 : 2) : DASH}</span>
            </div>
          ))}
        </div>
      ) : null}
      {notes ? <div className="text-faint">{notes}</div> : null}
      {meta || m.source ? (
        <div className="border-t border-line pt-1.5 text-faint">
          {meta}
          {meta && m.source ? <br /> : null}
          {m.source ? `Source: ${m.source}` : null}
        </div>
      ) : null}
      {m.status && STATUS_NOTE[m.status] ? <div className="text-faint">{STATUS_NOTE[m.status]}</div> : null}
    </div>
  );
}

/** A number with its explanation on hover. Missing values render "—" and say why. */
export function Num({ m, title, className, signed, colored, prefix, format }: {
  m: Metric | null | undefined; title?: string; className?: string; signed?: boolean; colored?: boolean; prefix?: ReactNode;
  format?: (v: number) => string;
}) {
  useSettings(); // re-render when the number format changes
  if (!m) return <span className={cn("num dash", className)}>{DASH}</span>;
  const ok = isNum(m.v);
  const t = trend(m.v);
  const text = ok ? (format ? format(m.v as number) : fmtUnit(m.v, m.unit)) : DASH;
  return (
    <Tip content={<MetricTip m={m} title={title} />}>
      <span
        tabIndex={0}
        className={cn(
          "num cursor-help rounded-sm decoration-dotted underline-offset-4 hover:underline",
          !ok && "dash", colored && ok && t === "up" && "text-up", colored && ok && t === "down" && "text-down", className,
        )}
      >
        {prefix}
        {signed && ok ? `${arrow(m.v)} ` : ""}
        {signed && ok && (m.v as number) > 0 ? "+" : ""}
        {text}
        {m.status === "estimated" && ok ? <sup className="ml-0.5 text-[9px] text-faint">est</sup> : null}
      </span>
    </Tip>
  );
}

/** Signed percentage chip with an arrow, so direction never relies on colour alone. */
export function Change({ v, className, decimals = 2 }: { v: number | null | undefined; className?: string; decimals?: number }) {
  if (!isNum(v)) return <span className={cn("num dash", className)} title="Not available">{DASH}</span>;
  const t = trend(v);
  return (
    <span className={cn("num whitespace-nowrap", t === "up" && "text-up", t === "down" && "text-down", className)}>
      {arrow(v)} {v > 0 ? "+" : v < 0 ? "−" : ""}
      {fmtNumber(Math.abs(v), decimals, "international")}%
    </span>
  );
}

export function BasisBadge({ basis, className }: { basis?: string | null; className?: string }) {
  if (!basis) return null;
  const consolidated = basis === "C";
  return (
    <Tip content={consolidated ? "Consolidated figures (the company with its subsidiaries)." : "Standalone figures: consolidated statements are not loaded for this company, so the parent company alone is shown."}>
      <span className={cn("rounded px-1 py-px text-[10px] font-semibold", consolidated ? "bg-surface-3 text-muted" : "bg-warn-soft text-warn", className)}>
        {consolidated ? "C" : "S"}
      </span>
    </Tip>
  );
}
