import { useNavigate, useSearch } from "@tanstack/react-router";
import { StockPicker } from "@/components/StockPicker";
import { Card, EmptyState, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { useTabs } from "@/lib/tabs";
import { cn } from "@/lib/utils";
import { Checklist } from "./Checklist";
import { MarketScan } from "./MarketScan";
import { MyIndicators } from "./MyIndicators";
import { StockView } from "./StockView";

const TABS = [
  { key: "stock", label: "Stock" },
  { key: "scan", label: "Market scan" },
  { key: "checklist", label: "Checklist" },
  { key: "indicators", label: "My indicators" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

interface Search {
  id?: string;
  tab?: string;
  watchlist?: number;
}

export function Technicals() {
  const search = useSearch({ strict: false }) as Search;
  const navigate = useNavigate();
  const recent = useTabs();
  const id = search.id?.trim() || undefined;
  const tab: TabKey = TABS.some((t) => t.key === search.tab) ? (search.tab as TabKey) : id ? "stock" : "scan";
  const go = (next: Search) => navigate({ to: "/technicals", search: { ...search, ...next }, replace: true });
  const openStock = (sym: string) => go({ id: sym, tab: tab === "scan" || tab === "checklist" ? "stock" : tab });

  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Technicals"
        subtitle="Support and resistance, opening gaps, moving-average crossovers and breakouts, from end-of-day prices adjusted for splits and bonuses. A description of what the price has done, not a forecast."
        right={<StockPicker onPick={(h) => openStock(h.symbol || h.isin)} />}
      />
      <div role="tablist" aria-label="Technicals sections" className="flex gap-0.5 border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={t.key === tab} onClick={() => go({ tab: t.key })}
            className={cn("h-9 border-b-2 px-3 text-[12.5px] font-medium", t.key === tab ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink")}>
            {t.label}{t.key !== "scan" && t.key !== "checklist" && id ? <span className="ml-1 text-faint">· {id}</span> : null}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={TABS.find((t) => t.key === tab)?.label}>
        {tab === "scan" ? (
          <MarketScan watchlist={search.watchlist} onWatchlist={(w) => go({ watchlist: w })} />
        ) : tab === "checklist" ? (
          <Checklist watchlist={search.watchlist} onWatchlist={(w) => go({ watchlist: w })} />
        ) : tab === "indicators" ? (
          <MyIndicators id={id} />
        ) : id ? (
          <StockView key={id} id={id} />
        ) : (
          <Card>
            <EmptyState title="Choose a stock" action={recent.length ? (
              <div className="flex flex-wrap justify-center gap-1.5">
                {recent.slice(-8).map((r) => <Button key={r.isin} size="sm" onClick={() => openStock(r.symbol || r.isin)} title={r.name}>{r.symbol || r.isin}</Button>)}
              </div>
            ) : undefined}>
              Use the search box above{recent.length ? ", or open one of the companies you looked at recently" : ""}. The market scan tab lists today's gaps, breakouts, crosses and RSI extremes across NSE.
            </EmptyState>
          </Card>
        )}
      </div>
    </div>
  );
}
