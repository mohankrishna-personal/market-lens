import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowDownRight, ArrowUpRight, Database } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Change } from "@/components/Num";
import { Sparkline } from "@/components/Sparkline";
import { Card, EmptyState, ErrorState, FreshnessChip, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { DASH, fmtCrore, fmtDate, fmtNumber, fmtPct, fmtPrice, isNum } from "@/lib/format";
import { useLocalState, useMeta, useWatchlists } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { IndexCard, Movers, PulseOverview, ScreenRow, WatchlistTable } from "@/lib/types";
import { MoodScale } from "@/pages/pulse/MoodWidgets";
import { cn } from "@/lib/utils";

const BROAD = ["Nifty 50", "Sensex", "Nifty Next 50", "Nifty 100", "Nifty 200", "Nifty 500", "Nifty Bank", "Nifty Midcap 150", "NIFTY Midcap 100",
  "Nifty Smallcap 250", "NIFTY Smallcap 100", "Nifty Microcap 250", "India VIX", "USD/INR", "Brent crude (USD)"];
const RANGES = [
  { value: "21", label: "1M" }, { value: "63", label: "3M" }, { value: "126", label: "6M" }, { value: "252", label: "1Y" },
];
type Horizon = "change_pct" | "ret_1w" | "ret_1m" | "ret_3m";
const HORIZONS: { value: Horizon; label: string }[] = [
  { value: "change_pct", label: "1D" }, { value: "ret_1w", label: "1W" }, { value: "ret_1m", label: "1M" }, { value: "ret_3m", label: "3M" },
];

function IndexTile({ ix, rangeLabel }: { ix: IndexCard; rangeLabel: string }) {
  const first = ix.spark[0];
  const rangeReturn = first ? (ix.close / first - 1) * 100 : null;
  const delayed = ix.freshness === "delayed";
  const isVix = ix.name === "India VIX" || delayed;
  return (
    <Tip
      content={
        <div className="space-y-1">
          <div className="font-semibold">{ix.name}</div>
          <div className="text-muted">Close on {fmtDate(ix.date)}. Sparkline covers {fmtDate(ix.spark_from)} to {fmtDate(ix.date)}.</div>
          <div className="grid grid-cols-[1fr_auto] gap-x-4">
            <span className="text-muted">1 week</span><span className="num text-right">{fmtPct(ix.ret_1w, 2, true)}</span>
            <span className="text-muted">1 month</span><span className="num text-right">{fmtPct(ix.ret_1m, 2, true)}</span>
            <span className="text-muted">3 months</span><span className="num text-right">{fmtPct(ix.ret_3m, 2, true)}</span>
            {isVix ? null : (
              <>
                <span className="text-muted">P/E (as published by NSE)</span><span className="num text-right">{isNum(ix.pe) ? fmtNumber(ix.pe, 1) : DASH}</span>
                <span className="text-muted">P/B</span><span className="num text-right">{isNum(ix.pb) ? fmtNumber(ix.pb, 2) : DASH}</span>
                <span className="text-muted">Dividend yield</span><span className="num text-right">{fmtPct(ix.div_yield, 2)}</span>
              </>
            )}
          </div>
          <div className="text-faint">Source: {ix.source} ({delayed ? "delayed, not exchange-timed" : "end of day"}).</div>
        </div>
      }
    >
      <div className="rounded-xl border border-line bg-surface p-3 transition-colors hover:border-line-strong" tabIndex={0}>
        <div className="flex items-center justify-between gap-1.5 text-[11.5px] font-medium text-muted">
          <span className="truncate">{ix.name}</span>
          {delayed ? <span className="shrink-0 rounded bg-warn-soft px-1 text-[9.5px] font-semibold uppercase text-warn">Yahoo</span> : null}
        </div>
        <div className="mt-0.5 flex items-end justify-between gap-2">
          <div className="num text-[16px] font-semibold leading-tight text-ink">{fmtNumber(ix.close, 2)}</div>
          <Sparkline values={ix.spark} width={78} height={26} />
        </div>
        <div className="mt-1 flex items-center justify-between text-[11.5px]">
          <Change v={ix.change_pct} />
          <span className="text-faint">
            {rangeLabel} <span className="num text-muted">{fmtPct(rangeReturn, 1, true)}</span>
          </span>
        </div>
      </div>
    </Tip>
  );
}

function MoverTable({ rows, extra, extraLabel, extraTip }: {
  rows: ScreenRow[]; extra?: (r: ScreenRow) => ReactNode; extraLabel?: string; extraTip?: string;
}) {
  const navigate = useNavigate();
  if (!rows.length) return <div className="px-3 py-6 text-center text-[12px] text-muted">No stocks meet this condition in the latest session.</div>;
  return (
    <table className="w-full text-[12.5px]">
      <thead>
        <tr className="text-[10.5px] uppercase tracking-wide text-faint">
          <th className="px-3 py-1.5 text-left font-semibold">Stock</th>
          <th className="px-2 py-1.5 text-right font-semibold">Price</th>
          <th className="px-2 py-1.5 text-right font-semibold">Change</th>
          {extra ? <th className="px-3 py-1.5 text-right font-semibold" title={extraTip}>{extraLabel}</th> : null}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.isin} className="cursor-pointer border-t border-line/70 hover:bg-surface-2" onClick={() => navigate({ to: "/company/$id", params: { id: r.isin } })}>
            <td className="max-w-0 px-3 py-1.5">
              <div className="truncate"><span className="font-semibold text-ink">{r.symbol}</span> <span className="text-faint">{r.name}</span></div>
            </td>
            <td className="num px-2 py-1.5 text-right">{fmtPrice(r.price as number)}</td>
            <td className="px-2 py-1.5 text-right"><Change v={r.change_pct as number} /></td>
            {extra ? <td className="num px-3 py-1.5 text-right text-muted">{extra(r)}</td> : null}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Market Mood and yesterday's institutional flows, with a way into Market Pulse. */
function PulseStrip() {
  const q = useQuery({ queryKey: ["pulse-overview"], queryFn: () => api<PulseOverview>("/api/pulse/overview"), staleTime: 60_000 });
  const o = q.data;
  if (!o) return null;
  const fii = o.fii_dii?.FII;
  const dii = o.fii_dii?.DII;
  return (
    <Link to="/pulse" className="grid grid-cols-1 items-center gap-3 rounded-lg border border-line px-3 py-2 hover:bg-surface-2 md:grid-cols-[minmax(0,1fr)_auto]">
      {o.mood ? <MoodScale score={o.mood.score} zone={o.mood.zone} compact /> : <span className="text-[12px] text-muted">Market Mood needs its history: see Market Pulse.</span>}
      <span className="text-right text-[11.5px] text-muted">
        {isNum(fii) || isNum(dii) ? (
          <>FII <span className={cn("num", isNum(fii) && fii < 0 ? "text-down" : "text-up")}>{isNum(fii) ? `${fii < 0 ? "−" : "+"}₹${fmtNumber(Math.abs(fii), 0)} cr` : DASH}</span>
            {" · "}DII <span className={cn("num", isNum(dii) && dii < 0 ? "text-down" : "text-up")}>{isNum(dii) ? `${dii < 0 ? "−" : "+"}₹${fmtNumber(Math.abs(dii), 0)} cr` : DASH}</span>
            <span className="block text-faint">net cash, {fmtDate(o.fii_dii_date)} · open Market Pulse</span></>
        ) : "Open Market Pulse"}
      </span>
    </Link>
  );
}

/** Advance/decline as one segmented bar with the counts printed, so it never relies on colour alone. */
function BreadthBar({ adv, dec, flat }: { adv: number; dec: number; flat: number }) {
  const total = adv + dec + flat || 1;
  return (
    <div>
      <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full" role="img" aria-label={`${adv} advances, ${dec} declines, ${flat} unchanged`}>
        <div style={{ width: `${(adv / total) * 100}%`, background: "var(--up-fill)" }} />
        <div style={{ width: `${(flat / total) * 100}%`, background: "var(--border-strong)" }} />
        <div style={{ width: `${(dec / total) * 100}%`, background: "var(--down-fill)" }} />
      </div>
      <div className="mt-1.5 flex justify-between text-[11.5px]">
        <span className="text-up">▲ <span className="num">{adv.toLocaleString("en-IN")}</span> advances</span>
        <span className="text-muted"><span className="num">{flat.toLocaleString("en-IN")}</span> unchanged</span>
        <span className="text-down">▼ <span className="num">{dec.toLocaleString("en-IN")}</span> declines</span>
      </div>
    </div>
  );
}

function Stat({ label, value, tip }: { label: string; value: ReactNode; tip: string }) {
  return (
    <Tip content={tip}>
      <div className="rounded-lg bg-surface-2 px-3 py-2" tabIndex={0}>
        <div className="text-[11px] text-muted">{label}</div>
        <div className="num mt-0.5 text-[15px] font-semibold text-ink">{value}</div>
      </div>
    </Tip>
  );
}

/** Sector indices ranked by return. Bar length and the printed value carry the number; colour only marks the sign. */
function SectorBoard({ rows, horizon }: { rows: IndexCard[]; horizon: Horizon }) {
  const data = rows.map((r) => ({ name: r.name.replace(/^Nifty /i, ""), v: r[horizon] })).filter((d) => isNum(d.v)).sort((a, b) => (b.v as number) - (a.v as number));
  const max = Math.max(1, ...data.map((d) => Math.abs(d.v as number)));
  if (!data.length) return <div className="py-6 text-center text-[12px] text-muted">Not enough index history loaded for this period yet.</div>;
  return (
    <div className="space-y-1">
      {data.map((d) => {
        const v = d.v as number;
        const w = (Math.abs(v) / max) * 50;
        return (
          <div key={d.name} className="grid grid-cols-[132px_1fr_64px] items-center gap-2 text-[12px]" title={`Nifty ${d.name}: ${fmtPct(v, 2, true)}`}>
            <span className="truncate text-muted">{d.name}</span>
            <div className="relative h-3.5">
              <div className="absolute inset-y-0 left-1/2 w-px bg-line-strong" />
              <div
                className="absolute inset-y-0.5 rounded-sm"
                style={v >= 0 ? { left: "50%", width: `${w}%`, background: "var(--up-fill)" } : { right: "50%", width: `${w}%`, background: "var(--down-fill)" }}
              />
            </div>
            <span className="text-right"><Change v={v} decimals={2} /></span>
          </div>
        );
      })}
    </div>
  );
}

export function Dashboard() {
  useSettings();
  const meta = useMeta();
  const [range, setRange] = useLocalState("ml.dash.range", "63");
  const [horizon, setHorizon] = useLocalState<Horizon>("ml.dash.horizon", "change_pct");
  const [moverTab, setMoverTab] = useState<"gainers" | "losers" | "volume" | "delivery" | "highs">("gainers");
  const indices = useQuery({
    queryKey: ["indices", range],
    queryFn: () => api<{ as_of: string | null; indices: IndexCard[] }>(`/api/indices${qs({ days: range })}`),
    placeholderData: (prev) => prev,
  });
  const movers = useQuery({ queryKey: ["movers"], queryFn: () => api<Movers>("/api/market/movers") });
  const lists = useWatchlists();
  const firstList = lists.data?.watchlists[0];
  const watch = useQuery({
    queryKey: ["watchlist-table", firstList?.id],
    queryFn: () => api<WatchlistTable>(`/api/watchlists/${firstList!.id}/table`),
    enabled: Boolean(firstList),
  });

  const all = indices.data?.indices ?? [];
  const broad = BROAD.map((n) => all.find((i) => i.name === n)).filter(Boolean) as IndexCard[];
  const sectors = all.filter((i) => !BROAD.includes(i.name));
  const rangeLabel = RANGES.find((r) => r.value === range)?.label ?? "";
  const m = meta.data;
  const noData = m && !m.as_of;
  const b = movers.data?.breadth;

  if (noData) {
    return (
      <div className="p-4">
        <PageHeader title="Dashboard" />
        <div className="rounded-xl border border-line bg-surface">
          <EmptyState
            icon={<Database className="size-5" />}
            title="No market data loaded yet"
            action={<Button asChild variant="primary"><Link to="/data">Open Data Management</Link></Button>}
          >
            Market Lens downloads official end-of-day files from NSE and BSE. The first update starts by itself a few seconds after
            launch; you can watch it, or start it yourself, in Data Management.
          </EmptyState>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Dashboard"
        subtitle={<span className="flex items-center gap-2">{m ? <FreshnessChip label="end-of-day" date={fmtDate(m.as_of)} /> : null} Indian equities at the last close. No live prices are shown.</span>}
        right={<Segmented label="Sparkline range" value={range} onChange={setRange} options={RANGES} />}
      />

      {indices.isError ? <ErrorState error={indices.error} retry={() => indices.refetch()} /> : null}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(190px,1fr))] gap-2.5">
        {indices.isLoading
          ? Array.from({ length: 15 }, (_, i) => <Skeleton key={i} className="h-[86px] rounded-xl" />)
          : broad.map((ix) => <IndexTile key={ix.name} ix={ix} rangeLabel={rangeLabel} />)}
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.15fr_1fr]">
        <Card
          title="Market breadth"
          right={<span>{movers.data?.as_of ? `as of ${fmtDate(movers.data.as_of)}` : ""}</span>}
        >
          {movers.isLoading ? <SkeletonRows rows={4} className="p-0" /> : movers.isError ? <ErrorState error={movers.error} retry={() => movers.refetch()} /> : b ? (
            <div className="space-y-3">
              <BreadthBar adv={b.advances} dec={b.declines} flat={b.unchanged} />
              <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                <Stat label="Above 50-day average" value={fmtPct(b.above_50dma_pct, 0)} tip="Share of Nifty 500 stocks whose close is above their 50-day simple moving average." />
                <Stat label="Above 200-day average" value={fmtPct(b.above_200dma_pct, 0)} tip={isNum(b.above_200dma_pct) ? "Share of Nifty 500 stocks whose close is above their 200-day simple moving average." : "Appears once 200 sessions of prices are loaded."} />
                <Stat label="At or near 52-week high" value={isNum(b.highs_52w) ? b.highs_52w.toLocaleString("en-IN") : DASH} tip={isNum(b.highs_52w) ? "Ordinary shares closing within 0.5% of their 52-week high." : "Appears once a full year of prices is loaded."} />
                <Stat label="At or near 52-week low" value={isNum(b.lows_52w) ? b.lows_52w.toLocaleString("en-IN") : DASH} tip={isNum(b.lows_52w) ? "Ordinary shares closing within 0.5% of their 52-week low." : "Appears once a full year of prices is loaded."} />
              </div>
              {movers.data?.notes.map((n) => <div key={n} className="text-[11.5px] text-faint">{n}</div>)}
              <PulseStrip />
            </div>
          ) : null}
        </Card>

        <Card title="Sector indices" right={<Segmented label="Period" value={horizon} onChange={setHorizon} options={HORIZONS} />}>
          {indices.isLoading ? <SkeletonRows rows={8} className="p-0" /> : <SectorBoard rows={sectors} horizon={horizon} />}
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-3 xl:grid-cols-[1.5fr_1fr]">
        <Card
          title="Movers"
          bodyClassName="p-0"
          right={
            <Segmented
              label="Mover list"
              value={moverTab}
              onChange={setMoverTab}
              options={[
                { value: "gainers", label: "Gainers" }, { value: "losers", label: "Losers" }, { value: "volume", label: "Volume" },
                { value: "delivery", label: "Delivery" }, { value: "highs", label: "52w highs" },
              ]}
            />
          }
        >
          {movers.isLoading ? <SkeletonRows rows={10} /> : movers.isError ? <ErrorState error={movers.error} retry={() => movers.refetch()} /> : movers.data ? (
            <>
              {moverTab === "gainers" ? <MoverTable rows={movers.data.gainers} extraLabel="Mkt cap" extra={(r) => fmtCrore(r.market_cap as number)} /> : null}
              {moverTab === "losers" ? <MoverTable rows={movers.data.losers} extraLabel="Mkt cap" extra={(r) => fmtCrore(r.market_cap as number)} /> : null}
              {moverTab === "volume" ? (
                <MoverTable rows={movers.data.volume_shockers} extraLabel="Volume ×" extraTip="Latest volume divided by its average over the previous 20 sessions"
                  extra={(r) => `${fmtNumber(r.volume_ratio as number, 1)}×`} />
              ) : null}
              {moverTab === "delivery" ? (
                <MoverTable rows={movers.data.delivery_shockers} extraLabel="Delivery (1M avg)" extraTip="Delivery % in the latest session, with its 21-session average in brackets"
                  extra={(r) => `${fmtPct(r.delivery_pct as number, 0)} (${fmtPct(r.delivery_1m as number, 0)})`} />
              ) : null}
              {moverTab === "highs" ? (
                movers.data.near_highs.length || isNum(b?.highs_52w) ? (
                  <MoverTable rows={movers.data.near_highs} extraLabel="From high" extraTip="Percent below the 52-week high" extra={(r) => fmtPct(r.from_52w_high as number, 1)} />
                ) : <div className="px-3 py-6 text-center text-[12px] text-muted">Appears once a full year of prices is loaded.</div>
              ) : null}
              <div className="border-t border-line px-3 py-1.5 text-[11px] text-faint">{movers.data.universe}.</div>
            </>
          ) : null}
        </Card>

        <div className="space-y-3">
          <Card
            title={firstList ? `Watchlist: ${firstList.name}` : "Watchlist"}
            bodyClassName="p-0"
            right={<Link to="/watchlists" className="text-accent hover:underline">Open</Link>}
          >
            {lists.isLoading || watch.isLoading ? <SkeletonRows rows={5} /> : !firstList ? (
              <EmptyState className="py-8" title="No watchlist yet">Open any company and press the Watchlist button, or create a list on the Watchlists page.</EmptyState>
            ) : watch.data && watch.data.rows.length ? (
              <table className="w-full text-[12.5px]">
                <tbody>
                  {watch.data.rows.slice(0, 10).map((r) => (
                    <tr key={r.isin} className="border-t border-line/70 first:border-t-0 hover:bg-surface-2">
                      <td className="max-w-0 px-3 py-1.5">
                        <Link to="/company/$id" params={{ id: r.isin }} className="block truncate">
                          <span className="font-semibold text-ink">{r.symbol}</span> <span className="text-faint">{r.name}</span>
                        </Link>
                      </td>
                      <td className="num px-2 py-1.5 text-right">{fmtPrice(r.price as number)}</td>
                      <td className="px-3 py-1.5 text-right"><Change v={r.change_pct as number} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <EmptyState className="py-8" title="This watchlist is empty">Add companies from their pages or from the Watchlists page.</EmptyState>}
          </Card>

          <Card title="Data on this Mac" right={<Link to="/data" className="text-accent hover:underline">Manage</Link>}>
            {m ? (
              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12.5px]">
                <span className="text-muted">Securities tracked</span><span className="num text-right">{m.securities.toLocaleString("en-IN")}</span>
                <span className="text-muted">Trading days loaded</span><span className="num text-right">{m.trading_days.toLocaleString("en-IN")}</span>
                <span className="text-muted">History from</span><span className="num text-right">{fmtDate(m.first_bar)}</span>
                <span className="text-muted">Companies with statements</span><span className="num text-right">{m.companies_with_fundamentals.toLocaleString("en-IN")}</span>
                <span className="text-muted">Consensus estimates</span><span className="text-right text-faint">switched off</span>
                {m.behind_days > 0 ? (
                  <span className="col-span-2 mt-1 flex items-center gap-1 rounded bg-warn-soft px-2 py-1 text-[11.5px] text-warn">
                    <ArrowDownRight className="size-3.5" /> Latest expected trading day is {fmtDate(m.expected_latest)}; an update is due.
                  </span>
                ) : (
                  <span className="col-span-2 mt-1 flex items-center gap-1 text-[11.5px] text-faint"><ArrowUpRight className="size-3.5" /> Up to date with the latest published session.</span>
                )}
              </div>
            ) : <SkeletonRows rows={4} className="p-0" />}
          </Card>
        </div>
      </div>
      <div className={cn("pb-2 text-[11px] text-faint")}>
        Index values, P/E, P/B and yield are as published by NSE at the close. Tiles marked Yahoo (Sensex, USD/INR, Brent) come from Yahoo Finance and are delayed.
        Movers and breadth are computed by Market Lens from exchange end-of-day files.
      </div>
    </div>
  );
}
