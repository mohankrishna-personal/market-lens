/**
 * Number formatting. Indian grouping (1,23,45,678; lakh and crore) by default, with a
 * switch to international (millions and billions). Missing values are always "—":
 * never 0, never NaN.
 */
export type NumberFormat = "indian" | "international";
export type Unit = "pct" | "x" | "INR_CR" | "INR" | "days" | "score" | "count" | "flag" | "text" | "INR_ABS";

export const DASH = "—";

let current: NumberFormat = "indian";
export function setNumberFormat(f: NumberFormat) {
  current = f;
}
export function getNumberFormat(): NumberFormat {
  return current;
}

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function locale(fmt: NumberFormat) {
  return fmt === "indian" ? "en-IN" : "en-US";
}

export function fmtNumber(v: number | null | undefined, decimals = 2, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  return new Intl.NumberFormat(locale(fmt), { minimumFractionDigits: decimals, maximumFractionDigits: decimals }).format(v);
}

/** Decimals that keep a table readable: fewer as the number grows. */
function autoDecimals(v: number): number {
  const a = Math.abs(v);
  if (a >= 1000) return 0;
  if (a >= 100) return 1;
  return 2;
}

/** A value held in Rs crore. Indian: "₹1,23,456 Cr". International: "₹1.23 T" / "₹12.3 B" / "₹45 M". */
export function fmtCrore(v: number | null | undefined, fmt: NumberFormat = current, withSymbol = true): string {
  if (!isNum(v)) return DASH;
  if (v < 0) return `-${fmtCrore(-v, fmt, withSymbol)}`;     // "-₹12 Cr", never "₹-12 Cr"
  const sym = withSymbol ? "₹" : "";
  if (fmt === "indian") {
    const a = Math.abs(v);
    if (a >= 100000) return `${sym}${fmtNumber(v / 100000, 2, fmt)} L Cr`;
    return `${sym}${fmtNumber(v, autoDecimals(v), fmt)} Cr`;
  }
  const millions = v * 10; // 1 crore = 10 million
  const a = Math.abs(millions);
  if (a >= 1e6) return `${sym}${fmtNumber(millions / 1e6, 2, fmt)} T`;
  if (a >= 1e3) return `${sym}${fmtNumber(millions / 1e3, 2, fmt)} B`;
  return `${sym}${fmtNumber(millions, autoDecimals(millions), fmt)} M`;
}

/** Plain crore figure for dense statement tables (no symbol, no suffix). */
export function fmtStatement(v: number | null | undefined, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  if (fmt === "international") return fmtNumber(v * 10, Math.abs(v * 10) >= 100 ? 0 : 1, fmt);
  return fmtNumber(v, Math.abs(v) >= 100 ? 0 : 2, fmt);
}

export function statementUnit(fmt: NumberFormat = current): string {
  return fmt === "indian" ? "Rs crore" : "Rs million";
}

export function fmtPrice(v: number | null | undefined, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  if (v < 0) return `-₹${fmtNumber(-v, 2, fmt)}`;             // the sign before the symbol
  return `₹${fmtNumber(v, 2, fmt)}`;
}

export function fmtPct(v: number | null | undefined, decimals = 1, signed = false): string {
  if (!isNum(v)) return DASH;
  const s = fmtNumber(Math.abs(v), decimals, "international");
  const sign = v < 0 ? "−" : signed && v > 0 ? "+" : "";
  return `${sign}${s}%`;
}

/** A raw count (shares, volume). Indian: lakh/crore. International: K/M/B. */
export function fmtCount(v: number | null | undefined, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  if (fmt === "indian") {
    if (a >= 1e7) return `${fmtNumber(v / 1e7, 2, fmt)} Cr`;
    if (a >= 1e5) return `${fmtNumber(v / 1e5, 2, fmt)} L`;
    return fmtNumber(v, 0, fmt);
  }
  if (a >= 1e9) return `${fmtNumber(v / 1e9, 2, fmt)} B`;
  if (a >= 1e6) return `${fmtNumber(v / 1e6, 2, fmt)} M`;
  if (a >= 1e3) return `${fmtNumber(v / 1e3, 1, fmt)} K`;
  return fmtNumber(v, 0, fmt);
}

export function fmtUnit(v: number | null | undefined, unit: Unit | string, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  switch (unit) {
    case "pct":
      return fmtPct(v, Math.abs(v) >= 100 ? 0 : 1);
    case "INR_CR":
      return fmtCrore(v, fmt);
    case "INR":
      return fmtPrice(v, fmt);
    case "days":
      return fmtNumber(v, 0, fmt);
    case "score":
      return fmtNumber(v, Math.abs(v) >= 10 ? 0 : 1, fmt);
    case "count":
      return fmtCount(v, fmt);
    case "flag":
      return v ? "Yes" : "No";
    case "x":
    default:
      return fmtNumber(v, Math.abs(v) >= 100 ? 1 : 2, fmt);
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-12-14" -> "14 Dec 2026". Parsed by hand so the date never shifts with the time zone. */
export function fmtDate(iso: string | null | undefined, withYear = true): string {
  if (!iso) return DASH;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const d = `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}`;
  return withYear ? `${d} ${m[1]}` : d;
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return DASH;
  const d = new Date(iso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false,
  }).format(d) + " IST";
}

export function trend(v: number | null | undefined): "up" | "down" | "flat" {
  if (!isNum(v) || v === 0) return "flat";
  return v > 0 ? "up" : "down";
}

export function arrow(v: number | null | undefined): string {
  const t = trend(v);
  return t === "up" ? "▲" : t === "down" ? "▼" : "";
}

/** CAGR between two prices over a number of days (used by the chart's measure tool). */
export function cagr(start: number, end: number, days: number): number | null {
  if (!(start > 0) || !(end > 0) || days < 365) return null;
  return (Math.pow(end / start, 365.25 / days) - 1) * 100;
}

/** A rupee amount (not crore): "₹1,23,457" (no paise from ₹1,000 up), "₹512.40" below. `signed` adds + for gains. */
export function fmtMoney(v: number | null | undefined, opts: { signed?: boolean; paise?: boolean } = {}, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  const dec = opts.paise || a < 1000 ? 2 : 0;
  const sign = v < 0 ? "−" : opts.signed && v > 0 ? "+" : "";
  return `${sign}₹${fmtNumber(a, dec, fmt)}`;
}

/** A rate held as a fraction (0.1234) shown as a percentage ("12.3%"). */
export function fmtRate(v: number | null | undefined, decimals = 1, signed = true): string {
  return isNum(v) ? fmtPct(v * 100, decimals, signed) : DASH;
}

/** A quantity that may hold fractions (mutual-fund units): whole numbers without decimals, else up to 3. */
export function fmtQty(v: number | null | undefined, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  return Number.isInteger(v) ? fmtNumber(v, 0, fmt) : new Intl.NumberFormat(fmt === "indian" ? "en-IN" : "en-US", { maximumFractionDigits: 3 }).format(v);
}

/** A rupee amount short enough for a chart axis: "₹45,000", "₹1.4 L", "₹2.3 Cr" (international: "₹45K", "₹1.4M"). */
export function fmtMoneyShort(v: number | null | undefined, fmt: NumberFormat = current): string {
  if (!isNum(v)) return DASH;
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (fmt === "indian") {
    if (a >= 1e7) return `${sign}₹${fmtNumber(a / 1e7, a >= 1e9 ? 0 : 1, fmt)} Cr`;
    if (a >= 1e5) return `${sign}₹${fmtNumber(a / 1e5, 1, fmt)} L`;
    return `${sign}₹${fmtNumber(a, 0, fmt)}`;
  }
  if (a >= 1e6) return `${sign}₹${fmtNumber(a / 1e6, 1, fmt)}M`;
  if (a >= 1e3) return `${sign}₹${fmtNumber(a / 1e3, 0, fmt)}K`;
  return `${sign}₹${fmtNumber(a, 0, fmt)}`;
}
