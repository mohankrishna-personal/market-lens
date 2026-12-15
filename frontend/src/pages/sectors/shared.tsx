import type { ReactNode } from "react";
import { DASH, fmtNumber, isNum } from "@/lib/format";
import type { Formula, SectorSummary } from "@/lib/types";

export const PERIODS = [
  { key: "change_pct", label: "1D", long: "1 day" },
  { key: "return_1w", label: "1W", long: "1 week" },
  { key: "return_1m", label: "1M", long: "1 month" },
  { key: "return_3m", label: "3M", long: "3 months" },
  { key: "return_6m", label: "6M", long: "6 months" },
  { key: "return_1y", label: "1Y", long: "1 year" },
] as const;
export type PeriodKey = (typeof PERIODS)[number]["key"];
export type ReturnMode = "absolute" | "relative";

export function sectorReturn(s: SectorSummary, period: PeriodKey, mode: ReturnMode): number | null {
  const v = mode === "relative" ? s[`${period}_vs_market`] : s[period];
  return isNum(v) ? v : null;
}

/** "+1.59%" / "−0.07%": the sign is always printed, so direction never depends on colour. */
export function signedPct(v: number | null | undefined, decimals = 2): string {
  if (!isNum(v)) return DASH;
  const text = fmtNumber(Math.abs(v), decimals, "international");
  const zero = Number(text) === 0;
  return `${zero ? "" : v > 0 ? "+" : "−"}${text}%`;
}

/** Cell tint for a return: hue by sign, strength by size against the column's largest move. Zero and missing stay plain. */
export function tint(v: number | null, scale: number): string | undefined {
  if (!isNum(v) || v === 0 || !(scale > 0)) return undefined;
  const strength = Math.min(1, Math.abs(v) / scale);
  return `color-mix(in srgb, var(${v > 0 ? "--up-fill" : "--down-fill"}) ${Math.round(8 + strength * 40)}%, transparent)`;
}

/** Header hover card for a sector figure: what it is, the formula behind each company's number, and how it is combined. */
export function FigureTip({ title, formula, how }: { title: string; formula?: Formula; how: ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="font-semibold">{title}</div>
      {formula ? <div className="text-muted">{formula.meaning}</div> : null}
      {formula ? <div><span className="text-faint">Formula: </span>{formula.formula}</div> : null}
      <div className="text-faint">{how}</div>
    </div>
  );
}

export const MEDIAN_HOW = "Shown for the sector as the median of its companies that have the figure (at least three are needed).";
