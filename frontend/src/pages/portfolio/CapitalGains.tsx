import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { fmtDate, fmtMoney, fmtPct, fmtQty } from "@/lib/format";
import type { TaxPayload, TaxYear } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ASSET_SHORT, Money, Stat, TERM_LABEL } from "./shared";

function YearSummary({ y }: { y: TaxYear }) {
  const row = (label: string, v: number, opts: { signed?: boolean; strong?: boolean; tip?: string } = {}) => (
    <tr className="border-t border-line/70 first:border-t-0">
      <td className="px-3 py-1 text-muted">{opts.tip ? <Tip content={opts.tip}><span className="cursor-help">{label}</span></Tip> : label}</td>
      <td className={cn("num px-3 py-1 text-right", opts.strong ? "font-semibold text-ink" : "text-ink")}><Money v={v} signed={opts.signed} colored={opts.signed} paise /></td>
    </tr>
  );
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <table className="w-full rounded-md border border-line text-[12.5px]">
        <tbody>
          {row("Short-term gains", y.short_term_gains)}
          {row("Short-term losses", -y.short_term_losses, { signed: true })}
          {row("Long-term gains", y.long_term_gains)}
          {row("Long-term losses", -y.long_term_losses, { signed: true })}
          {row("Long-term exemption used", -y.exemption_used, { signed: true, tip: `Limit for ${y.fy}: ${fmtMoney(y.exemption_limit)}` })}
          {y.grandfathering_benefit > 0 ? row("Grandfathering (31 Jan 2018) step-up", y.grandfathering_benefit, { tip: "How much lower the gains are because shares bought before 1 Feb 2018 use their 31 Jan 2018 price." }) : null}
          {row("Taxable short-term", y.taxable_short_term, { strong: true })}
          {row("Taxable long-term", y.taxable_long_term, { strong: true })}
        </tbody>
      </table>
      <div className="space-y-2">
        <table className="w-full rounded-md border border-line text-[12.5px]">
          <tbody>
            {y.tax_lines.map((l) => (
              <tr key={`${l.kind}${l.rate}`} className="border-t border-line/70 first:border-t-0">
                <td className="px-3 py-1 text-muted">{l.kind} at {l.rate}% on {fmtMoney(l.taxable)}</td>
                <td className="num px-3 py-1 text-right text-ink">{fmtMoney(l.tax, { paise: true })}</td>
              </tr>
            ))}
            <tr className="border-t border-line/70"><td className="px-3 py-1 text-muted">Health and education cess</td><td className="num px-3 py-1 text-right">{fmtMoney(y.cess, { paise: true })}</td></tr>
            <tr className="border-t border-line"><td className="px-3 py-1 font-semibold text-ink">Estimated tax</td><td className="num px-3 py-1 text-right font-semibold text-ink">{fmtMoney(y.tax_estimate, { paise: true })}</td></tr>
          </tbody>
        </table>
        <div className="space-y-0.5 text-[12px] text-muted">
          {y.loss_carried_forward_short > 0 || y.loss_carried_forward_long > 0 ? (
            <div>Losses left to carry forward (if the return is filed on time): short-term {fmtMoney(y.loss_carried_forward_short)}, long-term {fmtMoney(y.loss_carried_forward_long)}.</div>
          ) : null}
          {y.intraday_result !== 0 ? <div>Intraday (speculative business income, slab rate, not included above): <Money v={y.intraday_result} signed colored /></div> : null}
          {y.other_fund_gains !== 0 ? <div>Other funds (not included above): <Money v={y.other_fund_gains} signed colored /></div> : null}
          {y.unpriced_sales ? <div className="text-warn">{y.unpriced_sales} sale{y.unpriced_sales === 1 ? " has" : "s have"} no recorded purchase price: not included.</div> : null}
        </div>
      </div>
    </div>
  );
}

export function CapitalGainsTab({ pid }: { pid: number }) {
  const q = useQuery({ queryKey: ["portfolio", pid, "tax"], queryFn: () => api<TaxPayload>(`/api/portfolios/${pid}/tax`) });
  const [fy, setFy] = useState<string | null>(null);
  useEffect(() => { if (q.data && !fy) setFy(q.data.years[0]?.fy ?? null); }, [q.data, fy]);
  if (q.isLoading) return <SkeletonRows rows={10} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const t = q.data!;
  const year = t.years.find((y) => y.fy === fy) ?? t.years[0];
  return (
    <div className="space-y-3">
      {t.confirm_rates ? (
        <div className="flex gap-2 rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-[12.5px] text-ink" role="status">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />
          <span>The rates are the latest Budget's (short-term 20%, long-term 12.5% above ₹1.25 lakh a year, from 23 Jul 2024; earlier periods at their own rates).
            Please confirm them in <Link to="/settings" className="text-accent hover:underline">Settings → Capital-gains rates</Link>. This is an estimate, not tax advice.</span>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Stat label={`Exemption left, ${t.exemption.fy}`} tip="The yearly long-term exemption less the long-term gains already realised this year (after losses).">
          {fmtMoney(t.exemption.left)}
        </Stat>
        <Stat label="Unrealised short-term" tip="Gain or loss if every short-term lot were sold at the latest close (shares and equity funds)."><Money v={t.unrealised.short} signed colored /></Stat>
        <Stat label="Unrealised long-term" tip="The same for long-term lots, with grandfathering applied."><Money v={t.unrealised.long} signed colored /></Stat>
        <Stat label="Turning long-term in 60 days">{t.turning_long_term.length} lot{t.turning_long_term.length === 1 ? "" : "s"}</Stat>
      </div>

      {t.years.length ? (
        <Card title="Realised gains by financial year" right={
          <Segmented label="Financial year" value={year?.fy ?? ""} onChange={setFy} options={t.years.map((y) => ({ value: y.fy, label: y.fy }))} />}>
          {year ? (
            <div className="space-y-3">
              <YearSummary y={year} />
              <div className="max-h-[360px] overflow-auto rounded-md border border-line">
                <table className="w-full text-[12px]">
                  <thead className="sticky top-0 bg-surface-2 text-left text-[11px] uppercase tracking-wide text-muted">
                    <tr><th className="px-2 py-1">Security</th><th className="px-2 py-1">Bought</th><th className="px-2 py-1">Sold</th><th className="px-2 py-1 text-right">Qty</th>
                      <th className="px-2 py-1 text-right">Sale value</th><th className="px-2 py-1 text-right">Cost for tax</th><th className="px-2 py-1 text-right">Gain</th><th className="px-2 py-1">Term</th></tr>
                  </thead>
                  <tbody>
                    {year.matches.map((m, i) => (
                      <tr key={i} className="border-t border-line/70">
                        <td className="px-2 py-0.5"><span className="font-medium text-ink">{m.symbol}</span>{m.asset !== "equity" ? <span className="ml-1 text-faint">{ASSET_SHORT[m.asset]}</span> : null}
                          {m.lot_origin === "bonus" ? <Badge tone="outline" className="ml-1">bonus</Badge> : null}</td>
                        <td className="num px-2 py-0.5">{fmtDate(m.buy_date)}</td>
                        <td className="num px-2 py-0.5">{fmtDate(m.sell_date)}</td>
                        <td className="num px-2 py-0.5 text-right">{fmtQty(m.qty)}</td>
                        <td className="num px-2 py-0.5 text-right">{fmtMoney(m.sale_value)}</td>
                        <td className="num px-2 py-0.5 text-right">
                          {m.grandfathered ? <Tip content={`Actual cost ${fmtMoney(m.cost)}; 31 Jan 2018 value ${fmtMoney(m.fmv)}: the higher of the cost and the lower of that value and the sale value.`}>
                            <span className="cursor-help underline decoration-dotted">{fmtMoney(m.cost_for_tax)}</span></Tip> : <Money v={m.cost_for_tax} reason={m.note} />}
                        </td>
                        <td className="num px-2 py-0.5 text-right"><Money v={m.gain} signed colored reason={m.note} paise /></td>
                        <td className="px-2 py-0.5"><Tip content={m.note ?? `${m.days ?? "—"} days held`}><span className={cn("cursor-help", m.term === "unmatched" && "text-warn")}>{TERM_LABEL[m.term]}</span></Tip></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : null}
        </Card>
      ) : <Card title="Realised gains"><EmptyState title="Nothing sold yet">Sales appear here by financial year, matched to purchases first in, first out.</EmptyState></Card>}

      <Card title="Open lots" right={<span>First in, first out: the oldest lot is sold first</span>} bodyClassName="p-0">
        <div className="max-h-[360px] overflow-auto">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-surface-2 text-left text-[11px] uppercase tracking-wide text-muted">
              <tr><th className="px-2 py-1">Security</th><th className="px-2 py-1">Acquired</th><th className="px-2 py-1 text-right">Qty</th><th className="px-2 py-1 text-right">Cost for tax</th>
                <th className="px-2 py-1 text-right">Value</th><th className="px-2 py-1 text-right">Gain if sold</th><th className="px-2 py-1">Term today</th><th className="px-2 py-1">Long term from</th></tr>
            </thead>
            <tbody>
              {t.open_lots.map((l, i) => (
                <tr key={i} className={cn("border-t border-line/70", t.turning_long_term.includes(l) && "bg-accent-soft/40")}>
                  <td className="px-2 py-0.5"><span className="font-medium text-ink">{l.symbol}</span>{l.origin !== "buy" ? <Badge tone="outline" className="ml-1">{l.origin}</Badge> : null}</td>
                  <td className="num px-2 py-0.5">{fmtDate(l.acquired)}</td>
                  <td className="num px-2 py-0.5 text-right">{fmtQty(l.qty)}</td>
                  <td className="num px-2 py-0.5 text-right"><Money v={l.cost_for_tax} reason="Purchase price not recorded." /></td>
                  <td className="num px-2 py-0.5 text-right"><Money v={l.value} /></td>
                  <td className="num px-2 py-0.5 text-right"><Money v={l.gain} signed colored /></td>
                  <td className="px-2 py-0.5">{TERM_LABEL[l.term]}</td>
                  <td className="num px-2 py-0.5">{l.term === "long" ? "" : fmtDate(l.long_term_from)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <ul className="list-disc space-y-0.5 pl-5 text-[11.5px] text-faint">
        {t.notes.map((n) => <li key={n}>{n}</li>)}
        <li>Rates used: {t.rules.periods.map((p) => `${p.label}: ${p.stcg_rate}% / ${p.ltcg_rate}%`).join("; ")}; cess {fmtPct(t.rules.cess_pct, 0)}.</li>
      </ul>
    </div>
  );
}
