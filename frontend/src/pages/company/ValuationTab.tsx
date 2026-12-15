import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { FlaskConical } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BasisBadge, Num } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import type { Basis, CompanyHeader, Metric, ValuationBand, ValuationSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { RefreshButton } from "./RefreshButton";
import { BASIS_NAME, tdBase, thBase } from "./shared";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MULTIPLE_FORMULA: Record<string, string> = { "P/E": "pe", "P/B": "pb", "EV/EBITDA": "ev_ebitda" };
const IMPLIED_FORMULA: Record<string, string> = {
  "P/E": "Peer median P/E × this company's earnings per share (TTM)",
  "P/B": "Peer median P/B × this company's book value per share",
  "EV/EBITDA": "(Peer median EV/EBITDA × this company's EBITDA − net debt − minority interest) / shares",
};

/** "2022-10-31" -> "Oct 22" for the month axis. */
function monthTick(iso: string): string {
  const m = /^(\d{4})-(\d{2})/.exec(iso);
  return m ? `${MONTHS[Number(m[2]) - 1]} ${m[1].slice(2)}` : iso;
}

function withStop(text: string): string {
  return /[.!?]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`;
}

function BandTip({ active, payload, title }: { active?: boolean; payload?: { payload?: { d: string; v: number } }[]; title: string }) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="text-muted">{title} · month ending {fmtDate(p.d)}</div>
      <div className="num font-semibold text-ink">{fmtNumber(p.v, 2)}</div>
    </div>
  );
}

/** The month-end multiple against its own average and standard-deviation bands. */
function BandChart({ band }: { band: ValuationBand }) {
  const ys = [...band.points.map((p) => p.v), band.current, band.low2, band.high2].filter(isNum);
  const min = Math.min(...ys);
  const max = Math.max(...ys);
  const pad = (max - min) * 0.06 || 1;
  const seen = [...band.points.map((p) => p.v), band.current].filter(isNum);
  const lo = seen.every((v) => v >= 0) ? Math.max(0, min - pad) : min - pad;      // a band below zero means nothing for a positive multiple
  const hi = max + pad;
  const last = band.points[band.points.length - 1];
  const decimals = hi - lo < 6 ? 2 : 1;
  const lineLabel = (value: string) => ({ value, position: "right" as const, fontSize: 10, fill: "var(--text-muted)" });
  const zoneLabel = (value: string, position: "insideTopLeft" | "insideBottomLeft") => ({ value, position, fontSize: 10.5, fill: "var(--text-muted)" });
  return (
    <figure className="m-0">
      <div style={{ height: 230 }} role="img"
        aria-label={`${band.title} at each month end, with its average, the bands one and two standard deviations either side, and today's value`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={band.points} margin={{ top: 8, right: 46, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="d" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }}
              tickFormatter={monthTick} interval="preserveStartEnd" minTickGap={36} />
            <YAxis width={44} type="number" domain={[lo, hi]} allowDataOverflow tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false}
              axisLine={false} tickFormatter={(v: number) => fmtNumber(v, decimals)} />
            {isNum(band.low1) && band.low1 > lo ? (
              <ReferenceArea y1={lo} y2={band.low1} fill="var(--up)" fillOpacity={0.08} stroke="none" label={zoneLabel("Historically cheap zone", "insideBottomLeft")} />
            ) : null}
            {isNum(band.high1) && band.high1 < hi ? (
              <ReferenceArea y1={band.high1} y2={hi} fill="var(--down)" fillOpacity={0.08} stroke="none" label={zoneLabel("Historically expensive zone", "insideTopLeft")} />
            ) : null}
            {isNum(band.low2) ? <ReferenceLine y={band.low2} stroke="var(--border-strong)" strokeDasharray="2 4" label={lineLabel("−2 SD")} /> : null}
            {isNum(band.low1) ? <ReferenceLine y={band.low1} stroke="var(--text-faint)" strokeDasharray="5 4" label={lineLabel("−1 SD")} /> : null}
            {isNum(band.mean) ? <ReferenceLine y={band.mean} stroke="var(--text-muted)" label={lineLabel("Mean")} /> : null}
            {isNum(band.high1) ? <ReferenceLine y={band.high1} stroke="var(--text-faint)" strokeDasharray="5 4" label={lineLabel("+1 SD")} /> : null}
            {isNum(band.high2) ? <ReferenceLine y={band.high2} stroke="var(--border-strong)" strokeDasharray="2 4" label={lineLabel("+2 SD")} /> : null}
            <Tooltip cursor={{ stroke: "var(--border-strong)" }} content={<BandTip title={band.title} />} isAnimationActive={false} />
            <Line type="linear" dataKey="v" stroke="var(--s1)" strokeWidth={1.8} dot={false} activeDot={{ r: 4 }} isAnimationActive={false} />
            {isNum(band.current) && last ? (
              <ReferenceDot x={last.d} y={band.current} r={5} fill="var(--accent)" stroke="var(--surface)" strokeWidth={2}
                label={{ value: "Today", position: "left", offset: 8, fontSize: 10.5, fontWeight: 600, fill: "var(--text)", stroke: "var(--surface)", strokeWidth: 3, paintOrder: "stroke" }} />
            ) : null}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-1 text-[10.5px] leading-relaxed text-faint">
        Line: {band.title} at each month end. Solid grey line: the mean. Dashed lines: 1 and 2 standard deviations (SD) either side.
        Shaded: below −1 SD (historically cheap) and above +1 SD (historically expensive). Dot: today.
      </figcaption>
    </figure>
  );
}

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-[10.5px] font-medium uppercase tracking-wide text-faint">{label}</dt>
      <dd className="mt-0.5 text-[13px] font-semibold text-ink">{children}</dd>
    </div>
  );
}

function BandCard({ band, v }: { band: ValuationBand; v: ValuationSummary }) {
  const ctx = { basis: v.basis, source: v.source };
  const months = `${fmtNumber(band.count, 0)} month${band.count === 1 ? "" : "s"}`;
  const missing = band.reason ?? "not enough history";
  const current: Metric = {
    ...ctx, v: band.current, unit: "x", id: band.formula_id, name: `${band.title} today`,
    period: v.data_as_of ? `as of ${fmtDate(v.data_as_of)}` : null,
    reason: band.current === null ? "it cannot be worked out at today's price and latest results (for example with a loss)" : null,
  };
  const mean: Metric = {
    ...ctx, v: band.mean, unit: "x", id: "valuation_band", name: `${band.title}: average`,
    meaning: `Average of the month-end ${band.title} over the ${months} shown.`, reason: band.mean === null ? missing : null,
  };
  const median: Metric = {
    ...ctx, v: band.median, unit: "x", id: "valuation_band", name: `${band.title}: median`,
    meaning: `The middle month-end ${band.title} of the ${months} shown: half were higher, half lower.`,
    formula: "Middle value of the month-end multiples", reason: band.median === null ? missing : null,
  };
  const percentile: Metric = {
    ...ctx, v: band.percentile, unit: "score", name: `${band.title}: percentile in its own history`,
    meaning: "The share of the months shown in which the multiple was at or below today's level.",
    formula: "Months at or below today's multiple / months shown × 100", reason: band.percentile === null ? missing : null,
  };
  const edge = (value: number | null, sign: string): Metric => ({
    ...ctx, v: value, unit: "x", id: "valuation_band", name: `${band.title}: mean ${sign} 1 SD`,
    meaning: `One standard deviation ${sign === "−" ? "below" : "above"} the average month-end ${band.title}.`, reason: value === null ? missing : null,
  });
  return (
    <div role="group" aria-label={`${band.title} band`}>
    <Card title={<><span>{band.title}</span><span className="font-normal text-muted"> · valuation band</span></>} right={<span>{months} of history</span>}>
      {band.reason ? (
        <p className="rounded-md bg-surface-2 px-3 py-6 text-center text-[12.5px] text-muted">Band not shown: {withStop(band.reason)}</p>
      ) : band.points.length ? <BandChart band={band} /> : (
        <p className="rounded-md bg-surface-2 px-3 py-6 text-center text-[12.5px] text-muted">No monthly history to chart.</p>
      )}
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2.5 sm:grid-cols-5">
        <Stat label="Today"><Num m={current} /></Stat>
        <Stat label="Mean"><Num m={mean} /></Stat>
        <Stat label="Median"><Num m={median} /></Stat>
        <Stat label="−1 SD to +1 SD"><Num m={edge(band.low1, "−")} /><span className="font-normal text-faint"> to </span><Num m={edge(band.high1, "+")} /></Stat>
        <Stat label="Percentile"><Num m={percentile} format={(p) => fmtNumber(p, 0)} /></Stat>
      </dl>
      <p className="mt-2.5 text-[12px] leading-relaxed text-muted">
        {band.zone ? `Today's ${band.title} is ${withStop(band.zone)} ` : ""}
        {isNum(band.percentile) ? `It is lower than ${fmtNumber(100 - band.percentile, 0)}% of the ${months} shown.` : ""}
      </p>
    </Card>
    </div>
  );
}

/** Margin of safety: arrow, sign and colour, with the two inputs in the tooltip. */
function Margin({ mos, value, price, reason, v }: { mos: number | null | undefined; value: number | null; price: number | null; reason: string | null; v: ValuationSummary }) {
  const m: Metric = {
    v: mos ?? null, unit: "pct", id: "margin_of_safety", name: "Margin of safety vs today's price",
    meaning: "How far today's price sits below (+) or above (−) the estimated value.",
    inputs: { estimated_value: value, price },
    reason: isNum(mos) ? null : value === null ? (reason ?? "there is no estimate to compare with") : price === null ? "today's price is not loaded" : (reason ?? "not meaningful for this estimate"),
    period: v.data_as_of ? `price as of ${fmtDate(v.data_as_of)}` : null, basis: v.basis, source: v.source,
  };
  return <Num m={m} signed colored />;
}

export function ValuationTab({ head }: { head: CompanyHeader }) {
  useSettings();
  const navigate = useNavigate();
  const [basis, setBasis] = useState<Basis | undefined>(undefined);
  const q = useQuery({
    queryKey: ["valuation", head.isin, basis ?? "auto"],
    queryFn: () => api<ValuationSummary>(`/api/company/${head.isin}/valuation${qs({ basis })}`),
    placeholderData: keepPreviousData,
  });
  useEffect(() => setBasis(undefined), [head.isin]);
  const v = q.data;
  const openLab = () => navigate({ to: "/valuation", search: { id: head.isin } });
  const labButton = <Button variant="primary" size="md" onClick={openLab}><FlaskConical /> Open in Valuation Lab</Button>;

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={14} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!v) return null;
  if (!v.available) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="Nothing to value yet" action={<RefreshButton head={head} variant="primary" label="Fetch statements now" />}>
          {v.reason ?? "Valuation needs this company's statements and price history."}
        </EmptyState>
      </div>
    );
  }

  const ctx = { basis: v.basis, source: v.source };
  const asOf = v.data_as_of ? `as of ${fmtDate(v.data_as_of)}` : null;
  const bases = v.bases_available ?? [];
  const price: Metric = {
    v: v.price, unit: "INR", name: "Price used", period: asOf, source: head.price.source,
    meaning: "The latest end-of-day close. Every margin of safety on this tab is measured against it.",
    reason: v.price === null ? "no price is loaded for this company" : null,
  };
  const peg: Metric = {
    ...ctx, v: v.peg.v, unit: "x", id: "peg", name: "PEG", inputs: { eps_growth_3y_pct: v.peg.growth_pct },
    reason: v.peg.v === null ? (v.peg.reason ?? "needs a P/E and positive profit growth") : null,
  };
  const perShare: [string, Metric][] = [
    ["EPS", { ...v.per_share.eps, name: "Earnings per share" }],
    ["Book value per share", { ...v.per_share.bvps, name: "Book value per share" }],
    ["Dividend per share", { ...v.per_share.dps, name: "Dividend per share" }],
    ["ROE", v.per_share.roe],
  ];
  const dcf = v.dcf_base;
  const dcfUsable = dcf !== null && isNum(dcf.value_per_share) && !dcf.reason;
  const dcfValue: Metric = {
    ...ctx, v: dcfUsable ? (dcf?.value_per_share ?? null) : null, unit: "INR", id: "dcf_fcff", name: "DCF base case, value per share",
    notes: isNum(dcf?.terminal_share) ? `The terminal value is ${fmtNumber((dcf?.terminal_share ?? 0) * 100, 0)}% of the total.` : undefined,
    reason: dcfUsable ? null : (dcf?.reason ?? "no base case could be built from the statements loaded"),
  };

  return (
    <div className="space-y-3">
      <div className="rounded-xl border border-line bg-surface p-3.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12px] text-muted">
          <span>Price <Num m={price} className="ml-1 text-[14px] font-semibold text-ink" /></span>
          <span>Data as of <span className="text-ink">{fmtDate(v.data_as_of)}</span></span>
          {bases.length > 1 ? (
            <Segmented label="Basis" value={v.basis} onChange={(b) => setBasis(b)}
              options={(["C", "S"] as Basis[]).map((b) => ({ value: b, label: BASIS_NAME[b], disabled: !bases.includes(b) }))} />
          ) : null}
          <span className="inline-flex items-center gap-1.5"><BasisBadge basis={v.basis} /> {BASIS_NAME[v.basis] ?? ""} statements</span>
          <span>Source: {v.source ?? "not recorded"}</span>
          {v.status !== "reported" ? <Badge tone={v.status === "demo" ? "down" : "neutral"}>{v.status}</Badge> : null}
          {v.is_lender ? <span>bank / NBFC methods apply</span> : null}
          <RefreshButton head={head} label="Refresh" className="ml-auto" />
        </div>
        <p role="note" className="mt-2.5 rounded-md bg-warn-soft px-2.5 py-1.5 text-[12px] font-medium leading-snug text-warn">{v.disclaimer}</p>
      </div>

      <div>
        <h2 className="text-[12.5px] font-semibold text-ink">Valuation bands <span className="font-normal text-muted">· today's multiple against its own history</span></h2>
        <p className="mt-0.5 max-w-[900px] text-[12px] leading-relaxed text-muted">{v.band_note}</p>
      </div>
      {v.bands.length ? (
        <div className="grid items-start gap-3 xl:grid-cols-2">
          {v.bands.map((b) => <BandCard key={b.key} band={b} v={v} />)}
        </div>
      ) : (
        <div className="rounded-xl border border-line bg-surface"><EmptyState className="py-8" title="No valuation bands to show">No multiple has enough monthly history yet.</EmptyState></div>
      )}

      <Card title="Quick models" right={<span>each is an estimate from the assumptions in its row</span>} bodyClassName="p-0">
        {v.quick.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[720px] border-separate border-spacing-0">
              <thead>
                <tr>
                  <th scope="col" className={cn(thBase, "text-left")}>Model</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Estimated value per share</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Margin of safety vs today's price</th>
                  <th scope="col" className={cn(thBase, "text-left")}>Assumptions</th>
                </tr>
              </thead>
              <tbody>
                {v.quick.map((m) => (
                  <tr key={m.id} className="hover:bg-surface-2">
                    <th scope="row" className={cn(tdBase, "text-left font-medium text-ink")}>{m.title}</th>
                    <td className={cn(tdBase, "text-right font-semibold")}>
                      <Num m={{ ...ctx, v: m.value, unit: "INR", id: m.formula_id, name: `${m.title}: estimated value per share`, notes: `Assumptions: ${m.assumptions}`,
                        reason: m.value === null ? (m.reason ?? "an input is missing") : null, period: asOf }} />
                    </td>
                    <td className={cn(tdBase, "text-right")}><Margin mos={m.margin_of_safety} value={m.value} price={v.price} reason={m.reason} v={v} /></td>
                    <td className={cn(tdBase, "whitespace-normal text-muted")}>{m.assumptions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <EmptyState className="py-8" title="No quick model applies">None of the quick models can be run on the figures loaded.</EmptyState>}
        <div className="flex flex-wrap items-baseline gap-x-5 gap-y-1.5 border-t border-line px-3.5 py-2 text-[12px] text-muted">
          <span>PEG <Num m={peg} className="ml-1 font-semibold text-ink" />
            {isNum(v.peg.growth_pct) ? <span className="text-faint"> · P/E ÷ 3-year EPS growth of {fmtNumber(v.peg.growth_pct, 1)}% a year</span> : null}
            {v.peg.v === null && v.peg.reason ? <span className="text-faint"> · {v.peg.reason}</span> : null}
          </span>
          {perShare.map(([label, m]) => <span key={label}>{label} <Num m={m} className="ml-1 font-semibold text-ink" /></span>)}
        </div>
        <div className="border-t border-line px-3.5 py-2 text-[11.5px] leading-relaxed text-faint">
          A positive margin of safety (▲ +) means today's price is below the estimate; a negative one (▼ −) means it is above.
        </div>
      </Card>

      <Card title="Comparable companies" right={v.comparables.industry ? <span>peers: {v.comparables.industry}</span> : undefined} bodyClassName="p-0">
        {v.comparables.available && v.comparables.rows?.length ? (
          <div className="overflow-auto">
            <table className="w-full min-w-[720px] border-separate border-spacing-0">
              <thead>
                <tr>
                  <th scope="col" className={cn(thBase, "text-left")}>Multiple</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Peer median</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Peers</th>
                  <th scope="col" className={cn(thBase, "text-right")}>This company</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Implied value per share</th>
                  <th scope="col" className={cn(thBase, "text-right")}>Margin of safety</th>
                </tr>
              </thead>
              <tbody>
                {v.comparables.rows.map((r) => (
                  <tr key={r.multiple} className="hover:bg-surface-2">
                    <th scope="row" className={cn(tdBase, "text-left font-medium text-ink")}>{r.multiple}</th>
                    <td className={cn(tdBase, "text-right")}>
                      <Num m={{ v: r.peer_median, unit: "x", name: `Peer median ${r.multiple}`, formula: `Median ${r.multiple} of the peers`, period: asOf,
                        meaning: `The middle ${r.multiple} among the ${r.peers} peers${v.comparables.industry ? ` in ${v.comparables.industry}` : ""}, leaving this company out.` }} />
                    </td>
                    <td className={cn(tdBase, "num text-right text-muted")} title={`Peers with a ${r.multiple} available, leaving this company out`}>{fmtNumber(r.peers, 0)}</td>
                    <td className={cn(tdBase, "text-right")}>
                      <Num m={{ ...ctx, v: r.own, unit: "x", id: MULTIPLE_FORMULA[r.multiple], name: `${r.multiple} of this company`, period: asOf,
                        reason: r.own === null ? "not meaningful at today's figures" : null }} />
                    </td>
                    <td className={cn(tdBase, "text-right font-semibold")}>
                      <Num m={{ ...ctx, v: r.implied_value, unit: "INR", name: `Value per share implied by the peer median ${r.multiple}`, period: asOf,
                        meaning: `What one share would be worth if the company traded on its peers' median ${r.multiple}.`,
                        formula: IMPLIED_FORMULA[r.multiple], reason: r.implied_value === null ? (r.reason ?? "an input is missing") : null }} />
                    </td>
                    <td className={cn(tdBase, "text-right")}><Margin mos={r.margin_of_safety} value={r.implied_value} price={v.price} reason={r.reason} v={v} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState className="py-8" title="No comparable companies to show">
            {v.comparables.reason ?? "Too few peers have the multiples needed."}
          </EmptyState>
        )}
        {v.comparables.note ? <div className="border-t border-line px-3.5 py-2 text-[11.5px] leading-relaxed text-faint">{v.comparables.note}</div> : null}
      </Card>

      <Card title="Discounted cash flow (DCF)" right={v.is_lender ? <span>not offered for lenders and insurers</span> : <span>base case from the company's own history</span>}>
        {v.dcf_note ? <p className="max-w-[900px] text-[12.5px] leading-relaxed text-ink">{v.dcf_note}</p> : null}
        {dcf ? (
          <div className={cn("text-[12.5px] leading-relaxed text-ink", v.dcf_note && "mt-2")}>
            <span className="text-muted">Base case: </span>
            <Num m={dcfValue} className="font-semibold" />
            {dcfUsable ? (
              <>
                <span className="text-muted"> per share · margin of safety </span>
                <Margin mos={dcf.margin_of_safety} value={dcf.value_per_share} price={v.price} reason={dcf.reason ?? null} v={v} />
              </>
            ) : <span className="text-warn"> No usable base case: {withStop(dcf.reason ?? "it could not be built from the statements loaded")}</span>}
            {v.prefill?.from.sales ? <div className="mt-1 text-[11.5px] text-faint">Starting assumptions: sales {String(v.prefill.from.sales)}; {String(v.prefill.from.history ?? "history-based margins")}. Edit every one of them in the Lab.</div> : null}
          </div>
        ) : null}
        {!v.dcf_note && !dcf ? <p className="text-[12.5px] text-muted">No base case is available for this company.</p> : null}
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {labButton}
          <span className="text-[12px] text-muted">
            {v.is_lender ? "The Lab offers the book-value and return models that suit lenders, with your own assumptions."
              : "Set your own growth, margins and discount rate, and see bear, base and bull cases."}
          </span>
        </div>
      </Card>

      <div className="text-[11.5px] leading-relaxed text-faint">
        <p className="font-medium text-muted">{v.disclaimer}</p>
        <p className="mt-0.5">
          Price {fmtPrice(v.price)}{asOf ? ` ${asOf}` : ""} · {BASIS_NAME[v.basis] ?? ""} statements · Source: {v.source ?? "not recorded"}.
          Hover or focus any figure for its formula and inputs. “{DASH}” means it could not be worked out; the tooltip says why.
        </p>
      </div>
    </div>
  );
}
