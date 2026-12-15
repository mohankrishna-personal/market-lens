import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ExternalLink } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Change } from "@/components/Num";
import { Sparkline } from "@/components/Sparkline";
import { EmptyState, ErrorState } from "@/components/States";
import { SignedBars, TimeChart } from "@/components/TimeChart";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { DASH, fmtCount, fmtCrore, fmtDate, fmtDateTime, fmtNumber, fmtPct, fmtPrice, isNum } from "@/lib/format";
import { native } from "@/lib/native";
import type {
  BreadthPayload, CalendarItem, DealsPayload, DeliveryPayload, FeedStatus, FlowsPayload, IndexCard, InsiderRow, IposPayload, McapBucket,
  Movers, PulseAnnouncement, SastRow, ScreenRow, SurveillancePayload, TrackerList,
} from "@/lib/types";
import { cn } from "@/lib/utils";

export interface WidgetProps {
  watchlist: number | null;
}

function Note({ children, tone = "faint" }: { children: ReactNode; tone?: "faint" | "warn" }) {
  if (!children) return null;
  return <div className={cn("text-[11px] leading-snug", tone === "warn" ? "rounded-md bg-warn-soft px-2 py-1 text-warn" : "text-faint")}>{children}</div>;
}

function Loading({ q, rows = 6, children }: { q: { isLoading: boolean; isError: boolean; error: unknown; refetch: () => unknown }; rows?: number; children: () => ReactNode }) {
  if (q.isLoading) return <SkeletonRows rows={rows} className="p-0" />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  return <>{children()}</>;
}

const th = "py-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint";
const crore = (v: number) => `${v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), 0)}`;

function StockCell({ isin, symbol, name }: { isin: string | null | undefined; symbol: string | null | undefined; name?: string | null }) {
  const label = <><span className="font-semibold text-ink">{symbol ?? DASH}</span>{name ? <span className="text-faint"> {name}</span> : null}</>;
  return isin ? <Link to="/company/$id" params={{ id: isin }} className="block truncate hover:underline">{label}</Link> : <span className="block truncate">{label}</span>;
}

function ExtLink({ href, children }: { href: string | null | undefined; children: ReactNode }) {
  if (!href) return <>{children}</>;
  return (
    <button type="button" className="inline-flex items-center gap-1 text-left text-accent hover:underline" onClick={() => native.openExternal(href)}>
      {children}<ExternalLink className="size-3" />
    </button>
  );
}

// ----------------------------------------------------------------------------- flows

export function FlowsWidget() {
  const q = useQuery({ queryKey: ["pulse-flows", 60], queryFn: () => api<FlowsPayload>("/api/pulse/flows?days=60") });
  const [who, setWho] = useState<"fii" | "dii">("fii");
  return (
    <Loading q={q}>{() => {
      const c = q.data!.cash;
      const last = c.rows[c.rows.length - 1];
      if (!c.rows.length) return <EmptyState className="py-6" title="No FII/DII figures yet">{c.note}</EmptyState>;
      return (
        <div className="space-y-2.5">
          <div className="grid grid-cols-2 gap-2">
            {(["fii", "dii"] as const).map((k) => {
              const net = last?.[`${k}_net`];
              return (
                <Tip key={k} content={`Bought Rs ${fmtNumber(last?.[`${k}_buy`] ?? null, 0)} crore, sold Rs ${fmtNumber(last?.[`${k}_sell`] ?? null, 0)} crore on ${fmtDate(last?.date)}. ${c.scope}.`}>
                  <div className="rounded-lg bg-surface-2 px-3 py-2" tabIndex={0}>
                    <div className="text-[11px] text-muted">{k === "fii" ? "Foreign institutions (FII/FPI)" : "Domestic institutions (DII)"}</div>
                    <div className={cn("num mt-0.5 text-[16px] font-semibold", isNum(net) && net < 0 ? "text-down" : "text-up")}>
                      {isNum(net) ? `${net >= 0 ? "Bought" : "Sold"} ₹${fmtNumber(Math.abs(net), 0)} cr` : DASH}
                    </div>
                  </div>
                </Tip>
              );
            })}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-[11.5px] text-muted">Net cash flow, Rs crore</span>
            <Segmented label="Who" value={who} onChange={setWho} options={[{ value: "fii", label: "FII" }, { value: "dii", label: "DII" }]} />
          </div>
          <SignedBars rows={c.rows} valueKey={`${who}_net`} name={who === "fii" ? "FII net" : "DII net"} fmt={crore} ariaLabel="Daily institutional net cash flow" />
          <Note>{c.note} Provisional figures, {c.scope}; as of {fmtDate(last?.date)}.</Note>
        </div>
      );
    }}</Loading>
  );
}

export function ParticipantsWidget() {
  const q = useQuery({ queryKey: ["pulse-flows", 250], queryFn: () => api<FlowsPayload>("/api/pulse/flows?days=250") });
  return (
    <Loading q={q}>{() => {
      const p = q.data!.participants;
      if (!p.rows.length) return <EmptyState className="py-6" title="No open-interest data yet">{p.note}</EmptyState>;
      return (
        <div className="space-y-2.5">
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead>
                <tr><th className={cn(th, "text-left")}>Who</th><th className={cn(th, "text-right")}>Index futures net</th>
                  <th className={cn(th, "text-right")}>Long %</th><th className={cn(th, "text-right")}>Index calls net</th>
                  <th className={cn(th, "text-right")}>Index puts net</th><th className={cn(th, "text-right")}>Stock futures net</th></tr>
              </thead>
              <tbody>
                {p.rows.filter((r) => r.participant !== "TOTAL").map((r) => (
                  <tr key={r.participant} className="border-t border-line/70">
                    <td className="py-1.5"><Tip content={`${r.label}: ${fmtCount(r.fut_idx_long)} long, ${fmtCount(r.fut_idx_short)} short index-futures contracts.`}><span tabIndex={0}>{r.label}</span></Tip></td>
                    <td className={cn("num py-1.5 text-right", r.fut_idx_net < 0 ? "text-down" : "text-up")}>{fmtCount(r.fut_idx_net)}</td>
                    <td className="num py-1.5 text-right">{fmtPct(r.fut_idx_long_pct, 1)}</td>
                    <td className="num py-1.5 text-right">{fmtCount(r.opt_idx_call_net)}</td>
                    <td className="num py-1.5 text-right">{fmtCount(r.opt_idx_put_net)}</td>
                    <td className="num py-1.5 text-right">{fmtCount(r.fut_stk_net)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="text-[11.5px] text-muted">FII net long % in index futures</div>
          <TimeChart rows={p.history as never} series={[{ key: "fii_long_pct", name: "FII long %" }]} height={150} yDomain={[0, 100]} refLines={[{ y: 50 }]}
            fmt={(v) => `${fmtNumber(v, 0)}%`} ariaLabel="FII long share of index futures over time" />
          <Note>Number of contracts (long minus short) at the close of {fmtDate(p.as_of)}. {p.source}.</Note>
        </div>
      );
    }}</Loading>
  );
}

// ----------------------------------------------------------------------------- breadth and delivery

export function BreadthWidget() {
  const q = useQuery({ queryKey: ["pulse-breadth"], queryFn: () => api<BreadthPayload>("/api/pulse/breadth?days=250") });
  const [view, setView] = useState<"ma" | "highs" | "ad">("ma");
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      const b = d.latest;
      if (!b) return <EmptyState className="py-6" title="No breadth history yet">{d.note}</EmptyState>;
      const total = b.advances + b.declines + b.unchanged || 1;
      return (
        <div className="space-y-2.5">
          <div>
            <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full" role="img" aria-label={`${b.advances} advances, ${b.declines} declines`}>
              <div style={{ width: `${(b.advances / total) * 100}%`, background: "var(--up-fill)" }} />
              <div style={{ width: `${(b.unchanged / total) * 100}%`, background: "var(--border-strong)" }} />
              <div style={{ width: `${(b.declines / total) * 100}%`, background: "var(--down-fill)" }} />
            </div>
            <div className="mt-1 flex justify-between text-[11.5px]">
              <span className="text-up">▲ <span className="num">{fmtCount(b.advances)}</span></span>
              <span className="text-muted">A/D <span className="num text-ink">{fmtNumber(b.ad_ratio, 2)}</span> · {fmtDate(b.date)}</span>
              <span className="text-down">▼ <span className="num">{fmtCount(b.declines)}</span></span>
            </div>
          </div>
          <div className="grid grid-cols-4 gap-1.5 text-center text-[11px]">
            {[["Above 50-day", fmtPct(b.above_50, 0)], ["Above 200-day", fmtPct(b.above_200, 0)], ["52w highs", fmtCount(b.highs)], ["52w lows", fmtCount(b.lows)]].map(([k, v]) => (
              <div key={k} className="rounded-md bg-surface-2 px-1 py-1.5"><div className="text-muted">{k}</div><div className="num text-[13px] font-semibold text-ink">{v}</div></div>
            ))}
          </div>
          <div className="flex justify-end">
            <Segmented label="Breadth chart" value={view} onChange={setView}
              options={[{ value: "ma", label: "Above averages" }, { value: "highs", label: "Highs − lows" }, { value: "ad", label: "A/D ratio" }]} />
          </div>
          {view === "ma" ? (
            <TimeChart rows={d.rows} series={[{ key: "above_50", name: "Above 50-day", slot: 1 }, { key: "above_200", name: "Above 200-day", slot: 2 }]}
              height={160} yDomain={[0, 100]} refLines={[{ y: 50 }]} fmt={(v) => `${fmtNumber(v, 0)}%`} ariaLabel="Share of Nifty 500 above moving averages" />
          ) : view === "highs" ? (
            <SignedBars rows={d.rows} valueKey="net_highs" name="Highs minus lows" fmt={(v) => fmtNumber(v, 0)} height={160} ariaLabel="52-week highs minus lows" />
          ) : (
            <TimeChart rows={d.rows} series={[{ key: "ad_ratio", name: "Advance/decline ratio" }]} height={160} refLines={[{ y: 1 }]}
              fmt={(v) => fmtNumber(v, 2)} ariaLabel="Advance decline ratio" />
          )}
          <Note>{d.universe} {d.note}</Note>
        </div>
      );
    }}</Loading>
  );
}

export function DeliveryWidget() {
  const q = useQuery({ queryKey: ["pulse-delivery"], queryFn: () => api<DeliveryPayload>("/api/pulse/delivery?days=250") });
  const navigate = useNavigate();
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      if (!d.rows.length) return <EmptyState className="py-6" title="No delivery history yet">Delivery data comes from the NSE full bhavcopy (from 2020).</EmptyState>;
      return (
        <div className="space-y-2.5">
          <div className="flex items-baseline justify-between">
            <Tip content={d.formula ?? ""}><span className="num text-[20px] font-semibold text-ink" tabIndex={0}>{fmtPct(d.latest?.delivery_pct, 1)}</span></Tip>
            <span className="text-[11.5px] text-muted">20-day average <span className="num text-ink">{fmtPct(d.latest?.avg_20, 1)}</span> · {fmtDate(d.latest?.date)}</span>
          </div>
          <TimeChart rows={d.rows} series={[{ key: "delivery_pct", name: "Delivery % of traded value", slot: 1 }, { key: "avg_20", name: "20-day average", slot: 2 }]}
            height={150} fmt={(v) => `${fmtNumber(v, 0)}%`} ariaLabel="Market delivery percentage" />
          {d.shockers.length ? (
            <table className="w-full text-[12px]">
              <thead><tr><th className={cn(th, "text-left")}>Delivery shockers</th><th className={cn(th, "text-right")}>Delivery</th><th className={cn(th, "text-right")}>1M avg</th><th className={cn(th, "text-right")}>Change</th></tr></thead>
              <tbody>
                {d.shockers.slice(0, 8).map((r) => (
                  <tr key={String(r.isin)} className="cursor-pointer border-t border-line/70 hover:bg-surface-2" onClick={() => navigate({ to: "/company/$id", params: { id: String(r.isin) } })}>
                    <td className="max-w-0 py-1.5"><span className="block truncate font-semibold text-ink">{r.symbol}</span></td>
                    <td className="num py-1.5 text-right">{fmtPct(r.delivery_pct as number, 0)}</td>
                    <td className="num py-1.5 text-right text-muted">{fmtPct(r.delivery_1m as number, 0)}</td>
                    <td className="py-1.5 text-right"><Change v={r.change_pct as number} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
          <Note>{d.source}. Shockers: liquid stocks with delivery at least 50% and furthest above their 1-month average.</Note>
        </div>
      );
    }}</Loading>
  );
}

// ----------------------------------------------------------------------------- surveillance, deals, insider

export function SurveillanceWidget({ watchlist }: WidgetProps) {
  const q = useQuery({ queryKey: ["pulse-surv", watchlist], queryFn: () => api<SurveillancePayload>(`/api/pulse/surveillance${qs({ watchlist })}`) });
  const [list, setList] = useState("all");
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      if (!d.lists.length) return <EmptyState className="py-6" title="Surveillance lists not fetched">{d.note}</EmptyState>;
      const rows = d.members.filter((m) => list === "all" || m.list === list || (list === "new" && m.new));
      return (
        <div className="space-y-2">
          <div className="flex flex-wrap gap-1.5">
            {d.lists.map((l) => (
              <Badge key={l.list} tone="outline">{l.label}: <span className="num text-ink">{l.members}</span>{l.added ? <span className="text-warn"> (+{l.added} new)</span> : null}</Badge>
            ))}
          </div>
          <Segmented label="List" value={list} onChange={setList}
            options={[{ value: "all", label: "All" }, { value: "ASM-LT", label: "ASM long" }, { value: "ASM-ST", label: "ASM short" }, { value: "GSM", label: "GSM" }, { value: "new", label: "New" }]} />
          {rows.length ? (
            <div className="max-h-[300px] overflow-y-auto">
              <table className="w-full text-[12px]">
                <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Stock</th><th className={cn(th, "text-left")}>List</th><th className={cn(th, "text-left")}>Stage</th><th className={cn(th, "text-right")}>Since</th></tr></thead>
                <tbody>
                  {rows.map((m) => (
                    <tr key={`${m.list}-${m.symbol}`} className="border-t border-line/70">
                      <td className="max-w-0 py-1.5"><StockCell isin={m.isin} symbol={m.symbol} name={m.company} /></td>
                      <td className="py-1.5 text-muted">{m.list}{m.new ? <Badge tone="warn" className="ml-1">new</Badge> : null}</td>
                      <td className="py-1.5"><Tip content={m.description ?? m.code ?? ""}><span tabIndex={0}>{m.stage ?? DASH}</span></Tip></td>
                      <td className="num py-1.5 text-right text-muted">{m.since_tracking_began ? `≤ ${fmtDate(m.first_seen)}` : fmtDate(m.first_seen)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="py-4 text-center text-[12px] text-muted">{watchlist ? "None of this watchlist's stocks are on these lists." : "Nothing in this list."}</div>}
          <Note>{d.note} "≤" marks stocks already listed when tracking began. {d.source}, {fmtDate(d.lists[0]?.as_of)}.</Note>
        </div>
      );
    }}</Loading>
  );
}

export function DealsWidget({ watchlist }: WidgetProps) {
  const [kind, setKind] = useState<"all" | "bulk" | "block" | "short">("all");
  const q = useQuery({ queryKey: ["pulse-deals", kind, watchlist], queryFn: () => api<DealsPayload>(`/api/pulse/deals${qs({ days: 7, kind: kind === "all" ? null : kind, watchlist })}`) });
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      return (
        <div className="space-y-2">
          <Segmented label="Kind" value={kind} onChange={setKind}
            options={[{ value: "all", label: "All" }, { value: "bulk", label: "Bulk" }, { value: "block", label: "Block" }, { value: "short", label: "Short" }]} />
          {d.rows.length ? (
            <div className="max-h-[320px] overflow-y-auto">
              <table className="w-full text-[12px]">
                <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Date</th><th className={cn(th, "text-left")}>Stock</th><th className={cn(th, "text-left")}>Client</th>
                  <th className={cn(th, "text-right")}>Side</th><th className={cn(th, "text-right")}>Value</th></tr></thead>
                <tbody>
                  {d.rows.slice(0, 150).map((r) => (
                    <tr key={r.id} className="border-t border-line/70">
                      <td className="num whitespace-nowrap py-1.5 text-muted">{fmtDate(r.date, false)}</td>
                      <td className="max-w-[140px] py-1.5"><StockCell isin={r.isin} symbol={r.symbol} /></td>
                      <td className="max-w-0 py-1.5"><Tip content={`${r.kind} deal: ${fmtCount(r.quantity)} shares at ${fmtPrice(r.price)}${r.remarks ? ` (${r.remarks})` : ""}`}>
                        <span className="block truncate text-muted" tabIndex={0}>{r.client ?? (r.kind === "short" ? "short selling (not named)" : DASH)}</span></Tip></td>
                      <td className={cn("py-1.5 text-right text-[11px] font-semibold", r.side === "BUY" ? "text-up" : r.side === "SELL" ? "text-down" : "text-muted")}>{r.side ?? r.kind}</td>
                      <td className="num py-1.5 text-right">{isNum(r.value_cr) ? fmtCrore(r.value_cr) : fmtCount(r.quantity)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="py-4 text-center text-[12px] text-muted">No deals in this view.</div>}
          <Note>{d.note} Client names as disclosed by the exchange.</Note>
        </div>
      );
    }}</Loading>
  );
}

export function InsiderWidget({ watchlist }: WidgetProps) {
  const q = useQuery({ queryKey: ["pulse-insider", watchlist], queryFn: () => api<{ insider: InsiderRow[]; sast: SastRow[]; insider_note: string; sast_note: string | null }>(`/api/pulse/insider${qs({ days: 30, watchlist })}`) });
  const [tab, setTab] = useState<"insider" | "sast">("insider");
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      return (
        <div className="space-y-2">
          <Segmented label="Disclosures" value={tab} onChange={setTab} options={[{ value: "insider", label: `Insider trades (${d.insider.length})` }, { value: "sast", label: `Takeover code (${d.sast.length})` }]} />
          <div className="max-h-[300px] overflow-y-auto">
            <table className="w-full text-[12px]">
              <tbody>
                {tab === "insider" ? d.insider.map((r, i) => (
                  <tr key={r.id ?? i} className="border-t border-line/70">
                    <td className="max-w-[110px] py-1.5"><StockCell isin={r.isin} symbol={r.symbol} /></td>
                    <td className="max-w-0 py-1.5"><Tip content={`${r.category ?? ""}; ${r.mode ?? ""}; ${fmtCount(r.quantity)} ${r.security_type ?? ""}; holding ${fmtPct(r.before_pct, 2)} → ${fmtPct(r.after_pct, 2)}`}>
                      <span className="block truncate" tabIndex={0}>{r.person ?? DASH} <span className="text-faint">({r.category ?? "insider"})</span></span></Tip></td>
                    <td className={cn("py-1.5 text-right text-[11px] font-semibold", /sell/i.test(r.trade_type ?? "") ? "text-down" : /buy/i.test(r.trade_type ?? "") ? "text-up" : "text-muted")}>{r.trade_type ?? DASH}</td>
                    <td className="num py-1.5 text-right">{isNum(r.value) ? `₹${fmtNumber(r.value / 1e5, 1)} L` : DASH}</td>
                    <td className="py-1.5 pl-2 text-right"><ExtLink href={r.link}>{fmtDate(r.at, false)}</ExtLink></td>
                  </tr>
                )) : d.sast.map((r, i) => (
                  <tr key={r.id ?? i} className="border-t border-line/70">
                    <td className="max-w-[110px] py-1.5"><StockCell isin={r.isin} symbol={r.symbol} /></td>
                    <td className="max-w-0 py-1.5"><span className="block truncate">{r.acquirer ?? DASH}{r.promoter ? <span className="text-faint"> (promoter)</span> : null}</span></td>
                    <td className={cn("py-1.5 text-right text-[11px] font-semibold", r.deal_type === "Sale" ? "text-down" : "text-up")}>{r.deal_type}</td>
                    <td className="num py-1.5 text-right">{fmtPct(r.pct_after, 2)}</td>
                    <td className="py-1.5 pl-2 text-right"><ExtLink href={r.link}>{fmtDate(r.at, false)}</ExtLink></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {(tab === "insider" ? d.insider : d.sast).length === 0 ? <div className="py-4 text-center text-[12px] text-muted">Nothing in the last 30 days.</div> : null}
          </div>
          <Note>{tab === "insider" ? d.insider_note : (d.sast_note ?? "SEBI takeover-code (Reg. 29) disclosures, market-wide. % is the holding after the transaction.")}</Note>
        </div>
      );
    }}</Loading>
  );
}

// ----------------------------------------------------------------------------- IPOs, calendar, announcements

export function IposWidget() {
  const q = useQuery({ queryKey: ["pulse-ipos"], queryFn: () => api<IposPayload>("/api/pulse/ipos") });
  const [tab, setTab] = useState<"open" | "upcoming" | "closed">("open");
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      const rows = d[tab];
      return (
        <div className="space-y-2">
          <Segmented label="IPO stage" value={tab} onChange={setTab}
            options={[{ value: "open", label: `Open (${d.open.length})` }, { value: "upcoming", label: `Upcoming (${d.upcoming.length})` }, { value: "closed", label: `Recent (${d.closed.length})` }]} />
          {rows.length ? (
            <div className="max-h-[300px] overflow-y-auto">
              <table className="w-full text-[12px]">
                <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Company</th><th className={cn(th, "text-left")}>Price band</th>
                  <th className={cn(th, "text-right")}>Dates</th>{tab === "open" ? <th className={cn(th, "text-right")}>Subscribed</th> : null}</tr></thead>
                <tbody>
                  {rows.map((r) => (
                    <tr key={`${r.symbol}-${r.open_date}`} className="border-t border-line/70">
                      <td className="max-w-0 py-1.5">
                        <span className="block truncate">{r.listed && r.isin ? <Link to="/company/$id" params={{ id: r.isin }} className="hover:underline">{r.company}</Link> : r.company}
                          {" "}<Badge tone={r.segment === "SME" ? "warn" : "neutral"}>{r.segment ?? "—"}</Badge></span>
                      </td>
                      <td className="py-1.5 text-muted">{r.price_band ?? DASH}</td>
                      <td className="num whitespace-nowrap py-1.5 text-right text-muted">{fmtDate(r.open_date, false)}–{fmtDate(r.close_date, false)}</td>
                      {tab === "open" ? <td className="num py-1.5 text-right">{isNum(r.subscribed_times) ? `${fmtNumber(r.subscribed_times, 2)}×` : DASH}</td> : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="py-4 text-center text-[12px] text-muted">No issues in this list.</div>}
          <Note>{d.note ?? `${d.source}. ${tab === "open" ? d.subscription_note : ""} SME issues carry higher risk and lower liquidity.`}</Note>
        </div>
      );
    }}</Loading>
  );
}

const KIND_LABEL: Record<CalendarItem["kind"], string> = { results: "Results", corporate_action: "Action", ipo: "IPO", holiday: "Holiday" };

export function CalendarWidget({ watchlist }: WidgetProps) {
  const q = useQuery({ queryKey: ["pulse-calendar", watchlist], queryFn: () => api<{ items: CalendarItem[]; note: string; sources: string }>(`/api/pulse/calendar${qs({ days: 30, watchlist })}`) });
  const [kind, setKind] = useState<"all" | CalendarItem["kind"]>("all");
  return (
    <Loading q={q}>{() => {
      const items = q.data!.items.filter((i) => kind === "all" || i.kind === kind);
      const days = [...new Set(items.map((i) => i.date))];
      return (
        <div className="space-y-2">
          <Segmented label="Event kind" value={kind} onChange={setKind}
            options={[{ value: "all", label: "All" }, { value: "results", label: "Results" }, { value: "corporate_action", label: "Actions" }, { value: "ipo", label: "IPOs" }, { value: "holiday", label: "Holidays" }]} />
          <div className="max-h-[320px] space-y-2 overflow-y-auto pr-1">
            {days.length ? days.map((d) => (
              <div key={d}>
                <div className="sticky top-0 bg-surface py-0.5 text-[11px] font-semibold text-muted">{fmtDate(d)}</div>
                {items.filter((i) => i.date === d).map((i, n) => (
                  <div key={`${i.title}-${n}`} className="flex items-center gap-2 border-t border-line/60 py-1 text-[12px]">
                    <Badge tone={i.kind === "holiday" ? "warn" : i.kind === "results" ? "info" : "neutral"} className="w-14 justify-center">{KIND_LABEL[i.kind]}</Badge>
                    <Tip content={i.detail ?? i.title}>
                      <span className="min-w-0 flex-1 truncate" tabIndex={0}>
                        {i.isin ? <Link to="/company/$id" params={{ id: i.isin }} className="hover:underline">{i.title}</Link> : i.title}
                      </span>
                    </Tip>
                  </div>
                ))}
              </div>
            )) : <div className="py-4 text-center text-[12px] text-muted">Nothing scheduled in the next 30 days{watchlist ? " for this watchlist" : ""}.</div>}
          </div>
          <Note>{q.data!.note} Sources: {q.data!.sources}.</Note>
        </div>
      );
    }}</Loading>
  );
}

export function AnnouncementsWidget({ watchlist }: WidgetProps) {
  const q = useQuery({ queryKey: ["pulse-ann", watchlist], queryFn: () => api<{ items: PulseAnnouncement[]; note: string | null; source: string }>(`/api/pulse/announcements${qs({ limit: 60, watchlist })}`) });
  return (
    <Loading q={q}>{() => {
      const d = q.data!;
      return (
        <div className="space-y-2">
          <div className="max-h-[340px] overflow-y-auto">
            {d.items.map((a) => (
              <div key={a.id} className="border-t border-line/60 py-1.5 text-[12px] first:border-t-0">
                <div className="flex items-center gap-1.5">
                  <StockCell isin={a.isin} symbol={a.symbol} />
                  <Badge tone="neutral">{a.category_label}</Badge>
                  <span className="ml-auto whitespace-nowrap text-[11px] text-faint">{fmtDateTime(a.at).replace(/ \d{4},/, ",")}</span>
                </div>
                <div className="mt-0.5 truncate text-muted"><ExtLink href={a.link}>{a.subject}</ExtLink></div>
              </div>
            ))}
            {!d.items.length ? <div className="py-4 text-center text-[12px] text-muted">{d.note ?? "Nothing in the last day."}</div> : null}
          </div>
          <Note>{d.source}: results, board outcomes, dividends, ratings, auditor, management, orders and capital, from the last day loaded. Exchange wording, broadcast time IST.</Note>
        </div>
      );
    }}</Loading>
  );
}

// ----------------------------------------------------------------------------- market summary widgets

export function IndicesWidget() {
  const q = useQuery({ queryKey: ["indices", "63"], queryFn: () => api<{ as_of: string | null; indices: IndexCard[] }>("/api/indices?days=63") });
  return (
    <Loading q={q}>{() => (
      <table className="w-full text-[12px]">
        <thead><tr><th className={cn(th, "text-left")}>Index</th><th className={cn(th, "text-right")}>Close</th><th className={cn(th, "text-right")}>1D</th><th className={cn(th, "text-right")}>1M</th><th className={cn(th, "text-right")}>3M</th></tr></thead>
        <tbody>
          {q.data!.indices.slice(0, 16).map((ix) => (
            <tr key={ix.name} className="border-t border-line/70">
              <td className="py-1.5"><span className="truncate">{ix.name}</span>{ix.freshness === "delayed" ? <Badge tone="warn" className="ml-1">Yahoo</Badge> : null}</td>
              <td className="num py-1.5 text-right">{fmtNumber(ix.close, 2)}</td>
              <td className="py-1.5 text-right"><Change v={ix.change_pct} /></td>
              <td className="py-1.5 text-right"><Change v={ix.ret_1m} /></td>
              <td className="py-1.5 text-right"><Change v={ix.ret_3m} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    )}</Loading>
  );
}

export function MoversWidget() {
  const q = useQuery({ queryKey: ["movers"], queryFn: () => api<Movers>("/api/market/movers") });
  const [tab, setTab] = useState<"gainers" | "losers" | "volume_shockers">("gainers");
  const navigate = useNavigate();
  return (
    <Loading q={q}>{() => {
      const rows = (q.data![tab] ?? []) as ScreenRow[];
      return (
        <div className="space-y-2">
          <Segmented label="Movers" value={tab} onChange={setTab} options={[{ value: "gainers", label: "Gainers" }, { value: "losers", label: "Losers" }, { value: "volume_shockers", label: "Volume" }]} />
          <table className="w-full text-[12px]">
            <tbody>
              {rows.slice(0, 10).map((r) => (
                <tr key={r.isin} className="cursor-pointer border-t border-line/70 hover:bg-surface-2" onClick={() => navigate({ to: "/company/$id", params: { id: r.isin } })}>
                  <td className="max-w-0 py-1.5"><span className="block truncate font-semibold text-ink">{r.symbol} <span className="font-normal text-faint">{r.name}</span></span></td>
                  <td className="num py-1.5 text-right">{fmtPrice(r.price as number)}</td>
                  <td className="py-1.5 text-right"><Change v={r.change_pct as number} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <Note>{q.data!.universe}.</Note>
        </div>
      );
    }}</Loading>
  );
}

export function McapWidget() {
  const q = useQuery({ queryKey: ["pulse-mcap"], queryFn: () => api<{ buckets: McapBucket[]; rule: string }>("/api/pulse/mcap") });
  return (
    <Loading q={q}>{() => (
      <div className="space-y-2">
        <table className="w-full text-[12px]">
          <thead><tr><th className={cn(th, "text-left")}>Size</th><th className={cn(th, "text-right")}>Companies</th><th className={cn(th, "text-right")}>Share of value</th>
            <th className={cn(th, "text-right")}>Adv / Dec</th><th className={cn(th, "text-right")}>Median 1M</th></tr></thead>
          <tbody>
            {q.data!.buckets.map((b) => (
              <tr key={b.bucket} className="border-t border-line/70">
                <td className="py-1.5">{b.bucket}<div className="text-[10.5px] text-faint">from {fmtCrore(b.smallest)}</div></td>
                <td className="num py-1.5 text-right">{fmtCount(b.companies)}</td>
                <td className="num py-1.5 text-right">{fmtPct(b.share_pct, 0)}</td>
                <td className="num py-1.5 text-right"><span className="text-up">{fmtCount(b.advances)}</span> / <span className="text-down">{fmtCount(b.declines)}</span></td>
                <td className="py-1.5 text-right"><Change v={b.median_1m} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <Note>{q.data!.rule}</Note>
      </div>
    )}</Loading>
  );
}

export function TrackersWidget() {
  const q = useQuery({ queryKey: ["trackers"], queryFn: () => api<TrackerList>("/api/trackers") });
  return (
    <Loading q={q}>{() => (
      <div className="space-y-1">
        {q.data!.series.map((s) => (
          <Link key={s.id} to="/sectors" search={{ view: "trackers", series: s.id }} className="grid grid-cols-[1fr_auto_auto] items-center gap-2 rounded px-1 py-1 text-[12px] hover:bg-surface-2">
            <span className="truncate">{s.name} <span className="text-faint">· {s.label}</span></span>
            <Sparkline values={s.spark.filter(isNum) as number[]} width={70} height={20} />
            <span className="w-28 text-right"><span className="num text-ink">{fmtNumber(s.latest, 2)}</span> {isNum(s.change) ? <span className={cn("num text-[11px]", s.change < 0 ? "text-down" : "text-up")}>{s.change > 0 ? "+" : ""}{fmtNumber(s.change, 1)}</span> : null}</span>
          </Link>
        ))}
        <Note>Macro, commodity and production series with the stocks linked to them. Import more on Sectors → Trackers.</Note>
      </div>
    )}</Loading>
  );
}

export function FeedsWidget() {
  const q = useQuery({ queryKey: ["pulse-feeds"], queryFn: () => api<{ feeds: FeedStatus[]; built_at: string | null }>("/api/pulse/feeds"), refetchInterval: 60_000 });
  return (
    <Loading q={q}>{() => (
      <div className="space-y-1">
        {q.data!.feeds.map((f) => (
          <Tip key={f.key} content={f.error ? `Last error: ${f.error}` : f.last_ok_at ? `Last fetched ${fmtDateTime(f.last_ok_at)}` : "Not fetched yet"}>
            <div className="flex items-center gap-2 text-[12px]" tabIndex={0}>
              <Badge tone={f.state === "ok" ? "up" : f.state === "failing" ? "warn" : "neutral"} className="w-16 justify-center">{f.state === "ok" ? "OK" : f.state === "failing" ? "Off" : "Not yet"}</Badge>
              <span className="min-w-0 flex-1 truncate">{f.label}</span>
              <span className="text-[11px] text-faint">{f.last_ok_at ? fmtDate(f.last_ok_at, false) : DASH}</span>
            </div>
          </Tip>
        ))}
        <Note>"Off" means the source did not answer on its last try: its widget says so instead of showing old data as new. Breadth and mood rebuilt {fmtDateTime(q.data!.built_at)}.</Note>
      </div>
    )}</Loading>
  );
}
