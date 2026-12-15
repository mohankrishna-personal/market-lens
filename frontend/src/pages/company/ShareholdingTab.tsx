import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { FinChart } from "@/components/FinChart";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { arrow, DASH, fmtCount, fmtDate, fmtDateTime, fmtNumber, fmtPct, isNum, trend } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { CompanyHeader, NamedHolder, PledgePoint, ShareholdingPayload } from "@/lib/types";
import { cn } from "@/lib/utils";
import { MarketDataCard } from "./MarketDataCard";
import { RefreshButton } from "./RefreshButton";
import { tdBase, thBase } from "./shared";

type Quarter = NonNullable<ShareholdingPayload["quarters"]>[number];
type HoldingRow = NonNullable<ShareholdingPayload["rows"]>[number];

/** The four lines of the ownership chart: fixed series colours plus a dash pattern, so a line is never told apart by colour alone. */
const LINES = [
  { key: "promoter", colour: "var(--s1)", dash: undefined },
  { key: "fii", colour: "var(--s2)", dash: "7 3" },
  { key: "dii", colour: "var(--s3)", dash: "2 3" },
  { key: "public", colour: "var(--s4)", dash: "9 3 2 3" },
] as const;

const pct2 = (v: number | null | undefined) => (isNum(v) ? fmtPct(v, 2) : DASH);

/** A change in percentage points: arrow + sign + colour, labelled "pts" so it is not read as a percentage change. */
function Pts({ v, reason, className }: { v: number | null | undefined; reason: string; className?: string }) {
  if (!isNum(v)) return <span className={cn("num dash", className)} title={reason}>{DASH}</span>;
  const r = Math.round(v * 100) / 100; // decide the direction on the rounded figure, so +0.00 never gets an arrow
  const t = trend(r);
  return (
    <span className={cn("num whitespace-nowrap", t === "up" && "text-up", t === "down" && "text-down", className)}>
      {arrow(r)}{r > 0 ? "+" : r < 0 ? "−" : ""}{fmtNumber(Math.abs(r), 2, "international")} pts
    </span>
  );
}

function LineKey({ colour, dash }: { colour: string; dash?: string }) {
  return (
    <svg width="22" height="8" viewBox="0 0 22 8" aria-hidden className="shrink-0">
      <line x1="1" y1="4" x2="21" y2="4" stroke={colour} strokeWidth="2" strokeDasharray={dash} strokeLinecap="round" />
    </svg>
  );
}

type OwnPoint = { period_end: string; label: string } & Record<string, number | string | null>;

function OwnTip({ active, payload, series }: {
  active?: boolean; payload?: { payload?: OwnPoint }[]; series: { key: string; label: string; colour: string; dash?: string }[];
}) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="mb-1 text-muted">Shareholding on {fmtDate(p.period_end)}</div>
      <div className="grid grid-cols-[auto_auto] items-center gap-x-4 gap-y-0.5">
        {series.map((s) => {
          const v = p[s.key];
          return (
            <div key={s.key} className="contents">
              <span className="inline-flex items-center gap-1.5 text-ink"><LineKey colour={s.colour} dash={s.dash} />{s.label}</span>
              <span className="num text-right font-semibold text-ink">{isNum(v) ? pct2(v) : DASH}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Promoter, foreign institutions, domestic institutions and public over time. Lines, not a stack: "public" already contains the institutions. */
function OwnershipChart({ quarters, rows }: { quarters: Quarter[]; rows: HoldingRow[] }) {
  const series = LINES.flatMap((l) => {
    const row = rows.find((r) => r.key === l.key);
    return row && row.values.some(isNum) ? [{ ...l, label: row.label, values: row.values }] : [];
  });
  if (!series.length) {
    return <div className="flex h-[120px] items-center justify-center text-[12px] text-muted">No holdings to chart.</div>;
  }
  const data: OwnPoint[] = quarters.map((q, i) => {
    const point: OwnPoint = { period_end: q.period_end, label: q.label };
    for (const s of series) point[s.key] = isNum(s.values[i]) ? s.values[i] : null;
    return point;
  });
  const labelOf = Object.fromEntries(quarters.map((q) => [q.period_end, q.label]));
  return (
    <figure className="m-0">
      <div style={{ height: 230 }} role="img" aria-label="Promoter, foreign-institution, domestic-institution and public shareholding over time. The table below has the same figures.">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="period_end" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }}
              interval="preserveStartEnd" minTickGap={8} tickFormatter={(v: string) => labelOf[v] ?? v} />
            <YAxis width={44} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} domain={[0, "auto"]}
              tickFormatter={(v: number) => `${fmtNumber(v, 0, "international")}%`} />
            <Tooltip cursor={{ stroke: "var(--border-strong)" }} content={<OwnTip series={series} />} isAnimationActive={false} />
            {series.map((s) => (
              <Line key={s.key} type="linear" dataKey={s.key} name={s.label} stroke={s.colour} strokeWidth={2} strokeDasharray={s.dash}
                dot={{ r: 3, fill: s.colour, stroke: "var(--surface)", strokeWidth: 2, strokeDasharray: "0" }} activeDot={{ r: 4.5 }} connectNulls={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <ul aria-label="Chart legend" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
        {series.map((s) => (
          <li key={s.key} className="inline-flex items-center gap-1.5"><LineKey colour={s.colour} dash={s.dash} />{s.label}</li>
        ))}
      </ul>
      <figcaption className="mt-1 text-[10.5px] text-faint">
        % of all shares at each filing date. Public is every non-promoter holder, so it includes the institutions drawn separately; the lines do not add
        up to 100. A date with no figure is left as a gap. Every number is in the table below.
      </figcaption>
    </figure>
  );
}

function HoldingTable({ quarters, rows, totalHolders, totalShares, source }: {
  quarters: Quarter[]; rows: HoldingRow[]; totalHolders: (number | null)[]; totalShares: (number | null)[]; source: string;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  // The newest quarter and the change columns are at the right-hand end: start there.
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [quarters.length]);
  const anyDetailed = quarters.some((q) => q.detailed);
  const summaryOnly = new Set(["promoter", "public"]);
  const footCell = "border-t border-line-strong";

  return (
    <>
      <div ref={scroller} className="max-h-[72vh] overflow-auto">
        <table className="w-max min-w-full border-separate border-spacing-0">
          <caption className="sr-only">Shareholding pattern by category, % of all shares, with the change from the previous quarter and from a year earlier in percentage points.</caption>
          <thead className="sticky top-0 z-20">
            <tr>
              <th scope="col" className={cn(thBase, "sticky left-0 z-30 min-w-[280px] border-r text-left")}>
                Holder category <span className="font-normal normal-case tracking-normal text-faint">· % of all shares</span>
              </th>
              {quarters.map((q) => (
                <th key={q.period_end} scope="col" className={cn(thBase, "text-right")}
                  title={`Shareholding on ${fmtDate(q.period_end)} · ${q.detailed ? "full category breakdown" : "promoter and public totals only"}`}>
                  <span className="inline-flex items-center gap-1">
                    {q.detailed ? <span aria-hidden className="inline-block size-1.5 rounded-full bg-accent" /> : null}
                    {q.label}
                    {q.detailed ? <span className="sr-only"> (full breakdown)</span> : null}
                  </span>
                </th>
              ))}
              <th scope="col" className={cn(thBase, "border-l text-right")} title="Change from the previous quarter, in percentage points of all shares">QoQ change</th>
              <th scope="col" className={cn(thBase, "text-right")} title="Change from the same quarter a year earlier, in percentage points of all shares">1Y change</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const top = row.indent === 0;
              return (
                <tr key={row.key} className="group hover:bg-surface-2">
                  <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r bg-surface text-left font-normal group-hover:bg-surface-2", top ? "text-ink" : "text-muted")}>
                    <span style={{ paddingLeft: row.indent * 16 }}>{row.label}</span>
                  </th>
                  {quarters.map((q, i) => {
                    const v = row.values[i];
                    const holders = row.holders[i];
                    const base = `${row.label} · ${fmtDate(q.period_end)}`;
                    const why = !q.detailed && !summaryOnly.has(row.key)
                      ? "only the promoter and public totals are loaded for this date (no category breakdown)"
                      : "not reported in the filing for this date";
                    return (
                      <td key={q.period_end} className={cn(tdBase, "num text-right", !top && "text-muted", !isNum(v) && "dash")}
                        title={isNum(v) ? `${base}${isNum(holders) ? ` · ${fmtNumber(holders, 0)} holders` : ""} · source: ${source}` : `${base} · ${why}`}>
                        {pct2(v)}
                      </td>
                    );
                  })}
                  <td className={cn(tdBase, "border-l text-right")}><Pts v={row.change_qoq} reason={`${row.label} · needs this category in the latest filing and in the one a quarter earlier`} /></td>
                  <td className={cn(tdBase, "text-right")}><Pts v={row.change_1y} reason={`${row.label} · needs this category in the latest filing and in the one a year earlier`} /></td>
                </tr>
              );
            })}
            {[
              { label: "Number of shareholders", values: totalHolders, text: (v: number) => fmtNumber(v, 0), full: (v: number) => `${fmtNumber(v, 0)} shareholders` },
              { label: "Total shares", values: totalShares, text: (v: number) => fmtCount(v), full: (v: number) => `${fmtNumber(v, 0)} shares` },
            ].map((foot, n) => (
              <tr key={foot.label} className="bg-surface-2">
                <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r bg-surface-2 text-left font-semibold text-ink", n === 0 && footCell)}>{foot.label}</th>
                {quarters.map((q, i) => {
                  const v = foot.values[i];
                  return (
                    <td key={q.period_end} className={cn(tdBase, "num text-right font-semibold", n === 0 && footCell, !isNum(v) && "dash")}
                      title={isNum(v) ? `${foot.full(v)} on ${fmtDate(q.period_end)}` : `${foot.label} · ${fmtDate(q.period_end)} · ${q.detailed ? "not reported in the filing for this date" : "only the promoter and public totals are loaded for this date"}`}>
                      {isNum(v) ? foot.text(v) : DASH}
                    </td>
                  );
                })}
                {["qoq", "1y"].map((k) => (
                  <td key={k} className={cn(tdBase, "num dash text-right", k === "qoq" && "border-l", n === 0 && footCell)}
                    title="The change columns are in percentage points of holding; they do not apply to a count.">{DASH}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line px-3.5 py-2 text-[11.5px] text-faint">
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="inline-block size-1.5 rounded-full bg-accent" />
          {anyDetailed
            ? "A dot marks a quarter with the full category breakdown. Quarters without a dot have only the promoter and public totals."
            : "No quarter has the full category breakdown loaded yet; only the promoter and public totals are shown."}
        </span>
        <span>Changes are in percentage points (pts) of all shares, not percent.</span>
      </div>
    </>
  );
}

function Stat({ label, value, sub, title, missing }: { label: string; value: string; sub?: ReactNode; title?: string; missing?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">{label}</div>
      <div className={cn("num text-[18px] font-semibold leading-tight text-ink", missing && "dash")} title={title}>{value}</div>
      {sub ? <div className="text-[11.5px] text-muted">{sub}</div> : null}
    </div>
  );
}

/** Promoter pledge and the depository-wide pledge figure are two different things; they get two separate boxes. */
function PledgeCard({ pledge }: { pledge: PledgePoint[] }) {
  if (!pledge.length) {
    return (
      <Card title="Promoter pledge">
        <p className="text-[12.5px] leading-relaxed text-muted">
          No pledge disclosure is loaded for this company. That is not the same as “nothing is pledged”: the figure is simply not available here yet.
        </p>
      </Card>
    );
  }
  const latest = pledge[pledge.length - 1];
  const demat = [...pledge].reverse().find((p) => isNum(p.demat_pledged_pct) || isNum(p.demat_pledged_shares));
  const noPromoter = !isNum(latest.promoter_pct) || latest.promoter_pct === 0;
  const trendValues = pledge.map((p) => p.pledged_pct_promoter);
  const showTrendChart = trendValues.filter(isNum).length >= 2 && trendValues.some((v) => isNum(v) && v !== 0);
  const newestFirst = [...pledge].reverse();
  const mixedSources = new Set(pledge.map((p) => p.source)).size > 1;
  const whyNoShare = noPromoter
    ? "No promoter holding is reported in this disclosure, so a share of promoter holding cannot be worked out"
    : "Not given in the loaded disclosure";

  return (
    <Card title="Promoter pledge" right={<span>latest: {latest.label} · {pledge.length} disclosure{pledge.length === 1 ? "" : "s"} loaded</span>} bodyClassName="p-0">
      <div className="grid gap-3 p-3.5 xl:grid-cols-2">
        <div role="group" aria-label="Promoter pledge" className="rounded-lg border border-line p-3">
          <div className="text-[12.5px] font-semibold text-ink">Promoter shares pledged or encumbered</div>
          <div className="mt-0.5 text-[11.5px] text-muted">As on {fmtDate(latest.as_of)} · source: {latest.source}</div>
          <div className="mt-2.5 grid grid-cols-3 gap-3">
            <Stat label="Of promoter holding" value={pct2(latest.pledged_pct_promoter)} missing={!isNum(latest.pledged_pct_promoter)}
              title={isNum(latest.pledged_pct_promoter) ? "Promoter shares pledged or encumbered ÷ all promoter shares" : whyNoShare}
              sub={isNum(latest.promoter_pct) ? `promoters hold ${pct2(latest.promoter_pct)} per this disclosure` : "promoter holding not given"} />
            <Stat label="Of all shares" value={pct2(latest.pledged_pct_total)} missing={!isNum(latest.pledged_pct_total)}
              title={isNum(latest.pledged_pct_total) ? "Promoter shares pledged or encumbered ÷ all shares of the company" : "Not given in the loaded disclosure"} />
            <Stat label="Shares" value={isNum(latest.pledged_shares) ? fmtCount(latest.pledged_shares) : DASH} missing={!isNum(latest.pledged_shares)}
              title={isNum(latest.pledged_shares) ? `${fmtNumber(latest.pledged_shares, 0)} promoter shares pledged or encumbered` : "Not given in the loaded disclosure"} />
          </div>
          <p className="mt-2.5 text-[11.5px] leading-relaxed text-faint">
            Shares the promoters have pledged to lenders or otherwise encumbered. A high or rising figure means a fall in the share price can force
            lenders to sell promoter shares.
          </p>
        </div>

        <div role="group" aria-label="Pledged in the depository by any holder" className="rounded-lg border border-dashed border-line-strong bg-surface-2/60 p-3">
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] font-semibold text-ink">
            Pledged in the depository by any holder <Badge tone="warn">not promoter pledge</Badge>
          </div>
          <div className="mt-0.5 text-[11.5px] text-muted">
            {demat ? `As on ${fmtDate(demat.as_of)} · source: ${demat.source}` : "Not in any loaded disclosure"}
          </div>
          <div className="mt-2.5 grid grid-cols-3 gap-3">
            <Stat label="Of all shares" value={pct2(demat?.demat_pledged_pct)} missing={!isNum(demat?.demat_pledged_pct)}
              title={isNum(demat?.demat_pledged_pct) ? "Shares marked as pledged in the depository, by any holder ÷ all shares of the company" : "Only the exchange's pledge disclosure carries this figure, and none loaded for this company has it"} />
            <Stat label="Shares" value={isNum(demat?.demat_pledged_shares) ? fmtCount(demat?.demat_pledged_shares) : DASH} missing={!isNum(demat?.demat_pledged_shares)}
              title={isNum(demat?.demat_pledged_shares) ? `${fmtNumber(demat?.demat_pledged_shares, 0)} shares marked as pledged in the depository` : "Not given in any loaded disclosure"} />
          </div>
          <p className="mt-2.5 text-[11.5px] leading-relaxed text-faint">
            Every share marked as pledged in the depository, whoever owns it: for example an ordinary investor's shares given to a broker as margin.
            It says nothing about the promoters' own shares and is not counted in the promoter pledge figures.
          </p>
        </div>
      </div>

      {showTrendChart ? (
        <div className="border-t border-line px-3.5 pb-2 pt-3">
          <FinChart kind="line" title="Promoter shares pledged or encumbered, % of promoter holding" unit="pct" labels={pledge.map((p) => p.label)} values={trendValues} height={150} />
          {mixedSources ? (
            <p className="mt-1 text-[10.5px] leading-relaxed text-faint">
              These points come from more than one kind of disclosure (see the Source column below). A step between two sources can reflect what each one
              counts as encumbered, not only a new pledge.
            </p>
          ) : null}
        </div>
      ) : null}

      <div className="max-h-[320px] overflow-auto border-t border-line">
        <table className="w-max min-w-full border-separate border-spacing-0">
          <caption className="sr-only">Pledge disclosures, newest first, with the source of each</caption>
          <thead className="sticky top-0 z-10">
            <tr>
              <th scope="col" rowSpan={2} className={cn(thBase, "text-left align-bottom")}>As on</th>
              <th scope="colgroup" colSpan={4} className={cn(thBase, "border-l text-center")}>Promoter shares pledged or encumbered</th>
              <th scope="colgroup" colSpan={2} className={cn(thBase, "border-l text-center")}>Pledged in depository, any holder</th>
              <th scope="col" rowSpan={2} className={cn(thBase, "border-l text-left align-bottom")}>Source</th>
            </tr>
            <tr>
              <th scope="col" className={cn(thBase, "border-l text-right")}>Promoter holding</th>
              <th scope="col" className={cn(thBase, "text-right")}>Shares</th>
              <th scope="col" className={cn(thBase, "text-right")}>% of promoter holding</th>
              <th scope="col" className={cn(thBase, "text-right")}>% of all shares</th>
              <th scope="col" className={cn(thBase, "border-l text-right")}>Shares</th>
              <th scope="col" className={cn(thBase, "text-right")}>% of all shares</th>
            </tr>
          </thead>
          <tbody>
            {newestFirst.map((p) => {
              const cell = (v: number | null, text: string, why: string, extra?: string) => (
                <td className={cn(tdBase, "num text-right", extra, !isNum(v) && "dash")} title={isNum(v) ? undefined : `${p.label} · ${why}`}>{isNum(v) ? text : DASH}</td>
              );
              const none = !isNum(p.promoter_pct) || p.promoter_pct === 0;
              return (
                <tr key={`${p.as_of}|${p.source}`} className="hover:bg-surface-2">
                  <th scope="row" className={cn(tdBase, "text-left font-normal")} title={`As on ${fmtDate(p.as_of)}`}>{fmtDate(p.as_of)}</th>
                  {cell(p.promoter_pct, pct2(p.promoter_pct), "promoter holding is not given in this disclosure", "border-l")}
                  {cell(p.pledged_shares, fmtCount(p.pledged_shares), "not given in this disclosure")}
                  {cell(p.pledged_pct_promoter, pct2(p.pledged_pct_promoter), none ? "no promoter holding is reported, so this share cannot be worked out" : "not given in this disclosure")}
                  {cell(p.pledged_pct_total, pct2(p.pledged_pct_total), "not given in this disclosure")}
                  {cell(p.demat_pledged_shares, fmtCount(p.demat_pledged_shares), "this source does not carry the depository figure", "border-l")}
                  {cell(p.demat_pledged_pct, pct2(p.demat_pledged_pct), "this source does not carry the depository figure")}
                  <td className={cn(tdBase, "border-l text-left text-muted")}>{p.source}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

const COLLAPSE_AFTER = 10;
const COLLAPSED_ROWS = 8;

function HolderTable({ title, what, holders, asOf, prev, collapsible }: {
  title: string; what: string; holders: NamedHolder[]; asOf: string | undefined; prev: string | null | undefined; collapsible: boolean;
}) {
  const [open, setOpen] = useState(false);
  const long = collapsible && holders.length > COLLAPSE_AFTER;
  const shown = long && !open ? holders.slice(0, COLLAPSED_ROWS) : holders;
  const nowLabel = asOf ? fmtDate(asOf) : "Latest";
  const prevLabel = prev ? fmtDate(prev) : "Previous";
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-3 px-3.5 pb-1.5 pt-3">
        <h4 className="text-[12.5px] font-semibold text-ink">{title} <span className="font-normal text-muted">· {holders.length}</span></h4>
        <span className="text-[11.5px] text-faint">{what}</span>
      </div>
      {holders.length === 0 ? (
        <p className="px-3.5 pb-3 text-[12.5px] text-muted">The latest filing lists nobody individually in this group.</p>
      ) : (
        <div className="overflow-auto">
          <table className="w-full border-separate border-spacing-0">
            <caption className="sr-only">{title}: holding on {nowLabel} compared with {prevLabel}</caption>
            <thead>
              <tr>
                <th scope="col" className={cn(thBase, "text-left")}>Holder</th>
                <th scope="col" className={cn(thBase, "text-right")}>Shares</th>
                <th scope="col" className={cn(thBase, "text-right")} title="% of all shares in the latest filing">{nowLabel}</th>
                <th scope="col" className={cn(thBase, "text-right")} title="% of all shares in the filing it is compared with">{prevLabel}</th>
                <th scope="col" className={cn(thBase, "text-right")} title="Change between the two dates, in percentage points">Change</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((h) => (
                <tr key={`${h.group}|${h.name}`} className="hover:bg-surface-2">
                  <th scope="row" className={cn(tdBase, "max-w-[360px] whitespace-normal text-left font-normal text-ink")}>
                    <span className="inline-flex flex-wrap items-center gap-1.5">
                      {h.name}
                      {h.new ? <Badge tone="accent" title={`Not listed individually on ${prevLabel}`}>new</Badge> : null}
                    </span>
                  </th>
                  <td className={cn(tdBase, "num text-right text-muted", !isNum(h.shares) && "dash")}
                    title={isNum(h.shares) ? `${fmtNumber(h.shares, 0)} shares` : `${h.name} · the number of shares is not given`}>
                    {isNum(h.shares) ? fmtCount(h.shares) : DASH}
                  </td>
                  <td className={cn(tdBase, "num text-right font-semibold", !isNum(h.pct) && "dash")} title={isNum(h.pct) ? `${h.name} · ${nowLabel}` : `${h.name} · the holding is not given in the latest filing`}>{pct2(h.pct)}</td>
                  <td className={cn(tdBase, "num text-right text-muted", !isNum(h.prev_pct) && "dash")}
                    title={isNum(h.prev_pct) ? `${h.name} · ${prevLabel}` : prev ? `${h.name} · not listed individually on ${prevLabel}` : `${h.name} · no earlier filing with named holders is loaded`}>
                    {pct2(h.prev_pct)}
                  </td>
                  <td className={cn(tdBase, "text-right")}>
                    <Pts v={h.change} reason={prev ? `${h.name} · needs a figure on both ${nowLabel} and ${prevLabel}` : `${h.name} · no earlier filing with named holders is loaded`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {long ? (
        <div className="px-3.5 py-2">
          <Button variant="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? <ChevronDown /> : <ChevronRight />}
            {open ? `Show only the ${COLLAPSED_ROWS} largest` : `Show all ${holders.length} (${holders.length - COLLAPSED_ROWS} more)`}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export function ShareholdingTab({ head }: { head: CompanyHeader }) {
  useSettings();
  const q = useQuery({
    queryKey: ["shareholding", head.isin],
    queryFn: () => api<ShareholdingPayload>(`/api/company/${head.isin}/shareholding`),
  });
  const data = q.data;

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!data) return null;
  if (!data.available) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="No shareholding pattern to show" action={<RefreshButton head={head} variant="primary" label="Refresh this company" />}>
          {data.reason ?? "No shareholding pattern is available for this company."}
        </EmptyState>
        <div className="p-3"><MarketDataCard isin={head.isin} /></div>
      </div>
    );
  }

  const quarters = data.quarters ?? [];
  const rows = data.rows ?? [];
  const named = data.named ?? [];
  const exited = data.named_exited ?? [];
  const source = data.source ?? "not recorded";
  const promoters = named.filter((h) => h.group === "promoter");
  const publicHolders = named.filter((h) => h.group === "public");
  const filed = data.latest_filed_at ? fmtDateTime(data.latest_filed_at) : null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted">
        <span>{quarters.length} filing date{quarters.length === 1 ? "" : "s"} loaded</span>
        <span>· Source: {source}</span>
        <span>· Status: {data.status ?? "not recorded"}</span>
        <span>· Latest pattern filed {filed ?? <span className="dash" title="The filing time of the latest pattern is not loaded">{DASH}</span>}</span>
        {q.isFetching ? <span>· updating…</span> : null}
      </div>

      {quarters.length === 0 || rows.length === 0 ? (
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState title="No shareholding figures loaded">The pattern for this company has no category figures yet.</EmptyState>
        </div>
      ) : (
        <>
          <Card title="Who owns the company, over time" right={<span>% of all shares</span>}>
            <OwnershipChart quarters={quarters} rows={rows} />
          </Card>
          <Card title="Shareholding pattern" right={<span>% of all shares · changes in percentage points</span>} bodyClassName="p-0">
            <HoldingTable quarters={quarters} rows={rows} totalHolders={data.total_holders ?? []} totalShares={data.total_shares ?? []} source={source} />
          </Card>
        </>
      )}

      <PledgeCard pledge={data.pledge ?? []} />

      <Card
        title="Named holders"
        right={
          <span>
            {data.named_as_of ? `${fmtDate(data.named_as_of)} compared with ` : ""}
            {data.named_prev ? fmtDate(data.named_prev) : "no earlier filing (changes cannot be shown)"}
          </span>
        }
        bodyClassName="p-0"
      >
        <div className="grid divide-y divide-line xl:grid-cols-2 xl:divide-x xl:divide-y-0">
          <HolderTable title="Promoters and promoter group" what="each entity the filing names" holders={promoters} asOf={data.named_as_of} prev={data.named_prev} collapsible />
          <HolderTable title="Public holders listed individually" what="named in the filing" holders={publicHolders} asOf={data.named_as_of} prev={data.named_prev} collapsible={false} />
        </div>
        <div className="border-t border-line px-3.5 py-2.5 text-[12px]">
          <div className="font-semibold text-ink">No longer listed individually</div>
          {exited.length ? (
            <>
              <ul className="mt-1 space-y-0.5 text-muted">
                {exited.map((e) => (
                  <li key={`${e.group}|${e.name}`}>
                    {e.name} <span className="text-faint">· {e.group === "promoter" ? "promoter group" : e.group}</span> · was{" "}
                    <span className={cn("num", !isNum(e.prev_pct) && "dash")} title={isNum(e.prev_pct) ? undefined : "The earlier holding is not given"}>{pct2(e.prev_pct)}</span>
                    {data.named_prev ? ` on ${fmtDate(data.named_prev)}` : ""}
                  </li>
                ))}
              </ul>
              <p className="mt-1 text-[11.5px] text-faint">
                Named in the earlier filing but not in the latest one. A holder leaves this list when the filing stops naming it; it has not necessarily sold all its shares.
              </p>
            </>
          ) : (
            <p className="mt-0.5 text-muted">
              {data.named_prev ? `Nobody: everyone named on ${fmtDate(data.named_prev)} is still named${data.named_as_of ? ` on ${fmtDate(data.named_as_of)}` : ""}.` : "Cannot be told without an earlier filing to compare with."}
            </p>
          )}
        </div>
      </Card>

      <MarketDataCard isin={head.isin} />

      <div className="space-y-1 text-[11.5px] leading-relaxed text-faint">
        <ul className="list-disc space-y-0.5 pl-5">
          {(data.notes ?? []).map((n) => <li key={n}>{n}</li>)}
          <li>“—” means the figure is not in the loaded filing for that date. It is never treated as zero.</li>
        </ul>
        <div>Source: {source} · Status: {data.status ?? "not recorded"}{filed ? ` · Latest pattern filed ${filed}` : ""}</div>
      </div>
    </div>
  );
}
