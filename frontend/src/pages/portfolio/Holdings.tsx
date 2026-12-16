import { Link } from "@tanstack/react-router";
import { AlertTriangle, Info } from "lucide-react";
import { Card } from "@/components/States";
import { type Column, DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Tip } from "@/components/ui/tooltip";
import { fmtDate, fmtMoney, fmtPct, fmtQty, fmtRate, isNum } from "@/lib/format";
import type { Holding, PortfolioSummary } from "@/lib/types";
import { ASSET_SHORT, Missing, Money, Pct, Stat } from "./shared";

function SymbolCell({ h }: { h: Holding }) {
  const isFund = h.isin.startsWith("INF") && h.symbol === h.name;
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      {!isFund ? (
        <Link to="/company/$id" params={{ id: h.isin }} search={{}} className="truncate font-medium text-accent hover:underline">{h.symbol}</Link>
      ) : <span className="truncate font-medium text-ink" title={h.name}>{h.name}</span>}
      {h.asset !== "equity" ? <Badge tone="outline" className="shrink-0">{ASSET_SHORT[h.asset]}</Badge> : null}
      {h.cost_unknown ? <Tip content="The purchase price of some of these shares is not recorded (for example a holding brought in from a demat CAS). Enter it on the Transactions tab to see gains."><Badge tone="warn" className="shrink-0">cost?</Badge></Tip> : null}
    </span>
  );
}

const XIRR_TIP = "Yearly return on the money put into this holding, allowing for when each rupee went in and came out (purchases with charges, sales after charges, dividends, today's value). Excel's XIRR convention.";

export function holdingColumns(): Column<Holding>[] {
  return [
    { key: "symbol", header: "Holding", unit: "text", width: 210, pinned: true, cell: (h) => <SymbolCell h={h} /> },
    { key: "qty", header: "Qty", width: 82, cell: (h) => <span className="num">{fmtQty(h.qty)}</span> },
    { key: "avg_cost", header: "Avg cost", width: 100, tip: "Cost per share of the shares still held, charges included; bonus shares count at nil cost.",
      cell: (h) => <Money v={h.avg_cost} paise reason={h.cost_unknown ? "Purchase price not recorded." : null} /> },
    { key: "price", header: "Price", width: 100, cell: (h) => isNum(h.price)
      ? <Tip content={`${h.price_source ?? "Close"} of ${fmtDate(h.price_date)} (end of day)`}><span className="num">{fmtMoney(h.price, { paise: true })}</span></Tip>
      : <Missing reason={h.reason} /> },
    { key: "value", header: "Value", width: 112, cell: (h) => <Money v={h.value} reason={h.reason} /> },
    { key: "weight", header: "Weight", width: 76, tip: "Share of the portfolio's value.", cell: (h) => isNum(h.weight) ? <span className="num">{fmtPct(h.weight, 1)}</span> : <Missing /> },
    { key: "unrealised", header: "Unrealised", width: 112, cell: (h) => <Money v={h.unrealised} signed colored reason={h.cost_unknown ? "Purchase price not recorded." : h.reason} /> },
    { key: "unrealised_pct", header: "Unrl. %", width: 80, cell: (h) => <Pct v={h.unrealised_pct} /> },
    { key: "day_change", header: "Day", width: 96, tip: "Change since the previous close, on today's share count.", cell: (h) => <Money v={h.day_change} signed colored /> },
    { key: "realised", header: "Realised", width: 104, tip: "Gains and losses on shares already sold, after all charges, first in first out.",
      cell: (h) => <Money v={h.realised} signed colored reason="Nothing sold yet." /> },
    { key: "dividends", header: "Dividends", width: 100, cell: (h) => isNum(h.dividends) ? (
      <Tip content={h.dividends_estimated ? "Includes dividends estimated from the exchange's records (shares held before the ex-date x declared amount, gross before TDS). Record the amount credited to replace an estimate." : "Recorded by you."}>
        <span className="num">{fmtMoney(h.dividends)}{h.dividends_estimated ? <sup className="ml-0.5 text-faint">est</sup> : null}</span>
      </Tip>) : <Missing reason="No dividend recorded or found." /> },
    { key: "xirr", header: "XIRR", width: 80, tip: XIRR_TIP, cell: (h) => <Pct v={h.xirr} rate reason="Left out: a purchase price is missing, the security has no current price, or sales have no recorded purchase." /> },
    { key: "contribution_pct", header: "Contrib.", width: 80, tip: "This holding's share of the portfolio's total profit (realised + unrealised + dividends).",
      cell: (h) => <Pct v={h.contribution_pct} colored={false} /> },
    { key: "qty_long_term", header: "Long term", width: 118, tip: "Shares held more than twelve months (24 for other funds) and, for the rest, the date the first of them turns long term.",
      value: (h) => h.qty_long_term, cell: (h) => (
        <span className="num text-[12px]">
          {fmtQty(h.qty_long_term)}<span className="text-faint"> / {fmtQty(h.qty)}</span>
          {h.next_long_term ? <span className="ml-1 text-faint">· {fmtDate(h.next_long_term, false)}</span> : null}
        </span>) },
  ];
}

export function HoldingsTab({ s }: { s: PortfolioSummary }) {
  const t = s.totals;
  const cols = holdingColumns();
  const closedCols: Column<Holding>[] = [
    cols[0],
    { key: "realised", header: "Realised", width: 120, cell: (h) => <Money v={h.realised} signed colored /> },
    { key: "dividends", header: "Dividends", width: 110, cell: (h) => <Money v={h.dividends} /> },
    { key: "total_pnl", header: "Total", width: 120, cell: (h) => <Money v={h.total_pnl} signed colored /> },
    { key: "xirr", header: "XIRR", width: 90, tip: XIRR_TIP, cell: (h) => <Pct v={h.xirr} rate /> },
    { key: "last_sale", header: "Last sale", width: 110, value: (h) => h.last_sale ?? null, cell: (h) => <span className="num">{fmtDate(h.last_sale)}</span> },
  ];
  const bench = s.benchmark;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <Stat label="Value" hint={t.value_incomplete ? "Some holdings have no price yet" : s.as_of ? `End of day, ${fmtDate(s.as_of)}` : undefined}>
          <Money v={t.value} />
        </Stat>
        <Stat label="Invested" tip="Cost of the shares still held, charges included."
          hint={isNum(t.value_cost_unknown) ? `Excludes ${fmtMoney(t.value_cost_unknown)} of holdings whose cost is not recorded` : t.since ? `Since ${fmtDate(t.since)}` : undefined}>
          <Money v={t.invested} />
        </Stat>
        <Stat label="Unrealised" hint={isNum(t.unrealised_pct) ? fmtPct(t.unrealised_pct, 2, true) : undefined}><Money v={t.unrealised} signed colored /></Stat>
        <Stat label="Day" hint={isNum(t.day_change_pct) ? fmtPct(t.day_change_pct, 2, true) : undefined}><Money v={t.day_change} signed colored /></Stat>
        <Stat label="Realised" tip="All sales, after charges."><Money v={t.realised} signed colored /></Stat>
        <Stat label="Dividends" tip="Recorded, or estimated from the exchange's records."><Money v={t.dividends} /></Stat>
        <Stat label="XIRR" tip={XIRR_TIP} hint={t.xirr_note ?? (s.excluded_from_xirr.length ? `${s.excluded_from_xirr.length} left out` : undefined)}>
          <Pct v={t.xirr} rate />
        </Stat>
        <Stat label="Time-weighted" tip="Growth of the investments themselves, ignoring when money was added or taken out (like a fund's NAV). Annualised only for a year or more."
          hint={isNum(t.twr_total) ? `${fmtRate(t.twr_total, 1)} in all` : undefined}>
          <Pct v={t.twr_cagr} rate reason={t.twr_reason} />
        </Stat>
        <Stat label={`Same money in ${bench.name}`} tip={bench.note} hint={isNum(bench.xirr) ? `XIRR ${fmtRate(bench.xirr, 1)}` : bench.reason}>
          <Money v={bench.value} reason={bench.reason} />
        </Stat>
      </div>

      {s.warnings.length || s.excluded_from_xirr.length || s.notes.length ? (
        <div className="space-y-1 rounded-lg border border-warn/40 bg-warn-soft px-3 py-2 text-[12px] text-ink" role="status">
          {s.warnings.map((w, i) => <div key={`w${i}`} className="flex gap-1.5"><AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-warn" />{w.text}</div>)}
          {s.excluded_from_xirr.length ? (
            <div className="flex gap-1.5"><Info className="mt-0.5 size-3.5 shrink-0 text-muted" />
              Left out of XIRR: {s.excluded_from_xirr.map((x) => `${x.symbol} (${x.reason})`).join(", ")}.</div>
          ) : null}
          {s.notes.map((n, i) => <div key={`n${i}`} className="flex gap-1.5"><Info className="mt-0.5 size-3.5 shrink-0 text-muted" />{n}</div>)}
        </div>
      ) : null}

      <DataTable columns={cols} rows={s.holdings} rowKey={(h) => h.isin} height={Math.min(560, 64 + s.holdings.length * 30)}
        initialSort={{ key: "value", desc: true }} emptyText="No holdings. Add a trade or import a file."
        footer={<>{s.sources.prices} {s.sources.actions}</>} />

      {s.closed.length ? (
        <Card title={`Sold positions · ${s.closed.length}`} bodyClassName="p-0">
          <DataTable columns={closedCols} rows={s.closed} rowKey={(h) => h.isin} height={Math.min(320, 64 + s.closed.length * 30)}
            initialSort={{ key: "last_sale", desc: true }} className="rounded-none border-0" />
        </Card>
      ) : null}

      {s.corporate_actions.length ? (
        <Card title="Splits and bonuses applied" right={<span>From NSE's corporate-action records</span>}>
          <ul className="space-y-0.5 text-[12px] text-muted">
            {s.corporate_actions.map((a, i) => (
              <li key={i}><span className="font-medium text-ink">{a.symbol}</span> · {fmtDate(a.date)} · {a.note || a.kind}: {fmtQty(a.held_before)} → {fmtQty(a.held_after)} shares</li>
            ))}
          </ul>
        </Card>
      ) : null}
      <p className="text-[11px] text-faint">{s.sources.dividends}</p>
    </div>
  );
}
