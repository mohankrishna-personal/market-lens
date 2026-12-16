import { arrow, DASH, fmtNumber, fmtPct, fmtStatement, isNum, trend } from "@/lib/format";
import type { Metric } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Signed growth figure: arrow + sign + colour, so direction never depends on colour alone. */
export function Growth({ v, reason, className }: { v: number | null | undefined; reason?: string; className?: string }) {
  if (!isNum(v)) {
    return <span className={cn("num dash", className)} title={reason ?? "Needs the comparable earlier period with a positive base"}>{DASH}</span>;
  }
  const t = trend(v);
  return (
    <span className={cn("num whitespace-nowrap", t === "up" && "text-up", t === "down" && "text-down", className)}>
      {arrow(v)}{v > 0 ? "+" : v < 0 ? "−" : ""}{fmtNumber(Math.abs(v), Math.abs(v) >= 100 ? 0 : 1, "international")}%
    </span>
  );
}

/** Cell text for a statement or ratio value in its unit. */
export function cellText(v: number | null | undefined, unit: string): string {
  if (!isNum(v)) return DASH;
  if (unit === "pct") return fmtPct(v, Math.abs(v) >= 100 ? 0 : 1);
  if (unit === "INR_CR") return fmtStatement(v);
  if (unit === "days") return fmtNumber(v, 0);
  return fmtNumber(v, 2);
}

/** Add a plain-English explanation to a header figure the API sends without a formula. */
export function explain(m: Metric | undefined, extra: Partial<Metric>): Metric | undefined {
  return m ? { ...m, ...extra } : undefined;
}

export const thBase = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted";
export const tdBase = "whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-[12.5px]";

export const BASIS_NAME: Record<string, string> = { C: "Consolidated", S: "Standalone" };
