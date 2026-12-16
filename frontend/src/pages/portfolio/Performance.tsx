import { useQuery } from "@tanstack/react-query";
import { Card, ErrorState } from "@/components/States";
import { TimeChart } from "@/components/TimeChart";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { fmtMoney, fmtMoneyShort, fmtRate, isNum } from "@/lib/format";
import type { PerformancePayload, PortfolioSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Pct, Stat } from "./shared";

export function PerformanceTab({ pid, s }: { pid: number; s: PortfolioSummary }) {
  const q = useQuery({ queryKey: ["portfolio", pid, "performance"], queryFn: () => api<PerformancePayload>(`/api/portfolios/${pid}/performance`) });
  if (q.isLoading) return <SkeletonRows rows={8} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const p = q.data!;
  const bench = s.portfolio.benchmark;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Stat label="XIRR (money-weighted)" tip="Yearly return on your money, counting when each rupee went in and came out."><Pct v={s.totals.xirr} rate /></Stat>
        <Stat label="Time-weighted CAGR" tip="Growth of the investments, ignoring the timing of money added or taken out. Annualised for a year or more."
          hint={isNum(p.twr.total) ? `${fmtRate(p.twr.total, 1)} over ${p.twr.days} days` : undefined}>
          <Pct v={p.twr.annualised} rate reason={s.totals.twr_reason} />
        </Stat>
        <Stat label={`${bench}, same money`} tip={s.benchmark.note} hint={isNum(s.benchmark.xirr) ? `XIRR ${fmtRate(s.benchmark.xirr, 1)}` : s.benchmark.reason}>
          {isNum(s.benchmark.value) ? fmtMoney(s.benchmark.value) : "—"}
        </Stat>
        <Stat label="Difference in XIRR" tip="Your XIRR minus the benchmark's, on the same purchase and sale dates and amounts.">
          <Pct v={isNum(s.totals.xirr) && isNum(s.benchmark.xirr) ? s.totals.xirr - s.benchmark.xirr : null} rate />
        </Stat>
      </div>
      <Card title="Value over time" right={<span>End-of-day closes; mutual funds at the latest NAV known on each day</span>}>
        <TimeChart rows={p.series} height={260} ariaLabel="Portfolio value, money put in and the benchmark bought with the same money"
          fmt={(v) => fmtMoney(v)} axisFmt={(v) => fmtMoneyShort(v)}
          series={[{ key: "value", name: "Portfolio value", slot: 1 }, { key: "net_invested", name: "Money put in (net)", slot: 3 },
            { key: "benchmark", name: `${bench} with the same money`, slot: 2 }]} />
        <p className="mt-2 text-[11.5px] text-faint">{s.benchmark.note}</p>
      </Card>
      <Card title="Growth of ₹100 (time-weighted)">
        <TimeChart rows={p.unit_value} height={200} ariaLabel="Growth of 100 rupees, time-weighted" fmt={(v) => v.toFixed(1)}
          series={[{ key: "value", name: "Value of ₹100", slot: 1 }]} refLines={[{ y: 100 }]} />
      </Card>
      {p.yearly.length ? (
        <Card title="Calendar-year returns (time-weighted)" bodyClassName="p-0">
          <table className="w-full text-[12.5px]">
            <tbody>
              {p.yearly.map((y) => (
                <tr key={y.year} className="border-t border-line/70 first:border-t-0">
                  <td className="px-3.5 py-1.5 text-ink">{y.year}{y.partial ? <span className="ml-1.5 text-[11px] text-faint">part of the year</span> : null}</td>
                  <td className={cn("num px-3.5 py-1.5 text-right")}><Pct v={y.return} rate /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      ) : null}
    </div>
  );
}
