import type { CompareCompany, CompareRow } from "@/lib/types";

/** Used until the API has answered; the payload's own `max` wins once it has. */
export const DEFAULT_MAX = 4;

/** One colour slot and one dash pattern per column, so a line is never told apart by colour alone. */
export const SERIES: { color: string; dash: string | undefined; stroke: string }[] = [
  { color: "var(--s1)", dash: undefined, stroke: "solid line" },
  { color: "var(--s2)", dash: "7 4", stroke: "dashed line" },
  { color: "var(--s3)", dash: "2 3", stroke: "dotted line" },
  { color: "var(--s4)", dash: "9 3 2 3", stroke: "dash-dot line" },
];

export const KIND_NAME: Record<string, string> = { bank: "Bank", nbfc: "NBFC", insurance: "Insurer" };

/** "RELIANCE, tcs ,,RELIANCE" -> ["RELIANCE", "tcs"]: trimmed, blanks and repeats dropped, order kept. */
export function parseIds(raw: string | undefined): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const part of (raw ?? "").split(",")) {
    const id = part.trim();
    const key = id.toUpperCase();
    if (!id || seen.has(key)) continue;
    seen.add(key);
    out.push(id);
  }
  return out;
}

const LENDER_ONLY = new Set(["nim", "gnpa_pct", "nnpa_pct", "cet1_pct"]);
const NOT_FOR_LENDERS = new Set(["roce", "opm", "debt_to_equity", "cfo_to_pat", "fcf"]);

/** Why a cell is blank. The API sends null without a reason, so only the cases it documents are named. */
export function missingReason(company: CompareCompany, key: string): string {
  if (!company.in_snapshot) return "Not in the latest market snapshot (not traded recently), so no figures are shown";
  const lender = company.financial_kind === "bank" || company.financial_kind === "nbfc";
  if (LENDER_ONLY.has(key) && !lender) return "Reported by banks and NBFCs only";
  if (NOT_FOR_LENDERS.has(key) && lender) return "Does not apply to banks and NBFCs, so it is left blank";
  if (!company.basis) return "Not available: no financial statements are loaded for this company, or the figure needs data it does not have";
  return "Not available for this company: an input is missing or the figure does not apply";
}

/**
 * The API takes a row's direction from the formula it cites. "Red flags" is a count, where fewer is
 * better, but it cites the forensics score, where higher is better, so it arrives marked the wrong
 * way round (the company with the most flags as the better one). While it arrives like that, the row
 * is shown with no marker and no direction rather than a false one; once the API sends the right
 * direction for it, this stops applying by itself.
 */
export function directionUnreliable(row: CompareRow): boolean {
  return row.key === "red_flags" && row.higher_is_better === true;
}
