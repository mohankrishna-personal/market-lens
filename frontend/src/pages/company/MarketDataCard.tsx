import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { Card, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtCount, fmtCrore, fmtDate, fmtNumber, fmtPct, fmtPrice, isNum } from "@/lib/format";
import { native } from "@/lib/native";
import type { CompanyMarketData } from "@/lib/types";
import { cn } from "@/lib/utils";

const th = "px-2 py-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint";

function Src({ href, children }: { href: string | null; children: React.ReactNode }) {
  return href ? (
    <button type="button" className="inline-flex items-center gap-1 text-accent hover:underline" onClick={() => native.openExternal(href)}>{children}<ExternalLink className="size-3" /></button>
  ) : <>{children}</>;
}

/** Bulk and block deals, insider (PIT) and takeover (SAST) disclosures, and exchange surveillance history for one company. */
export function MarketDataCard({ isin }: { isin: string }) {
  const q = useQuery({ queryKey: ["company-market", isin], queryFn: () => api<CompanyMarketData>(`/api/company/${isin}/market`) });
  const [tab, setTab] = useState<"insider" | "deals" | "sast" | "surveillance">("insider");
  if (q.isLoading) return <Card title="Insider trades, deals and surveillance"><SkeletonRows rows={5} className="p-0" /></Card>;
  if (q.isError) return <Card title="Insider trades, deals and surveillance"><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const d = q.data!;
  const current = d.surveillance.filter((s) => s.current);
  return (
    <Card title="Insider trades, deals and surveillance" bodyClassName="p-0"
      right={<Segmented label="Disclosures" value={tab} onChange={setTab} options={[
        { value: "insider", label: `Insider (${d.insider.length})` }, { value: "deals", label: `Deals (${d.deals.length})` },
        { value: "sast", label: `Takeover (${d.sast.length})` }, { value: "surveillance", label: current.length ? "ASM/GSM ●" : "ASM/GSM" },
      ]} />}>
      {current.length ? (
        <div className="border-b border-line bg-warn-soft px-3.5 py-1.5 text-[12px] text-warn">
          On an exchange surveillance list now: {current.map((s) => `${s.list} ${s.stage ?? ""}`.trim()).join(", ")}. Trading may carry extra margin or price-band limits.
        </div>
      ) : null}
      <div className="max-h-[360px] overflow-y-auto">
        {tab === "insider" ? (
          d.insider.length ? (
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Person</th><th className={cn(th, "text-left")}>Type</th>
                <th className={cn(th, "text-right")}>Quantity</th><th className={cn(th, "text-right")}>Value</th><th className={cn(th, "text-right")}>Holding after</th><th className={cn(th, "text-right")}>Disclosed</th></tr></thead>
              <tbody>
                {d.insider.map((r, i) => (
                  <tr key={i} className="border-t border-line/70">
                    <td className="max-w-0 px-2 py-1.5"><span className="block truncate">{r.person ?? DASH}</span><span className="text-[10.5px] text-faint">{r.category} · {r.mode}</span></td>
                    <td className={cn("px-2 py-1.5 text-[11px] font-semibold", /sell/i.test(r.trade_type ?? "") ? "text-down" : /buy/i.test(r.trade_type ?? "") ? "text-up" : "text-muted")}>{r.trade_type ?? DASH}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtCount(r.quantity)}</td>
                    <td className="num px-2 py-1.5 text-right">{isNum(r.value) ? `₹${fmtNumber(r.value / 1e5, 1)} L` : DASH}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtPct(r.after_pct, 2)}</td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-right"><Src href={r.link}>{fmtDate(r.at)}</Src></td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="px-3.5 py-5 text-center text-[12px] text-muted">{d.notes.insider ?? "No insider-trading disclosures in the last two years."}</div>
        ) : tab === "deals" ? (
          d.deals.length ? (
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Date</th><th className={cn(th, "text-left")}>Client</th><th className={cn(th, "text-right")}>Side</th>
                <th className={cn(th, "text-right")}>Quantity</th><th className={cn(th, "text-right")}>Price</th><th className={cn(th, "text-right")}>Value</th></tr></thead>
              <tbody>
                {d.deals.map((r, i) => (
                  <tr key={i} className="border-t border-line/70">
                    <td className="num whitespace-nowrap px-2 py-1.5 text-muted">{fmtDate(r.date)} <Badge tone="neutral">{r.kind}</Badge></td>
                    <td className="max-w-0 px-2 py-1.5"><span className="block truncate">{r.client ?? "not named"}</span></td>
                    <td className={cn("px-2 py-1.5 text-right text-[11px] font-semibold", r.side === "BUY" ? "text-up" : r.side === "SELL" ? "text-down" : "text-muted")}>{r.side ?? DASH}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtCount(r.quantity)}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtPrice(r.price)}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtCrore(r.value_cr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="px-3.5 py-5 text-center text-[12px] text-muted">No bulk, block or short deals stored for this company.</div>
        ) : tab === "sast" ? (
          d.sast.length ? (
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>Acquirer or seller</th><th className={cn(th, "text-left")}>Regulation</th>
                <th className={cn(th, "text-right")}>Holding after</th><th className={cn(th, "text-right")}>Disclosed</th></tr></thead>
              <tbody>
                {d.sast.map((r, i) => (
                  <tr key={i} className="border-t border-line/70">
                    <td className="max-w-0 px-2 py-1.5"><span className="block truncate">{r.acquirer ?? DASH}{r.promoter ? <span className="text-faint"> (promoter)</span> : null}</span>
                      <span className={cn("text-[10.5px] font-semibold", r.deal_type === "Sale" ? "text-down" : "text-up")}>{r.deal_type}</span> <span className="text-[10.5px] text-faint">{r.period}</span></td>
                    <td className="px-2 py-1.5 text-muted">{r.regulation}</td>
                    <td className="num px-2 py-1.5 text-right">{fmtPct(r.pct_after, 2)}</td>
                    <td className="whitespace-nowrap px-2 py-1.5 text-right"><Src href={r.link}>{fmtDate(r.at)}</Src></td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="px-3.5 py-5 text-center text-[12px] text-muted">No takeover-code disclosures stored for this company.</div>
        ) : (
          d.surveillance.length ? (
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface"><tr><th className={cn(th, "text-left")}>List</th><th className={cn(th, "text-left")}>Stage</th><th className={cn(th, "text-right")}>From</th><th className={cn(th, "text-right")}>To</th></tr></thead>
              <tbody>
                {d.surveillance.map((s, i) => (
                  <tr key={i} className="border-t border-line/70">
                    <td className="px-2 py-1.5">{s.list}</td>
                    <td className="px-2 py-1.5"><Tip content={s.description ?? s.code ?? ""}><span tabIndex={0}>{s.stage ?? DASH}</span></Tip></td>
                    <td className="num px-2 py-1.5 text-right">{fmtDate(s.first_seen)}</td>
                    <td className="num px-2 py-1.5 text-right">{s.current ? "now" : fmtDate(s.last_seen)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className="px-3.5 py-5 text-center text-[12px] text-muted">{d.lists_loaded ? "Not on any ASM or GSM list since tracking began." : "The surveillance lists have not been fetched yet."}</div>
        )}
      </div>
      <div className="space-y-0.5 border-t border-line px-3.5 py-2 text-[11px] text-faint">
        <div>Source: NSE disclosures, as published (names and wording are the exchange's). {d.notes.deals} {d.notes.surveillance}</div>
        <div>Insider trades {d.insider_fetched_at ? `fetched ${fmtDate(d.insider_fetched_at)}` : "not fetched yet"}; press Refresh on this page to fetch them now.</div>
      </div>
    </Card>
  );
}
