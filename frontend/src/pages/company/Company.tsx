import { useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { LineChart, SearchX, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Change } from "@/components/Num";
import { PriceChart } from "@/components/PriceChart";
import { Card, EmptyState, ErrorState, PlannedState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Skeleton, SkeletonRows } from "@/components/ui/skeleton";
import { api, ApiError } from "@/lib/api";
import { fmtPrice } from "@/lib/format";
import { useLocalState } from "@/lib/hooks";
import { openTab } from "@/lib/tabs";
import type { Basis, CompanyHeader } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FilingsTab } from "./FilingsTab";
import { FinancialsTab } from "./FinancialsTab";
import { Header } from "./Header";
import { OverviewTab } from "./OverviewTab";
import { PeersTab } from "./PeersTab";
import { RatiosTab } from "./RatiosTab";
import { ScorecardTab } from "./ScorecardTab";
import { SegmentsTab } from "./SegmentsTab";
import { ShareholdingTab } from "./ShareholdingTab";
import { ValuationTab } from "./ValuationTab";

interface TabDef {
  key: string;
  label: string;
  phase?: number;
  coming?: string;
}

const TABS: TabDef[] = [
  { key: "overview", label: "Overview" },
  { key: "chart", label: "Chart" },
  { key: "financials", label: "Financials" },
  { key: "ratios", label: "Ratios" },
  { key: "peers", label: "Peers" },
  { key: "segments", label: "Segments" },
  { key: "shareholding", label: "Shareholding" },
  { key: "valuation", label: "Valuation" },
  { key: "scorecard", label: "Scorecard & red flags" },
  { key: "filings", label: "Filings & news" },
  { key: "notes", label: "Notes", phase: 5,
    coming: "Your investment thesis with dates, review reminders and an add-to-journal option." },
];

export function Company() {
  const params = useParams({ strict: false }) as { id?: string };
  const search = useSearch({ strict: false }) as { tab?: string };
  const navigate = useNavigate();
  const id = params.id ?? "";
  const tab = TABS.some((t) => t.key === search.tab) ? (search.tab as string) : "overview";
  const [basis, setBasis] = useState<Basis | undefined>(undefined);
  const watchRef = useRef<HTMLDivElement>(null);
  // The price graph can be shown above every tab or hidden; the choice is remembered.
  const [showGraph, setShowGraph] = useLocalState("ml.company.graph", true);

  const head = useQuery({
    queryKey: ["company", id],
    queryFn: () => api<CompanyHeader>(`/api/company/${encodeURIComponent(id)}`),
    enabled: id.length > 0,
  });
  const h = head.data;

  useEffect(() => setBasis(undefined), [id]);
  useEffect(() => {
    if (h) openTab({ isin: h.isin, symbol: h.nse_symbol ?? h.bse_symbol ?? h.bse_code ?? h.isin, name: h.name });
  }, [h]);

  const setTab = (key: string) => navigate({ to: "/company/$id", params: { id }, search: { tab: key }, replace: true });

  // 1-9 switch tabs; W opens the watchlist menu.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      if (/^[1-9]$/.test(e.key)) {
        const t = TABS[Number(e.key) - 1];
        if (t) {
          e.preventDefault();
          navigate({ to: "/company/$id", params: { id }, search: { tab: t.key }, replace: true });
        }
      } else if (e.key.toLowerCase() === "h") {
        e.preventDefault();
        setShowGraph(!showGraph);
      } else if (e.key.toLowerCase() === "w") {
        const btn = watchRef.current?.querySelector("button");
        if (btn) {
          e.preventDefault();
          btn.focus();
          btn.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, cancelable: true, button: 0, pointerType: "mouse" }));
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [id, navigate, showGraph, setShowGraph]);

  if (head.isLoading) {
    return (
      <div className="space-y-3 p-4">
        <div className="rounded-xl border border-line bg-surface p-4">
          <Skeleton className="h-6 w-72" />
          <Skeleton className="mt-3 h-9 w-56" />
          <Skeleton className="mt-3 h-4 w-full" />
        </div>
        <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={10} /></div>
      </div>
    );
  }
  if (head.error || !h) {
    const notFound = head.error instanceof ApiError && head.error.status === 404;
    return (
      <div className="p-4">
        <div className="rounded-xl border border-line bg-surface">
          {notFound || !id ? (
            <EmptyState icon={<SearchX className="size-5" />} title={id ? `No company matches “${id}”` : "No company selected"}>
              Use an NSE symbol (for example RELIANCE), a BSE scrip code or an ISIN. Press <kbd className="num rounded border border-line-strong bg-surface-2 px-1">⌘K</kbd> to
              search by name, symbol, ISIN or brand.
            </EmptyState>
          ) : (
            <ErrorState error={head.error} retry={() => head.refetch()} />
          )}
        </div>
      </div>
    );
  }

  const symbol = h.nse_symbol ?? h.bse_symbol ?? h.bse_code ?? h.isin;
  const active = TABS.find((t) => t.key === tab) ?? TABS[0];

  return (
    <div className="min-w-0">
      <div className="px-4 pt-4">
        <Header head={h} watchRef={watchRef} />
      </div>

      <div className="no-print sticky top-0 z-30 mt-3 border-b border-line bg-bg px-4">
        <div className="flex items-center gap-3">
          <div role="tablist" aria-label="Company sections" className="flex min-w-0 flex-1 gap-0.5 overflow-x-auto">
            {TABS.map((t, i) => (
              <button
                key={t.key}
                role="tab"
                type="button"
                aria-selected={t.key === tab}
                title={`${t.label}${t.phase ? ` (arrives in Phase ${t.phase})` : ""}${i < 9 ? ` · press ${i + 1}` : ""}`}
                onClick={() => setTab(t.key)}
                className={cn(
                  "flex h-9 shrink-0 items-center gap-1.5 border-b-2 px-2.5 text-[12.5px] font-medium transition-colors",
                  t.key === tab ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink",
                )}
              >
                {t.label}
                {t.phase ? <span className="rounded bg-surface-3 px-1 text-[9.5px] font-semibold text-faint">P{t.phase}</span> : null}
              </button>
            ))}
          </div>
          <Button
            variant={showGraph ? "soft" : "outline"}
            aria-pressed={showGraph}
            disabled={tab === "chart"}
            onClick={() => setShowGraph(!showGraph)}
            title={tab === "chart" ? "The Chart tab always shows the full chart" : `${showGraph ? "Hide" : "Show"} the price graph above this page (H)`}
            className="shrink-0"
          >
            <LineChart />
            {showGraph ? "Hide graph" : "Show graph"}
          </Button>
          <div className="hidden shrink-0 items-center gap-2 text-[12px] md:flex" aria-hidden>
            <span className="font-semibold text-ink">{symbol}</span>
            <span className="num text-ink">{fmtPrice(h.price.v)}</span>
            <Change v={h.change_pct?.v} />
          </div>
        </div>
      </div>

      <div className="p-4" role="tabpanel" aria-label={active.label}>
        {showGraph && tab !== "chart" ? (
          <Card
            className="mb-3"
            title="Price, last 12 months"
            right={
              <>
                <Button variant="ghost" onClick={() => setTab("chart")}>Open full chart</Button>
                <Button variant="ghost" size="icon" aria-label="Hide graph" title="Hide the graph (H)" onClick={() => setShowGraph(false)}><X /></Button>
              </>
            }
          >
            <PriceChart key={h.isin} id={h.isin} isin={h.isin} minimal />
          </Card>
        ) : null}
        {tab === "overview" ? <OverviewTab head={h} onOpenTab={setTab} /> : null}
        {tab === "chart" ? (
          <Card bodyClassName="p-3">
            <PriceChart key={h.isin} id={h.isin} isin={h.isin} />
          </Card>
        ) : null}
        {tab === "financials" ? <FinancialsTab head={h} basis={basis} onBasis={setBasis} /> : null}
        {tab === "ratios" ? <RatiosTab head={h} basis={basis} onBasis={setBasis} /> : null}
        {tab === "peers" ? <PeersTab head={h} /> : null}
        {tab === "segments" ? <SegmentsTab head={h} basis={basis} onBasis={setBasis} /> : null}
        {tab === "shareholding" ? <ShareholdingTab head={h} /> : null}
        {tab === "valuation" ? <ValuationTab head={h} /> : null}
        {tab === "scorecard" ? <ScorecardTab head={h} onOpenTab={setTab} /> : null}
        {tab === "filings" ? <FilingsTab head={h} /> : null}
        {active.phase ? (
          <div className="rounded-xl border border-dashed border-line-strong bg-surface">
            <PlannedState title={active.label} phase={active.phase}>
              <p>{active.coming}</p>
              <p className="mt-2 text-faint">Nothing is shown here until it works with real data.</p>
            </PlannedState>
          </div>
        ) : null}
      </div>
    </div>
  );
}
