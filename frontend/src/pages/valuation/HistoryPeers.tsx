import { Link } from "@tanstack/react-router";
import { ArrowUpRight } from "lucide-react";
import { Card } from "@/components/States";
import { DASH, fmtNumber, isNum } from "@/lib/format";
import type { ValuationBand, ValuationSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FormulaTip, Mos, rupees } from "./shared";

const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-right text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "num whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-right text-[12.5px]";

const multiple = (v: number | null | undefined) => (isNum(v) ? `${fmtNumber(v, Math.abs(v) >= 100 ? 0 : 1)}×` : DASH);

function ordinal(n: number): string {
  const r = Math.round(n);
  const tens = r % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : r % 10 === 1 ? "st" : r % 10 === 2 ? "nd" : r % 10 === 3 ? "rd" : "th";
  return `${r}${suffix}`;
}

function BandRow({ b }: { b: ValuationBand }) {
  const ok = isNum(b.current) && isNum(b.mean);
  return (
    <li className="py-2 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        <span className="text-[12.5px] font-semibold text-ink">
          <FormulaTip id={b.formula_id} extra="Compared with the same multiple at each month-end in the company's own history.">{b.title}</FormulaTip>
        </span>
        <span className="text-[12.5px] text-muted">
          now{" "}
          <span className="num font-semibold text-ink">
            {isNum(b.current) ? multiple(b.current) : <span className="dash" title={b.reason ?? "Not available for this company"}>{DASH}</span>}
          </span>
          {" "}against an average of{" "}
          <span className="num font-semibold text-ink">
            {isNum(b.mean) ? multiple(b.mean) : <span className="dash" title={b.reason ?? "Not enough history to form a band"}>{DASH}</span>}
          </span>
        </span>
      </div>
      <div className="mt-0.5 text-[11.5px] leading-snug text-muted">
        {ok && b.zone ? <>Today's {b.title} is <span className="font-medium text-ink">{b.zone}</span>. </> : null}
        {isNum(b.percentile) ? (
          <FormulaTip id="valuation_band">
            {ordinal(b.percentile)} percentile of its own history
          </FormulaTip>
        ) : null}
        {isNum(b.percentile) ? <span className="text-faint"> (at or above {fmtNumber(b.percentile, 0)}% of {b.count} month-end readings)</span> : null}
        {!ok || !b.zone ? <span className="text-faint">{b.reason ?? "Not enough history to place today's multiple in a band."}</span> : null}
      </div>
    </li>
  );
}

/** Where today's multiples sit against the company's own past and against its peers. The charts live on the company page. */
export function HistoryPeers({ summary }: { summary: ValuationSummary }) {
  const comps = summary.comparables;
  return (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
      <Card
        title="Against its own history"
        right={
          <Link to="/company/$id" params={{ id: summary.isin }} search={{ tab: "valuation" }} className="inline-flex items-center gap-0.5 text-accent hover:underline">
            Band charts on the company page <ArrowUpRight className="size-3.5" />
          </Link>
        }
      >
        {summary.bands.length ? (
          <ul className="divide-y divide-line">{summary.bands.map((b) => <BandRow key={b.key} b={b} />)}</ul>
        ) : (
          <div className="py-4 text-center text-[12px] text-muted">No valuation history could be built for this company yet.</div>
        )}
        <p className="mt-2 border-t border-line pt-2 text-[11px] leading-snug text-faint">{summary.band_note}</p>
      </Card>

      <Card title="Against comparable companies" right={comps.industry ? <span className="truncate">{comps.industry}</span> : null} bodyClassName="p-0">
        {comps.available && comps.rows?.length ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] border-separate border-spacing-0">
              <caption className="sr-only">Value per share implied by the peer median of each multiple</caption>
              <thead>
                <tr>
                  <th scope="col" className={cn(th, "text-left")}>Multiple</th>
                  <th scope="col" className={th} title="This company's own multiple today">Own</th>
                  <th scope="col" className={th} title="Median of the peers that have this multiple">Peer median</th>
                  <th scope="col" className={th}>Peers</th>
                  <th scope="col" className={th} title="Value per share if this company were priced at the peer median multiple">Implied value</th>
                  <th scope="col" className={th}><FormulaTip id="margin_of_safety">Margin of safety</FormulaTip></th>
                </tr>
              </thead>
              <tbody>
                {comps.rows.map((r) => (
                  <tr key={r.multiple} className="hover:bg-surface-2">
                    <th scope="row" className={cn(td, "text-left font-semibold text-ink")}>{r.multiple}</th>
                    <td className={td}>{isNum(r.own) ? multiple(r.own) : <span className="dash" title="Not available for this company">{DASH}</span>}</td>
                    <td className={td}>{multiple(r.peer_median)}</td>
                    <td className={td}>{r.peers}</td>
                    <td className={cn(td, "font-semibold text-ink")}>
                      {isNum(r.implied_value) ? rupees(r.implied_value) : <span className="dash" title={r.reason ?? "Not available"}>{DASH}</span>}
                    </td>
                    <td className={td}><Mos v={r.margin_of_safety} reason={r.reason} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="px-4 py-6 text-center text-[12px] text-muted">{comps.reason ?? "No comparable companies are available."}</div>
        )}
        {comps.note ? <p className="border-t border-line px-3.5 py-2 text-[11px] leading-snug text-faint">{comps.note}</p> : null}
      </Card>
    </div>
  );
}
