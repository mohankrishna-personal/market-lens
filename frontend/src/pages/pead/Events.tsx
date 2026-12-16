import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ExternalLink, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { type Column, DataTable } from "@/components/DataTable";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { fmtCrore, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import { native } from "@/lib/native";
import type { PeadEvent, PeadEventDetail } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ArNum, Dash, day, PCT_TICK, SERIES, SignedNum, SueCell, TIMING, TimingBadge, when } from "./shared";

const STATUS: Record<string, string> = {
  ok: "Complete", no_figures: "No figures", awaiting_day0: "Awaiting Day 0", no_prices: "No prices",
  before_price_history: "Before price history",
};
const ITEM: Record<string, string> = {
  revenue: "Sales", ebitda: "EBITDA", ppop: "Pre-provision profit", pat: "Net profit", eps_basic: "EPS (basic, as reported)",
  pat_ex_exceptional: "Net profit excl. exceptionals",
};

function Row({ k, children }: { k: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[170px_1fr] gap-2 border-b border-line/60 py-1 text-[12.5px]">
      <span className="text-muted">{k}</span>
      <span className="text-ink">{children}</span>
    </div>
  );
}

function Detail({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useQuery({ queryKey: ["pead", "event", id], queryFn: () => api<PeadEventDetail>(`/api/pead/events/${encodeURIComponent(id)}`) });
  const navigate = useNavigate();
  if (q.isLoading) return <SkeletonRows rows={10} />;
  if (q.isError || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const { event: e, figures, returns, history, sue_flags_text, concall_tone: tone, concall_tone_note: toneNote } = q.data;
  const chart = returns.map((r) => ({ day: r.rel_day, mkt: isNum(r.car_mkt) ? r.car_mkt * 100 : null, sector: isNum(r.car_sector) ? r.car_sector * 100 : null, mm: isNum(r.car_mm) ? r.car_mm * 100 : null }));
  const lines = [{ key: "mkt", label: "vs Nifty 500" }, { key: "sector", label: `vs ${e.sector_index ?? "sector index"}` }, { key: "mm", label: "vs market model" }]
    .filter((l) => chart.some((c) => isNum(c[l.key as "mkt"])));
  return (
    <div className="space-y-3">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="text-[15px] font-semibold text-ink">
            <Link to="/company/$id" params={{ id: e.symbol ?? e.isin }} className="hover:text-accent">{e.symbol}</Link> · {e.fiscal_label}
            <span className="ml-2 align-middle"><BasisBadge basis={e.basis} /></span>
            {e.security_status === "inactive" ? <Badge tone="warn" className="ml-2">No longer traded</Badge> : null}
          </div>
          <div className="text-[12px] text-muted">{e.name} · quarter ended {day(e.period_end)}</div>
        </div>
        <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close event"><X /></Button>
      </div>
      <div className="grid gap-3 xl:grid-cols-2">
        <Card title="When it became public">
          <Row k="Event time">{when(e.event_time)} <span className="text-muted">({e.time_source === "announcement" ? "results announcement" : "results-filing listing"})</span></Row>
          <Row k="Results announcement">{e.announcement_time ? when(e.announcement_time) : <span className="text-muted">none matched</span>}</Row>
          <Row k="Filing listing (XBRL)">{when(e.listing_time)}</Row>
          <Row k="Timing">{e.timing_class ? <span className="flex items-center gap-1.5"><TimingBadge timing={e.timing_class} />{TIMING[e.timing_class].label}</span> : <Dash why="Outside the calendar" />}</Row>
          <Row k="Day 0">{e.day0 ? day(e.day0) : <span className="text-muted">{e.day0_reason ?? "unknown"}</span>}{e.day0 && e.day0_reason ? <span className="ml-1 text-warn">({e.day0_reason})</span> : null}</Row>
          <Row k="Figures dated up to">{when(e.knowledge_cutoff)} <span className="text-muted">(later figures are not used)</span></Row>
          <Row k="Source">{e.source_url ? (
            <button type="button" className="inline-flex items-center gap-1 text-accent hover:underline" onClick={() => void native.openExternal(e.source_url as string)}>
              Open the exchange document <ExternalLink className="size-3" /></button>) : <span className="text-muted">no link stored</span>}</Row>
        </Card>
        <Card title="Surprise">
          <Row k="SUE"><SueCell v={e.sue} flags={e.sue_flags} reason={e.sue_reason} n={e.sue_n} />
            {isNum(e.sue) ? <span className="ml-2 text-muted">EPS {fmtNumber(e.eps as number, 2)} vs {fmtNumber(e.eps_year_ago as number, 2)} a year ago (split/bonus adjusted), sd {fmtNumber(e.sue_sigma as number, 3)} over {e.sue_n} quarters</span> : <span className="ml-2 text-muted">{e.sue_reason}</span>}</Row>
          {sue_flags_text.length ? <Row k="Flags"><span className="text-warn">{sue_flags_text.join("; ")}</span></Row> : null}
          <Row k="SUE (C / S)"><span className="num">{isNum(e.sue_c) ? fmtNumber(e.sue_c, 2) : "—"} / {isNum(e.sue_s) ? fmtNumber(e.sue_s, 2) : "—"}</span></Row>
          <Row k="Sales YoY / vs season"><SignedNum v={e.rev_yoy} why="Missing or non-positive base" /> <span className="text-faint">·</span> <SignedNum v={e.rev_qoq_vs_season} suffix=" pt" why="Not enough seasonal history" /></Row>
          <Row k="Sales acceleration"><SignedNum v={e.rev_yoy_accel} suffix=" pt" why="Needs last quarter's YoY growth too" /></Row>
          <Row k="PAT YoY / excl. exceptionals"><SignedNum v={e.pat_yoy} why="Missing or non-positive base" /> <span className="text-faint">·</span> <SignedNum v={e.pat_ex_yoy} why="Missing or non-positive base" /></Row>
          <Row k="Exceptional items">{isNum(e.exceptional_share_pct) ? `${fmtNumber(e.exceptional_share_pct, 1)}% of PBT` : <Dash why="PBT missing or not positive" />}</Row>
          <Row k="EBITDA margin change"><SignedNum v={e.margin_yoy_bps} decimals={0} suffix=" bps" why={e.is_lender ? "Not used for lenders" : "Missing figures"} /></Row>
          <Row k="Concall tone">{tone ? (
            <span title={toneNote}>
              <button type="button" className="num text-accent hover:underline" onClick={() => navigate({ to: "/documents", search: { doc: tone.doc_id } })}>
                {isNum(tone.score) ? `${tone.score > 0 ? "+" : tone.score < 0 ? "−" : ""}${fmtNumber(Math.abs(tone.score), 2)}` : "—"}
              </button>
              <span className="ml-1.5 text-muted">{isNum(tone.score) ? tone.label : tone.reason}</span>
            </span>
          ) : <span className="text-muted" title={toneNote}>no transcript in your library</span>}</Row>
          <Row k="CFO / PAT, ROCE (last year)"><span className="num">{isNum(e.cfo_to_pat) ? `${fmtNumber(e.cfo_to_pat, 2)}×` : "—"} · {isNum(e.roce) ? `${fmtNumber(e.roce, 1)}%` : "—"}</span></Row>
        </Card>
      </div>
      <Card title="Reported figures (S and C kept apart)" bodyClassName="p-0">
        {figures.length ? (
          <table className="w-full border-separate border-spacing-0 text-[12.5px]">
            <thead><tr className="text-[10.5px] uppercase tracking-wide text-muted">
              {["Basis", "Line", "This quarter", "Year ago", "Previous quarter"].map((h, i) => <th key={h} className={cn("border-b border-line bg-surface-2 px-2.5 py-1.5 font-semibold", i > 1 ? "text-right" : "text-left")}>{h}</th>)}
            </tr></thead>
            <tbody>
              {figures.map((f) => (
                <tr key={`${f.basis}${f.line_item}`}>
                  <td className="border-b border-line/60 px-2.5 py-1"><BasisBadge basis={f.basis} /></td>
                  <td className="border-b border-line/60 px-2.5 py-1">{ITEM[f.line_item] ?? f.line_item}</td>
                  {[f.current, f.year_ago, f.prev_quarter].map((v, i) => (
                    <td key={i} className="num border-b border-line/60 px-2.5 py-1 text-right">
                      {isNum(v) ? (f.unit === "INR" ? fmtPrice(v) : fmtCrore(v)) : <Dash why="Not filed by the event, or not reported" />}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : <EmptyState title="No figures">{e.sue_reason}</EmptyState>}
      </Card>
      <div className="grid gap-3 xl:grid-cols-[1fr_1fr]">
        <Card title="Price reaction">
          <Row k="Last close before (Day −1)">{isNum(e.prev_close_raw) ? fmtPrice(e.prev_close_raw) : "—"} <span className="text-faint">as traded</span></Row>
          <Row k="Gap at Day 0 open">{e.gap_meaningful === false ? <span className="text-muted">not meaningful: the open came before the news</span> : <SignedNum v={e.gap_pct} decimals={2} why="No Day 0 bar" />}</Row>
          <Row k="Day 0 return / abnormal"><SignedNum v={e.day0_ret} decimals={2} why="No Day 0 bar" /> <span className="text-faint">·</span> <ArNum v={e.ar0} why="No benchmark" /></Row>
          <Row k="Volume / delivery">{isNum(e.vol_ratio) ? `${fmtNumber(e.vol_ratio, 1)}× average` : "—"} · {isNum(e.deliv_pct) ? `${fmtNumber(e.deliv_pct, 1)}% delivered` : "—"} (<SignedNum v={e.deliv_spike} suffix=" pt" why="No delivery history" />)</Row>
          <Row k="Close in day's range">{isNum(e.close_in_range) ? `${fmtNumber(e.close_in_range * 100, 0)}% of the way from low to high` : "—"}</Row>
          <Row k="From 52-week high"><SignedNum v={e.dist_52w_high} why="Less than 120 sessions of history" /></Row>
          <Row k="60-session strength vs market"><SignedNum v={e.rs_pre_60} suffix=" pt" why="Not enough history" /></Row>
          <Row k="Market cap (Day −1)">{isNum(e.mcap_cr) ? fmtCrore(e.mcap_cr) : "—"}</Row>
          <Row k="Beta (Day −250 to −30)">{isNum(e.beta) ? fmtNumber(e.beta, 2) : <Dash why="Fewer than 100 sessions in the estimation window" />}</Row>
          {e.price_breaks ? <Row k="Left out (data breaks)"><span className="text-warn" title="A corporate action is not reliably adjusted in the price history on these days, so their returns are not used and the event leaves the averages from there">{e.price_breaks.split(",").map((d) => day(d)).join(", ")}</span></Row> : null}
          <Row k="CAR +2..+20 / +2..+60"><ArNum v={e.car_d2_20} why="Window not complete yet, or the stock stopped trading" /> <span className="text-faint">·</span> <ArNum v={e.car_d2_60} why="Window not complete yet, or the stock stopped trading" /></Row>
        </Card>
        <Card title="Cumulative abnormal return, Day −20 to +120">
          {chart.length ? (
            <>
              <div className="mb-1 flex flex-wrap gap-3 text-[11.5px]">
                {lines.map((l, i) => <span key={l.key} className="flex items-center gap-1"><span className="h-0.5 w-3 rounded" style={{ background: SERIES[i] }} />{l.label}</span>)}
              </div>
              <div className="h-[230px]">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chart} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                    <CartesianGrid stroke="var(--grid)" vertical={false} />
                    <XAxis dataKey="day" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={16} />
                    <YAxis width={48} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={PCT_TICK} />
                    <ReferenceLine x={0} stroke="var(--border-strong)" strokeDasharray="3 3" />
                    <ReferenceLine y={0} stroke="var(--border-strong)" />
                    <Tooltip isAnimationActive={false} formatter={(v, n) => [PCT_TICK(Number(v)), String(n)]} labelFormatter={(d) => `Day ${d}`}
                      contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", fontSize: 12 }} />
                    {lines.map((l, i) => <Line key={l.key} dataKey={l.key} name={l.label} stroke={SERIES[i]} dot={false} strokeWidth={1.8} isAnimationActive={false} connectNulls={false} />)}
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <p className="text-[11px] text-muted">Cumulated from Day −20. Day 0 is the dashed line.</p>
            </>
          ) : <EmptyState title="No price path">{e.day0_reason ?? "No prices around this result."}</EmptyState>}
        </Card>
      </div>
      <Card title="This company's results" bodyClassName="p-0">
        <table className="w-full border-separate border-spacing-0 text-[12.5px]">
          <thead><tr className="text-[10.5px] uppercase tracking-wide text-muted">
            {["Quarter", "Day 0", "Timing", "SUE", "CAR +2..+20", "CAR +2..+60"].map((h, i) => <th key={h} className={cn("border-b border-line bg-surface-2 px-2.5 py-1.5 font-semibold", i > 2 ? "text-right" : "text-left")}>{h}</th>)}
          </tr></thead>
          <tbody>
            {history.slice(0, 16).map((h) => (
              <tr key={h.event_id} className={cn("cursor-pointer hover:bg-surface-2", h.event_id === e.event_id && "bg-accent-soft")}
                onClick={() => navigate({ to: "/pead", search: { tab: "events", event: h.event_id } })}>
                <td className="border-b border-line/60 px-2.5 py-1">{h.fiscal_label}</td>
                <td className="num border-b border-line/60 px-2.5 py-1">{day(h.day0)}</td>
                <td className="border-b border-line/60 px-2.5 py-1"><TimingBadge timing={h.timing_class as never} /></td>
                <td className="border-b border-line/60 px-2.5 py-1 text-right"><SueCell v={h.sue} reason="not available" /></td>
                <td className="border-b border-line/60 px-2.5 py-1 text-right"><ArNum v={h.car_d2_20} why="Not complete" /></td>
                <td className="border-b border-line/60 px-2.5 py-1 text-right"><ArNum v={h.car_d2_60} why="Not complete" /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

export function Events({ selected }: { selected?: string }) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const q = useQuery({ queryKey: ["pead", "events", text], queryFn: () => api<{ rows: PeadEvent[]; total: number }>(`/api/pead/events${qs({ q: text || undefined, limit: 600 })}`) });
  const columns = useMemo<Column<PeadEvent>[]>(() => [
    { key: "symbol", header: "Company", unit: "text", width: 120, pinned: true, value: (r) => r.symbol ?? r.isin },
    { key: "fiscal_label", header: "Quarter", unit: "text", width: 80 },
    { key: "event_time", header: "Public at (IST)", unit: "text", width: 150, cell: (r) => <span className="text-[11.5px]">{when(r.event_time)}</span> },
    { key: "timing_class", header: "Timing", unit: "text", width: 64, cell: (r) => <TimingBadge timing={r.timing_class} /> },
    { key: "day0", header: "Day 0", unit: "text", width: 96, value: (r) => r.day0 ?? "", cell: (r) => r.day0 ? <span className="num">{day(r.day0)}</span> : <Dash why={r.day0_reason ?? "unknown"} /> },
    { key: "sue", header: "SUE", width: 64, cell: (r) => <SueCell v={r.sue} flags={r.sue_flags} reason={r.sue_reason} n={r.sue_n} /> },
    { key: "gap_pct", header: "Gap", width: 70, cell: (r) => r.gap_meaningful === false ? <Dash why="Filed during market hours" /> : <SignedNum v={r.gap_pct} why="No Day 0 bar" /> },
    { key: "ar0", header: "AR Day 0", width: 76, cell: (r) => <ArNum v={r.ar0} why="No Day 0 return" /> },
    { key: "car_d2_20", header: "CAR +2..+20", width: 90, cell: (r) => <ArNum v={r.car_d2_20} why="Window not complete or stock stopped trading" /> },
    { key: "car_d2_60", header: "CAR +2..+60", width: 90, cell: (r) => <ArNum v={r.car_d2_60} why="Window not complete or stock stopped trading" /> },
    { key: "status", header: "Data", unit: "text", width: 120, cell: (r) => <span className={cn("text-[11.5px]", r.status === "ok" ? "text-muted" : "text-warn")}>{STATUS[r.status] ?? r.status}</span> },
  ], []);
  return (
    <div className={cn("grid gap-3", selected ? "xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]" : "")}>
      <Card title={<span>Result events {q.data ? <span className="font-normal text-muted">· {q.data.total} in the database{q.data.total > q.data.rows.length ? `, newest ${q.data.rows.length} shown` : ""}</span> : null}</span>}
        right={<Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Find a company" aria-label="Find a company" className="h-7 w-[180px]" />} bodyClassName="p-0">
        {q.isLoading ? <SkeletonRows rows={12} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.rows.length ? (
          <EmptyState title="No events">No result events are built for these companies yet.</EmptyState>
        ) : (
          <DataTable columns={columns} rows={q.data.rows} rowKey={(r) => r.event_id} height={selected ? 900 : 620}
            onRowOpen={(r) => navigate({ to: "/pead", search: { tab: "events", event: r.event_id } })} />
        )}
      </Card>
      {selected ? <div className="min-w-0"><Detail id={selected} onClose={() => navigate({ to: "/pead", search: { tab: "events" } })} /></div> : null}
    </div>
  );
}
