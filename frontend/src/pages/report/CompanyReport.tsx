/**
 * The one-page company report (spec 6.14): a print-ready A4 sheet. Everything on it comes from the API routes the
 * company page already uses; nothing is calculated here. Missing figures are "—" with the reason on hover, and
 * the sheet is always drawn as white paper, whatever the app theme, so it prints and shares the same way.
 */
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";
import { ArrowLeft, Check, Printer, Share2, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, ApiError, qs } from "@/lib/api";
import { arrow, DASH, fmtDate, fmtDateTime, fmtNumber, fmtPct, fmtPrice, fmtStatement, fmtUnit, isNum, statementUnit } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { isNative, native } from "@/lib/native";
import { useSettings } from "@/lib/settings";
import { lastYear } from "@/lib/share/specs";
import type {
  CompanyHeader, Financials, Light, Metric, Period, PriceSeries, ProsConsPayload, RatiosView, ScorecardPayload, ShareholdingPayload, StatementRow,
} from "@/lib/types";
import { cn } from "@/lib/utils";

export const REPORT_DISCLAIMER = "For education and research only. Not investment advice.";
const MAX_FLAGS = 4;
const MAX_POINTS = 3;

// ----------------------------------------------------------------------------- small pieces

function Missing({ reason }: { reason?: string | null }) {
  return <span className="text-faint" title={reason ?? "Not available"}>{DASH}</span>;
}

/** A figure in a dense table: statements in crore (or million), percentages, per-share rupees, multiples. */
function figure(v: number | null | undefined, unit: string): string | null {
  if (!isNum(v)) return null;
  if (unit === "INR_CR") return fmtStatement(v);
  if (unit === "pct") return fmtPct(v, 1);
  if (unit === "INR") return fmtNumber(v, 2);
  if (unit === "days") return fmtNumber(v, 0);
  return fmtNumber(v, 2);
}

function Section({ title, right, children, className }: { title: string; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("ml-avoid-break min-w-0", className)}>
      <div className="mb-1 flex items-baseline justify-between gap-2 border-b border-line-strong pb-0.5">
        <h2 className="text-[8.5px] font-bold uppercase tracking-[0.08em] text-ink">{title}</h2>
        {right ? <span className="truncate text-[7.5px] text-faint">{right}</span> : null}
      </div>
      {children}
    </section>
  );
}

/** Said in place of a section that has nothing to show, with the API's own reason. */
function Unavailable({ children }: { children: ReactNode }) {
  return <p className="py-1 text-[8.5px] leading-snug text-muted"><span className="text-faint">{DASH}</span> {children}</p>;
}

function Tile({ label, m, text, hint }: { label: string; m?: Metric | null; text?: string | null; hint?: string | null }) {
  const value = text !== undefined ? text : m && isNum(m.v) ? fmtUnit(m.v, m.unit) : null;
  return (
    <div className="min-w-0 rounded-[3px] bg-surface-2 px-1.5 py-1" title={m?.period ?? undefined}>
      <div className="truncate text-[7px] font-medium uppercase tracking-wide text-muted">{label}</div>
      <div className="num truncate text-[10.5px] font-semibold leading-tight text-ink">{value ?? <Missing reason={m?.reason ?? hint} />}</div>
    </div>
  );
}

const LIGHT_BG: Record<"green" | "amber" | "red", string> = { green: "bg-[var(--up-fill)]", amber: "bg-[var(--warn)]", red: "bg-[var(--down-fill)]" };
const LIGHT_WORD: Record<"green" | "amber" | "red", string> = { green: "strong", amber: "middling", red: "weak" };

function Dot({ light }: { light: Light }) {
  return <span aria-hidden className={cn("inline-block size-[5px] shrink-0 rounded-full", light ? LIGHT_BG[light] : "border border-line-strong")} />;
}

// ----------------------------------------------------------------------------- tables

interface RowDef {
  label: string;
  from: "fin" | "ratio";
  key: string;
  unit: string;
}
const ANNUAL_ROWS: Record<"general" | "bank", RowDef[]> = {
  general: [
    { label: "Sales", from: "fin", key: "revenue", unit: "INR_CR" },
    { label: "Operating profit", from: "fin", key: "operating_profit", unit: "INR_CR" },
    { label: "OPM %", from: "fin", key: "opm", unit: "pct" },
    { label: "Net profit", from: "fin", key: "pat", unit: "INR_CR" },
    { label: "EPS (Rs)", from: "fin", key: "eps", unit: "INR" },
    { label: "ROE %", from: "ratio", key: "roe", unit: "pct" },
    { label: "ROCE %", from: "ratio", key: "roce", unit: "pct" },
    { label: "Debt / equity", from: "ratio", key: "debt_to_equity", unit: "x" },
  ],
  bank: [
    { label: "Interest earned", from: "fin", key: "interest_earned", unit: "INR_CR" },
    { label: "Net interest income", from: "fin", key: "nii", unit: "INR_CR" },
    { label: "Net profit", from: "fin", key: "pat", unit: "INR_CR" },
    { label: "EPS (Rs)", from: "fin", key: "eps", unit: "INR" },
    { label: "ROE %", from: "ratio", key: "roe", unit: "pct" },
    { label: "ROA %", from: "ratio", key: "roa", unit: "pct" },
    { label: "Net interest margin %", from: "ratio", key: "nim", unit: "pct" },
    { label: "Cost to income %", from: "ratio", key: "cost_to_income", unit: "pct" },
    { label: "Gross NPA %", from: "fin", key: "gnpa_pct", unit: "pct" },
    { label: "Net NPA %", from: "fin", key: "nnpa_pct", unit: "pct" },
  ],
};
const QUARTER_ROWS: Record<"general" | "bank", { label: string; key: string; unit: string; yoy?: boolean }[]> = {
  general: [
    { label: "Sales", key: "revenue", unit: "INR_CR" }, { label: "Sales, YoY %", key: "revenue", unit: "pct", yoy: true },
    { label: "Operating profit", key: "operating_profit", unit: "INR_CR" }, { label: "OPM %", key: "opm", unit: "pct" },
    { label: "Net profit", key: "pat", unit: "INR_CR" }, { label: "Net profit, YoY %", key: "pat", unit: "pct", yoy: true },
    { label: "EPS (Rs)", key: "eps", unit: "INR" },
  ],
  bank: [
    { label: "Interest earned", key: "interest_earned", unit: "INR_CR" }, { label: "Net interest income", key: "nii", unit: "INR_CR" },
    { label: "Provisions", key: "provisions", unit: "INR_CR" },
    { label: "Net profit", key: "pat", unit: "INR_CR" }, { label: "Net profit, YoY %", key: "pat", unit: "pct", yoy: true },
    { label: "EPS (Rs)", key: "eps", unit: "INR" },
  ],
};

function findRow(fin: Financials | undefined, key: string): StatementRow | undefined {
  for (const st of fin?.statements ?? []) {
    const row = st.rows.find((r) => r.key === key);
    if (row) return row;
  }
  return undefined;
}

const th = "px-1 py-[2px] text-right text-[7.5px] font-semibold text-muted whitespace-nowrap";
const td = "num px-1 py-[2px] text-right text-[8.5px] whitespace-nowrap";

function DenseTable({ caption, periods, rows }: {
  caption: string; periods: { key: string; label: string }[]; rows: { label: string; values: (string | null)[]; reason: string; strong?: boolean }[];
}) {
  return (
    <table className="w-full border-collapse">
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr className="border-b border-line">
          <th scope="col" className={cn(th, "text-left")}>&nbsp;</th>
          {periods.map((p) => <th key={p.key} scope="col" className={th}>{p.label}</th>)}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.label} className="border-b border-line/60 last:border-0">
            <th scope="row" className={cn("whitespace-nowrap px-1 py-[2px] text-left text-[8.5px] font-medium", r.strong ? "text-ink" : "text-muted")}>{r.label}</th>
            {r.values.map((v, i) => <td key={periods[i].key} className={cn(td, r.strong && "font-semibold text-ink")}>{v ?? <Missing reason={r.reason} />}</td>)}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function AnnualTable({ fin, ratios, layout }: { fin: Financials; ratios: RatiosView | undefined; layout: "general" | "bank" }) {
  const periods = (fin.periods ?? []).filter((p) => p.type === "A");
  const offset = (fin.periods ?? []).length - periods.length;      // annual views hold only annual periods; be safe anyway
  const lastTen = periods.slice(-10);
  const start = periods.length - lastTen.length + offset;
  const history = ratios?.history;
  const ratioIndex = (p: Period) => history?.periods.findIndex((h) => h.period_end === p.period_end) ?? -1;
  const rows = ANNUAL_ROWS[layout].map((def) => {
    if (def.from === "fin") {
      const row = findRow(fin, def.key);
      return {
        label: def.label, strong: def.key === "revenue" || def.key === "pat" || def.key === "nii",
        values: lastTen.map((_, i) => figure(row?.values[start + i], row?.unit ?? def.unit)),
        reason: row ? "Not reported for this year in the loaded filings" : "This line is not in the loaded statements",
      };
    }
    const row = history?.rows.find((r) => r.id === def.key);
    return {
      label: def.label,
      values: lastTen.map((p) => {
        const j = ratioIndex(p);
        return j >= 0 ? figure(row?.values[j], row?.unit ?? def.unit) : null;
      }),
      reason: row ? "An input is missing for this year (ratios that use averages need the year before as well)" : "This ratio is not available for the company",
    };
  });
  return <DenseTable caption="Annual figures by financial year" periods={lastTen.map((p) => ({ key: p.period_end ?? p.label, label: p.label }))} rows={rows} />;
}

function QuarterTable({ fin, layout }: { fin: Financials; layout: "general" | "bank" }) {
  const all = fin.periods ?? [];
  const lastFour = all.slice(-4);
  const start = all.length - lastFour.length;
  const rows = QUARTER_ROWS[layout].map((def) => {
    const row = findRow(fin, def.key);
    const series = def.yoy ? row?.yoy : row?.values;
    return {
      label: def.label, strong: !def.yoy && (def.key === "revenue" || def.key === "pat" || def.key === "nii"),
      values: lastFour.map((_, i) => {
        const v = series?.[start + i];
        if (!isNum(v)) return null;
        return def.yoy ? fmtPct(v, 1, true) : figure(v, row?.unit ?? def.unit);
      }),
      reason: def.yoy ? "Needs the same quarter a year earlier, with a positive base" : "Not reported for this quarter in the loaded filings",
    };
  });
  return <DenseTable caption="Latest quarters" periods={lastFour.map((p) => ({ key: p.period_end ?? p.label, label: p.label }))} rows={rows} />;
}

// ----------------------------------------------------------------------------- one-year price line

function PriceLine({ prices }: { prices: PriceSeries }) {
  const pts = lastYear(prices);
  const present = pts.filter((p) => isNum(p.v));
  if (present.length < 2) return <Unavailable>Not enough prices are loaded to draw a one-year line.</Unavailable>;
  const values = present.map((p) => p.v as number);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const W = 300;
  const H = 70;
  const x = (i: number) => (i / (pts.length - 1)) * W;
  const y = (v: number) => 3 + (1 - (v - min) / span) * (H - 6);
  // one path segment per unbroken run: a missing day is a gap, never a zero
  let d = "";
  let pen = false;
  pts.forEach((p, i) => {
    if (isNum(p.v)) {
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)} ${y(p.v).toFixed(1)}`;
      pen = true;
    } else pen = false;
  });
  const first = present[0];
  const last = present[present.length - 1];
  return (
    <div>
      <div className="flex items-stretch gap-1">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[62px] min-w-0 flex-1" role="img"
          aria-label={`Daily close from ${fmtDate(first.t)} to ${fmtDate(last.t)}, adjusted for splits and bonuses`}>
          <line x1="0" x2={W} y1={y(max)} y2={y(max)} stroke="var(--grid)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          <line x1="0" x2={W} y1={y(min)} y2={y(min)} stroke="var(--grid)" strokeWidth="1" vectorEffect="non-scaling-stroke" />
          <path d={d} fill="none" stroke="var(--accent)" strokeWidth="1.2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="num flex flex-col justify-between py-px text-right text-[7.5px] text-muted">
          <span>{fmtPrice(max)}</span>
          <span>{fmtPrice(min)}</span>
        </div>
      </div>
      <div className="mt-0.5 flex justify-between text-[7.5px] text-faint">
        <span>{fmtDate(first.t)}</span>
        <span>daily close, adjusted for splits and bonuses</span>
        <span>{fmtDate(last.t)}</span>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- scorecard, flags, holding, pros and cons

function Scorecard({ sc }: { sc: ScorecardPayload }) {
  const models = sc.models;
  const modelLine = [
    isNum(models?.piotroski?.score) ? `Piotroski ${fmtNumber(models.piotroski.score, 0)} of ${models.piotroski.max ?? 9}` : null,
    isNum(models?.altman_z?.score) ? `Altman Z ${fmtNumber(models.altman_z.score, 2)}${models.altman_z.zone ? ` (${models.altman_z.zone} zone)` : ""}` : null,
    isNum(models?.beneish_m?.score) ? `Beneish M ${fmtNumber(models.beneish_m.score, 2)}${models.beneish_m.flag === true ? " (above −1.78)" : ""}` : null,
    isNum(sc.forensics?.score) ? `Forensics ${fmtNumber(sc.forensics.score, 0)} of 100` : null,
  ].filter(Boolean);
  return (
    <div>
      <div className="flex items-baseline gap-1.5">
        <span className="text-[8.5px] text-muted">Composite</span>
        <span className="num text-[13px] font-bold leading-none text-ink">{isNum(sc.composite.score) ? fmtUnit(sc.composite.score, "score") : <Missing reason={sc.composite.reason} />}</span>
        <span className="text-[8px] text-faint">of 100</span>
      </div>
      <ul className="mt-1 space-y-[2px]">
        {sc.pillars.map((p) => (
          <li key={p.key} className="grid grid-cols-[78px_1fr_26px] items-center gap-1 text-[8.5px]">
            <span className="flex items-center gap-1 truncate text-muted"><Dot light={p.light} />{p.title}</span>
            <span className="h-[4px] overflow-hidden rounded-full bg-surface-3" aria-hidden>
              {isNum(p.score) ? <span className={cn("block h-full rounded-full", p.light ? LIGHT_BG[p.light] : "bg-surface-3")} style={{ width: `${Math.max(0, Math.min(10, p.score)) * 10}%` }} /> : null}
            </span>
            <span className="num text-right font-semibold text-ink">
              {isNum(p.score) ? fmtUnit(p.score, "score") : <Missing reason={p.reason ?? "Too few inputs are available"} />}
              <span className="sr-only"> of 10{p.light ? `, ${LIGHT_WORD[p.light]}` : ""}</span>
            </span>
          </li>
        ))}
      </ul>
      {modelLine.length ? <p className="mt-1 text-[7.5px] leading-snug text-muted">{modelLine.join(" · ")}</p> : null}
      <p className="mt-0.5 text-[7px] leading-snug text-faint">Market Lens's own model: pillars 0 to 10, ranked against peers{sc.peer_industry ? ` (${sc.peer_industry})` : ""}.</p>
    </div>
  );
}

const SEVERITY_TONE: Record<string, string> = { high: "bg-down-soft text-down", medium: "bg-warn-soft text-warn", low: "bg-surface-3 text-muted" };
const datesIn = (text: string | null | undefined) => (text ?? "").replace(/\d{4}-\d{2}-\d{2}/g, (d) => fmtDate(d));

function RedFlags({ sc }: { sc: ScorecardPayload }) {
  const fired = sc.flags.filter((f) => f.triggered === true);
  const unchecked = sc.flags.filter((f) => f.triggered === null).length;
  const checked = sc.flags.length - unchecked;
  return (
    <div>
      {fired.length === 0 ? (
        <p className="text-[8.5px] text-muted">None of the {checked} checks that could be run has fired.</p>
      ) : (
        <ul className="space-y-1">
          {fired.slice(0, MAX_FLAGS).map((f) => (
            <li key={f.id} className="text-[8.5px] leading-snug">
              <span className={cn("mr-1 rounded-[2px] px-1 text-[7px] font-semibold uppercase", SEVERITY_TONE[f.severity])}>{f.severity}</span>
              <span className="font-semibold text-ink">{f.title}.</span>{" "}
              <span className="text-muted">{datesIn(f.why)}{f.period ? ` (${datesIn(f.period)})` : ""}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1 text-[7.5px] leading-snug text-faint">
        {fired.length > MAX_FLAGS ? `${fired.length - MAX_FLAGS} more fired: see the Scorecard tab. ` : ""}
        {fired.length} of {checked} checks fired{unchecked ? `; ${unchecked} could not be run for lack of data` : ""}.
      </p>
    </div>
  );
}

function Holding({ sh }: { sh: ShareholdingPayload }) {
  const quarters = sh.quarters ?? [];
  const last = quarters.length - 1;
  const rows = (sh.rows ?? []).filter((r) => r.indent === 0 && r.key !== "public");
  const pledge = sh.pledge?.length ? sh.pledge[sh.pledge.length - 1] : null;
  const points = (v: number | null) => (isNum(v) ? `${v > 0 ? "+" : v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), 2, "international")}` : null);
  return (
    <div>
      <table className="w-full border-collapse">
        <caption className="sr-only">Shareholding pattern, latest quarter</caption>
        <thead>
          <tr className="border-b border-line">
            <th scope="col" className={cn(th, "text-left")}>% of shares</th>
            <th scope="col" className={th}>{quarters[last]?.label ?? DASH}</th>
            <th scope="col" className={th}>3 mo, pts</th>
            <th scope="col" className={th}>1 yr, pts</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className="border-b border-line/60 last:border-0">
              <th scope="row" className="max-w-[120px] truncate px-1 py-[2px] text-left text-[8.5px] font-medium text-muted">{r.label.replace(/ \(.*\)$/, "")}</th>
              <td className={cn(td, "font-semibold text-ink")}>{isNum(r.values[last]) ? fmtNumber(r.values[last], 2, "international") : <Missing reason="Not in this quarter's filing" />}</td>
              <td className={td}>{points(r.change_qoq) ?? <Missing reason="Needs the previous quarter's filing" />}</td>
              <td className={td}>{points(r.change_1y) ?? <Missing reason="Needs the filing of a year earlier" />}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-[7.5px] leading-snug text-muted">
        Promoter shares pledged: <span className="num font-semibold text-ink">{pledge && isNum(pledge.pledged_pct_promoter) ? fmtPct(pledge.pledged_pct_promoter, 2) : DASH}</span>
        {pledge ? ` of promoter holding (${pledge.label})` : " (no pledge disclosure loaded)"}
      </p>
    </div>
  );
}

function Points({ items, empty, tone }: { items: ProsConsPayload["pros"]; empty: string; tone: "up" | "down" }) {
  if (items.length === 0) return <p className="text-[8.5px] text-muted">{empty}</p>;
  return (
    <ul className="space-y-[3px]">
      {items.slice(0, MAX_POINTS).map((p) => (
        <li key={p.rule} className="flex gap-1 text-[8.5px] leading-snug" title={`Rule: ${p.rule}`}>
          <span className={cn("font-bold", tone === "up" ? "text-up" : "text-down")} aria-hidden>{tone === "up" ? "+" : "−"}</span>
          <span className="text-ink">{datesIn(p.text)}{p.period ? <span className="text-faint"> ({datesIn(p.period)})</span> : null}</span>
        </li>
      ))}
      {items.length > MAX_POINTS ? <li className="text-[7.5px] text-faint">{items.length - MAX_POINTS} more on the company page.</li> : null}
    </ul>
  );
}

// ----------------------------------------------------------------------------- the page

type Loaded<T> = { data: T | undefined; isLoading: boolean; error: unknown };
const why = (q: Loaded<unknown>, fallback: string) => (q.error instanceof Error ? `Could not be loaded: ${q.error.message}` : fallback);

export function CompanyReport() {
  useSettings();
  const params = useParams({ strict: false }) as { id?: string };
  const id = params.id ?? "";
  const formulas = useFormulas();
  const sheet = useRef<HTMLDivElement>(null);
  const [pdf, setPdf] = useState<{ kind: "idle" | "busy" | "done" | "failed"; text?: string }>({ kind: "idle" });

  const head = useQuery({ queryKey: ["company", id], queryFn: () => api<CompanyHeader>(`/api/company/${encodeURIComponent(id)}`), enabled: id.length > 0 });
  const h = head.data;
  const isin = h?.isin ?? "";
  const basis = h?.basis ?? undefined;
  const on = Boolean(h);
  const annual = useQuery({ queryKey: ["financials", isin, basis ?? "auto", "annual"], enabled: on, queryFn: () => api<Financials>(`/api/company/${isin}/financials${qs({ basis, view: "annual" })}`) });
  const quarterly = useQuery({ queryKey: ["financials", isin, basis ?? "auto", "quarterly"], enabled: on, queryFn: () => api<Financials>(`/api/company/${isin}/financials${qs({ basis, view: "quarterly" })}`) });
  const ratios = useQuery({ queryKey: ["ratios", isin, basis ?? "auto"], enabled: on, queryFn: () => api<RatiosView>(`/api/company/${isin}/ratios${qs({ basis })}`) });
  const scorecard = useQuery({ queryKey: ["scorecard", isin], enabled: on, queryFn: () => api<ScorecardPayload>(`/api/company/${isin}/scorecard`) });
  const holding = useQuery({ queryKey: ["shareholding", isin], enabled: on, queryFn: () => api<ShareholdingPayload>(`/api/company/${isin}/shareholding`) });
  const proscons = useQuery({ queryKey: ["pros-cons", isin], enabled: on, queryFn: () => api<ProsConsPayload>(`/api/company/${isin}/pros-cons`) });
  const prices = useQuery({ queryKey: ["prices", isin, "share-daily-adjusted"], enabled: on, staleTime: 5 * 60_000, queryFn: () => api<PriceSeries>(`/api/company/${isin}/prices?tf=D&adjusted=true`) });
  const parts = [annual, quarterly, ratios, scorecard, holding, proscons, prices];
  const ready = on && parts.every((q) => !q.isLoading);

  const symbol = h ? h.nse_symbol ?? h.bse_symbol ?? h.bse_code ?? h.isin : id;
  useEffect(() => {
    if (!h) return;
    const before = document.title;
    document.title = `${symbol} one-page report · Market Lens`;      // the name macOS offers for "Save as PDF"
    return () => { document.title = before; };
  }, [h, symbol]);

  if (head.isLoading) return <div className="p-4"><div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={12} /></div></div>;
  if (head.error || !h) {
    const notFound = head.error instanceof ApiError && head.error.status === 404;
    return (
      <div className="p-4">
        <div className="rounded-xl border border-line bg-surface">
          {notFound || !id ? <EmptyState title={id ? `No company matches “${id}”` : "No company selected"}>Open a company first, then choose Share › One-page report.</EmptyState>
            : <ErrorState error={head.error} retry={() => head.refetch()} />}
        </div>
      </div>
    );
  }

  const inApp = isNative();
  const layout: "general" | "bank" = (annual.data?.layout ?? ratios.data?.layout ?? (h.financial_kind === "bank" || h.financial_kind === "nbfc" ? "bank" : "general")) === "bank" ? "bank" : "general";
  const usedBasis = annual.data?.basis ?? ratios.data?.basis ?? h.basis ?? null;
  const pct = h.change_pct?.v;
  const chg = h.change?.v;
  const lastAnnual = annual.data?.periods?.length ? annual.data.periods[annual.data.periods.length - 1] : null;
  const lastQuarter = quarterly.data?.periods?.length ? quarterly.data.periods[quarterly.data.periods.length - 1] : null;

  const onPrint = () => void native.print();
  const onSharePdf = async () => {
    setPdf({ kind: "busy" });
    const root = document.documentElement;
    // The PDF is taken from the page as it is on screen, so show only the sheet while it is taken.
    root.classList.add("ml-capture");
    try {
      await new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done())));
      const box = sheet.current?.getBoundingClientRect();
      const rect = box ? { x: Math.floor(box.left + window.scrollX), y: Math.floor(box.top + window.scrollY), width: Math.ceil(box.width), height: Math.ceil(box.height) } : undefined;
      const outcome = await native.pagePdf(`${symbol}_report.pdf`, "share", rect);
      setPdf(outcome === "printed" ? { kind: "idle" } : { kind: "done", text: "Shared" });
    } catch (e) {
      setPdf({ kind: "failed", text: e instanceof Error ? e.message : "The PDF could not be made." });
    } finally {
      root.classList.remove("ml-capture");
    }
    setTimeout(() => setPdf((s) => (s.kind === "busy" ? s : { kind: "idle" })), 4000);
  };

  const keyTiles: { label: string; m?: Metric | null; text?: string | null }[] = [
    { label: "Market cap", m: h.market_cap },
    ...(h.is_financial ? [] : [{ label: "Enterprise value", m: h.enterprise_value }]),
    ...Object.entries(h.key_ratios ?? {}).map(([k, m]) => ({ label: formulas[k]?.name ?? m.name ?? k.replace(/_/g, " "), m })),
    { label: "52-week high", m: h.high_52w },
    { label: "52-week low", m: h.low_52w },
  ];

  return (
    <div className="min-h-full bg-bg p-4 print:bg-white print:p-0">
      <div className="no-print mx-auto mb-3 flex max-w-[1040px] flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Button asChild variant="ghost"><Link to="/company/$id" params={{ id: h.isin }}><ArrowLeft />{symbol}</Link></Button>
          <h1 className="text-[15px] font-semibold text-ink">One-page report</h1>
          <span className="text-[12px] text-muted">A4, print-ready. {ready ? "" : "Loading the figures…"}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {pdf.kind === "failed" ? <span className="flex items-center gap-1 text-[12px] text-down" role="alert"><TriangleAlert className="size-3.5" />{pdf.text}</span> : null}
          <Button variant="primary" onClick={onPrint} disabled={!ready} title={inApp ? "The macOS print sheet: print it, or choose PDF › Save as PDF" : "Your browser's print dialog: print it, or save it as a PDF"}>
            <Printer />Print / Save as PDF
          </Button>
          <Button onClick={() => void onSharePdf()} disabled={!ready || pdf.kind === "busy"}
            title={inApp ? "Make a PDF of this page and open the Mac share sheet" : "The Mac share sheet is in the Market Lens app. Here this opens the print dialog, where you can save a PDF."}>
            {pdf.kind === "done" ? <Check /> : <Share2 />}{pdf.kind === "busy" ? "Preparing…" : pdf.kind === "done" ? pdf.text : "Share PDF"}
          </Button>
        </div>
      </div>

      <div ref={sheet} className="ml-paper ml-sheet" data-testid="report-sheet" data-report-ready={ready ? "true" : "false"}>
        {/* ---- header */}
        <header className="ml-avoid-break flex items-start justify-between gap-4 border-b-2 border-accent pb-1.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <h1 className="text-[17px] font-bold leading-tight tracking-tight text-ink">{h.name}</h1>
              {usedBasis ? (
                <span className={cn("rounded-[2px] px-1 py-px text-[7.5px] font-bold", usedBasis === "C" ? "bg-surface-3 text-muted" : "bg-warn-soft text-warn")}
                  title={usedBasis === "C" ? "Consolidated figures (the company with its subsidiaries)" : "Standalone figures: the parent company alone"}>
                  {usedBasis === "C" ? "C · Consolidated" : "S · Standalone"}
                </span>
              ) : null}
              {h.is_financial ? <span className="rounded-[2px] bg-accent-soft px-1 py-px text-[7.5px] font-bold text-accent">{h.financial_kind === "bank" ? "Bank" : h.financial_kind === "nbfc" ? "NBFC" : "Insurer"}</span> : null}
              {h.status !== "active" ? <span className="rounded-[2px] bg-warn-soft px-1 py-px text-[7.5px] font-bold text-warn">Not trading recently</span> : null}
            </div>
            <div className="mt-0.5 flex flex-wrap gap-x-2 text-[8.5px] text-muted">
              {h.nse_symbol ? <span>NSE <span className="num font-semibold text-ink">{h.nse_symbol}</span></span> : null}
              {h.bse_code ? <span>BSE <span className="num font-semibold text-ink">{h.bse_code}</span></span> : null}
              <span className="num">{h.isin}</span>
              <span>{[h.sector, h.industry].filter(Boolean).join(" › ") || `Sector ${DASH}`}</span>
            </div>
          </div>
          <div className="shrink-0 text-right">
            <div className="flex items-baseline justify-end gap-1.5">
              <span className="num text-[17px] font-bold leading-tight text-ink">{isNum(h.price.v) ? fmtPrice(h.price.v) : <Missing reason={h.price.reason ?? "No prices loaded"} />}</span>
              {isNum(pct) ? (
                <span className={cn("num text-[9.5px] font-semibold", pct > 0 ? "text-up" : pct < 0 ? "text-down" : "text-muted")}>
                  {arrow(pct)} {isNum(chg) ? `${chg > 0 ? "+" : chg < 0 ? "−" : ""}${fmtNumber(Math.abs(chg), 2)} ` : ""}({fmtPct(pct, 2, true)})
                </span>
              ) : null}
            </div>
            <div className="text-[8px] text-muted">{h.as_of_label ?? "No prices loaded"}</div>
          </div>
        </header>

        {/* ---- key numbers */}
        <div className="ml-avoid-break mt-2 grid grid-cols-7 gap-1" aria-label="Key numbers">
          {keyTiles.map((t) => <Tile key={t.label} label={t.label} m={t.m} />)}
        </div>

        {/* ---- ten years */}
        <Section className="mt-2.5" title={layout === "bank" ? "Up to ten years · bank and NBFC measures" : "Up to ten years"}
          right={`${statementUnit()} · a year with no filing loaded is left out, not filled in`}>
          {annual.isLoading ? <SkeletonRows rows={4} className="p-0" /> : annual.data?.available && annual.data.periods?.length
            ? <AnnualTable fin={annual.data} ratios={ratios.data?.available ? ratios.data : undefined} layout={layout} />
            : <Unavailable>{why(annual, annual.data?.reason ?? "No annual statements are loaded for this company.")}</Unavailable>}
        </Section>

        {/* ---- quarters and price */}
        <div className="mt-2.5 grid grid-cols-[1.15fr_1fr] gap-4">
          <Section title="Latest four quarters" right={statementUnit()}>
            {quarterly.isLoading ? <SkeletonRows rows={3} className="p-0" /> : quarterly.data?.available && quarterly.data.periods?.length
              ? <QuarterTable fin={quarterly.data} layout={layout} />
              : <Unavailable>{why(quarterly, quarterly.data?.reason ?? "No quarterly results are loaded for this company.")}</Unavailable>}
          </Section>
          <Section title="Price, last 12 months" right={isNum(h.low_52w?.v) && isNum(h.high_52w?.v) ? `52-week range ${fmtPrice(h.low_52w?.v)} to ${fmtPrice(h.high_52w?.v)}` : undefined}>
            {prices.isLoading ? <SkeletonRows rows={2} className="p-0" /> : prices.data ? <PriceLine prices={prices.data} /> : <Unavailable>{why(prices, "No price history is loaded.")}</Unavailable>}
          </Section>
        </div>

        {/* ---- scorecard, red flags, shareholding */}
        <div className="mt-2.5 grid grid-cols-[0.9fr_1.2fr_1.1fr] gap-4">
          <Section title="Scorecard">
            {scorecard.isLoading ? <SkeletonRows rows={3} className="p-0" /> : scorecard.data?.available
              ? <Scorecard sc={scorecard.data} /> : <Unavailable>{why(scorecard, scorecard.data?.reason ?? "The scorecard needs financial statements.")}</Unavailable>}
          </Section>
          <Section title="Red flags, with the evidence">
            {scorecard.isLoading ? <SkeletonRows rows={3} className="p-0" /> : scorecard.data?.available
              ? <RedFlags sc={scorecard.data} /> : <Unavailable>{why(scorecard, scorecard.data?.reason ?? "Red-flag checks need financial statements.")}</Unavailable>}
          </Section>
          <Section title="Shareholding">
            {holding.isLoading ? <SkeletonRows rows={3} className="p-0" /> : holding.data?.available && holding.data.quarters?.length
              ? <Holding sh={holding.data} /> : <Unavailable>{why(holding, holding.data?.reason ?? "No shareholding pattern is loaded for this company.")}</Unavailable>}
          </Section>
        </div>

        {/* ---- pros and cons */}
        <Section className="mt-2.5" title="What the numbers say · from fixed rules, not opinion">
          {proscons.isLoading ? <SkeletonRows rows={2} className="p-0" /> : proscons.data?.available ? (
            <div className="grid grid-cols-2 gap-4">
              <div>
                <div className="mb-0.5 text-[7.5px] font-semibold uppercase tracking-wide text-up">In its favour</div>
                <Points items={proscons.data.pros} empty="No rule in the company's favour fired." tone="up" />
              </div>
              <div>
                <div className="mb-0.5 text-[7.5px] font-semibold uppercase tracking-wide text-down">Against it</div>
                <Points items={proscons.data.cons} empty="No rule against the company fired." tone="down" />
              </div>
            </div>
          ) : <Unavailable>{why(proscons, proscons.data?.reason ?? "The rules need financial statements.")}</Unavailable>}
        </Section>

        {/* ---- sources and disclaimer */}
        <footer className="ml-avoid-break mt-2.5 border-t border-line-strong pt-1 text-[7.5px] leading-[1.45] text-muted">
          <p>
            <span className="font-semibold text-ink">Data sources. </span>
            Prices: {h.price.source ?? "not recorded"}, {h.as_of ? fmtDate(h.as_of) : DASH} (end of day; adjusted for splits and bonuses in the chart).{" "}
            Statements: {annual.data?.source ?? h.fundamentals_source ?? "none loaded"}
            {usedBasis ? `, ${usedBasis === "C" ? "consolidated (C)" : "standalone (S)"}` : ""}
            {h.fundamentals_status ? `, ${h.fundamentals_status}` : ""}
            {lastAnnual ? `; latest year ${lastAnnual.label}${lastAnnual.filed_at ? ` filed ${fmtDate(lastAnnual.filed_at)}` : ""}` : ""}
            {lastQuarter ? `; latest quarter ${lastQuarter.label}${lastQuarter.filed_at ? ` filed ${fmtDate(lastQuarter.filed_at)}` : ""}` : ""}
            {h.fundamentals_retrieved_at ? `; retrieved ${fmtDateTime(h.fundamentals_retrieved_at)}` : ""}.{" "}
            Shareholding: {holding.data?.available ? `${holding.data.source ?? "not recorded"}${holding.data.latest_filed_at ? `, filed ${fmtDate(holding.data.latest_filed_at)}` : ""}` : "none loaded"}.{" "}
            Scores and red flags: Market Lens's own rules{scorecard.data?.as_of ? `, as of ${fmtDate(scorecard.data.as_of)}` : ""}.
            {h.classification_source ? ` Sector: ${h.classification_source}.` : ""}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center justify-between gap-x-3">
            <span><span className="font-semibold text-ink">Market Lens</span> · {REPORT_DISCLAIMER} “{DASH}” means not available, never zero.</span>
            <span className="num text-faint">{h.isin}</span>
          </p>
        </footer>
      </div>
    </div>
  );
}
