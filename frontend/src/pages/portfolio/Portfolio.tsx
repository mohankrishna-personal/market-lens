import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { Briefcase, Download, FileUp, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { ShareMenu } from "@/components/ShareMenu";
import { EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { api, del, download, patch, post } from "@/lib/api";
import { fmtDate, fmtMoney } from "@/lib/format";
import { portfolioSpec } from "@/lib/share/specs";
import type { Portfolio as PortfolioT, PortfolioSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/pages/screener/shared";
import { CapitalGainsTab } from "./CapitalGains";
import { DiagnosticsTab } from "./Diagnostics";
import { HoldingsTab } from "./Holdings";
import { ImportDialog } from "./ImportDialog";
import { PerformanceTab } from "./Performance";
import { PersonalExportDialog } from "./shared";
import { TradeDialog } from "./TradeDialog";
import { ImportsTab, TransactionsTab } from "./Transactions";

const TABS = [
  { key: "holdings", label: "Holdings" },
  { key: "transactions", label: "Transactions" },
  { key: "performance", label: "Performance" },
  { key: "diagnostics", label: "Diagnostics" },
  { key: "tax", label: "Capital gains" },
  { key: "imports", label: "Imports" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

export interface PortfolioSearch {
  id?: number;
  tab?: string;
}

export function Portfolio() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as PortfolioSearch;
  const list = useQuery({ queryKey: ["portfolios"], queryFn: () => api<{ portfolios: PortfolioT[]; benchmarks: string[] }>("/api/portfolios") });
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [doomed, setDoomed] = useState<PortfolioT | null>(null);
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const all = list.data?.portfolios ?? [];
  const selected = all.find((p) => p.id === search.id) ?? all[0] ?? null;
  const pid = selected?.id ?? null;
  const tab: TabKey = TABS.some((t) => t.key === search.tab) ? (search.tab as TabKey) : "holdings";
  const go = (id: number | undefined, t?: string) => void navigate({ to: "/portfolio", search: { id, tab: t } });

  const summary = useQuery({
    queryKey: ["portfolio", pid, "summary"], enabled: pid !== null,
    queryFn: () => api<PortfolioSummary>(`/api/portfolios/${pid}/summary`),
  });
  const changed = () => {
    setError(null);
    void qc.invalidateQueries({ queryKey: ["portfolios"] });
    void qc.invalidateQueries({ queryKey: ["portfolio"] });
  };
  const failed = (e: unknown) => setError(e instanceof Error ? e.message : "That change could not be saved.");
  const create = useMutation({ mutationFn: (name: string) => post<PortfolioT>("/api/portfolios", { name }),
    onSuccess: (p) => { setNewName(""); changed(); go(p.id); }, onError: failed });
  const update = useMutation({ mutationFn: (body: Partial<PortfolioT>) => patch<PortfolioT>(`/api/portfolios/${pid}`, body),
    onSuccess: () => { setRenaming(null); changed(); }, onError: failed });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/portfolios/${id}`),
    onSuccess: () => { setDoomed(null); changed(); go(undefined); }, onError: failed });
  const navs = useMutation({ mutationFn: () => post(`/api/portfolios/${pid}/refresh-navs`), onSuccess: changed, onError: failed });
  const hasFunds = (summary.data?.holdings ?? []).some((h) => h.isin.startsWith("INF") && h.price_source === "AMFI NAV")
    || (summary.data?.holdings ?? []).some((h) => h.isin.startsWith("INF") && h.price === null);

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[232px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="border-b border-line p-2.5">
          <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-faint">Portfolios</div>
          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); if (newName.trim()) create.mutate(newName.trim()); }}>
            <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New portfolio" maxLength={60} className="h-7" aria-label="New portfolio name" />
            <Button type="submit" size="icon" variant="primary" aria-label="Create portfolio" title="Create portfolio" disabled={!newName.trim() || create.isPending}><Plus /></Button>
          </form>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
          {list.isLoading ? <SkeletonRows rows={3} /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : (
            <ul className="space-y-0.5">
              {all.map((p) => (
                <li key={p.id}>
                  <button type="button" onClick={() => go(p.id, tab)}
                    className={cn("flex h-8 w-full items-center justify-between gap-2 rounded-md px-2 text-left text-[12.5px]", p.id === pid ? "bg-accent-soft font-semibold text-accent" : "text-ink hover:bg-surface-2")}>
                    <span className="truncate">{p.name}</span><span className="num text-[11px] font-normal text-faint">{p.securities}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="border-t border-line bg-surface-2 p-2.5 text-[11px] leading-snug text-faint">
          Kept on this Mac only. Market Lens never places orders and never asks for a broker password.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-y-auto p-3">
        {!selected ? (
          list.isLoading ? <SkeletonRows rows={8} /> : (
            <div className="rounded-xl border border-dashed border-line-strong bg-surface">
              <EmptyState icon={<Briefcase className="size-5" />} title="Create your first portfolio">
                Name it in the box on the left. Then add trades by hand, or import a Zerodha, Groww or Upstox tradebook, a contract note,
                a CAS statement or any CSV/Excel file. You can keep several portfolios (for example long-term and trading).
              </EmptyState>
            </div>
          )
        ) : (
          <>
            <div className="flex flex-wrap items-end justify-between gap-2">
              <div className="min-w-0">
                {renaming !== null ? (
                  <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); if (renaming.trim()) update.mutate({ name: renaming.trim() }); }}>
                    <Input autoFocus value={renaming} maxLength={60} onChange={(e) => setRenaming(e.target.value)} className="h-8 w-[260px]" aria-label="Portfolio name"
                      onKeyDown={(e) => { if (e.key === "Escape") setRenaming(null); }} />
                    <Button type="submit" variant="primary">Save</Button>
                  </form>
                ) : (
                  <h1 className="flex items-center gap-2 text-[18px] font-semibold tracking-tight text-ink">
                    {selected.name}
                    <button type="button" aria-label="Rename portfolio" title="Rename" onClick={() => setRenaming(selected.name)} className="rounded p-0.5 text-faint hover:text-ink"><Pencil className="size-3.5" /></button>
                    <button type="button" aria-label="Delete portfolio" title="Delete" onClick={() => setDoomed(selected)} className="rounded p-0.5 text-faint hover:text-down"><Trash2 className="size-3.5" /></button>
                  </h1>
                )}
                <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted">
                  <span>{selected.txns} transactions · {selected.securities} securities{summary.data?.as_of ? ` · end-of-day data, ${fmtDate(summary.data.as_of)}` : ""}</span>
                  <label className="flex items-center gap-1.5">Benchmark
                    <Select value={selected.benchmark} onChange={(e) => update.mutate({ benchmark: e.target.value })} className="h-6 text-[12px]" aria-label="Benchmark">
                      {(list.data?.benchmarks ?? []).map((b) => <option key={b} value={b}>{b}</option>)}
                    </Select>
                  </label>
                  <label className="flex items-center gap-1.5" title="Apply splits, bonuses and dividends from the exchange's corporate-action records">
                    <Switch checked={selected.auto_actions} onCheckedChange={(v) => update.mutate({ auto_actions: v })} label="Apply corporate actions" />
                    Splits, bonuses, dividends from exchange records
                  </label>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Button variant="primary" onClick={() => setAdding(true)}><Plus /> Add trade</Button>
                <Button onClick={() => setImporting(true)}><FileUp /> Import</Button>
                {hasFunds ? <Button onClick={() => navs.mutate()} disabled={navs.isPending} title="Fetch AMFI's latest NAVs for the funds held"><RefreshCw className={cn(navs.isPending && "animate-spin")} /> NAVs</Button> : null}
                <Button onClick={() => setExporting(true)} disabled={!selected.txns} title="Holdings, transactions and capital gains as an Excel file"><Download /> Export</Button>
                <ShareMenu what="the holdings summary" personal="The picture" disabled={!summary.data?.holdings.length}
                  spec={() => portfolioSpec(summary.data as PortfolioSummary)}
                  filename={`${(selected.name || "portfolio").replace(/[^A-Za-z0-9]+/g, "_")}_holdings`} />
              </div>
            </div>
            {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
            <div role="tablist" aria-label="Portfolio sections" className="flex gap-0.5 border-b border-line">
              {TABS.map((t) => (
                <button key={t.key} role="tab" type="button" aria-selected={t.key === tab} onClick={() => go(pid ?? undefined, t.key)}
                  className={cn("h-9 border-b-2 px-3 text-[12.5px] font-medium", t.key === tab ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink")}>
                  {t.label}
                </button>
              ))}
            </div>
            <div role="tabpanel" aria-label={TABS.find((t) => t.key === tab)?.label}>
              {tab === "transactions" ? <TransactionsTab pid={selected.id} /> : tab === "imports" ? <ImportsTab pid={selected.id} />
                : tab === "diagnostics" ? <DiagnosticsTab pid={selected.id} /> : tab === "tax" ? <CapitalGainsTab pid={selected.id} />
                : summary.isLoading ? <SkeletonRows rows={10} /> : summary.error ? <ErrorState error={summary.error} retry={() => summary.refetch()} />
                : summary.data ? (tab === "performance" ? <PerformanceTab pid={selected.id} s={summary.data} /> : (
                  summary.data.holdings.length || summary.data.closed.length ? <HoldingsTab s={summary.data} /> : (
                    <div className="rounded-xl border border-dashed border-line-strong bg-surface">
                      <EmptyState icon={<Briefcase className="size-5" />} title="No trades yet"
                        action={<div className="flex gap-2"><Button variant="primary" onClick={() => setAdding(true)}><Plus /> Add trade</Button><Button onClick={() => setImporting(true)}><FileUp /> Import a file</Button></div>}>
                        Add a purchase by hand, or import your broker's tradebook. Total value appears as soon as there is a holding with a price
                        {summary.data.totals.value !== null ? ` (now ${fmtMoney(summary.data.totals.value)})` : ""}.
                      </EmptyState>
                    </div>
                  ))) : null}
            </div>
          </>
        )}
      </div>

      {pid !== null ? <TradeDialog open={adding} onOpenChange={setAdding} portfolioId={pid} /> : null}
      {pid !== null ? <ImportDialog open={importing} onOpenChange={setImporting} portfolioId={pid} /> : null}
      <PersonalExportDialog open={exporting} onOpenChange={setExporting} what="The Excel file"
        onConfirm={async () => {
          setExporting(false);
          try {
            await download(`/api/portfolios/${pid}/export.xlsx`, `${(selected?.name ?? "portfolio").replace(/[^A-Za-z0-9]+/g, "_")}.xlsx`);
          } catch (e) {
            failed(e);
          }
        }} />
      <ConfirmDialog open={Boolean(doomed)} onOpenChange={(v) => { if (!v) setDoomed(null); }} title={`Delete “${doomed?.name ?? ""}”?`}
        confirmLabel="Delete portfolio" busy={remove.isPending} onConfirm={() => doomed && remove.mutate(doomed.id)}>
        The portfolio and its {doomed?.txns ?? 0} transactions and import history are removed. Journal entries linked to it stay. A backup made before
        today still holds it. This cannot be undone here.
      </ConfirmDialog>
    </div>
  );
}
