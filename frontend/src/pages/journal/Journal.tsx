import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { BookOpen, ImageIcon, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { type Column, DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, del } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, fmtPct, isNum } from "@/lib/format";
import type { JournalEntry, JournalStats } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Money, Stat } from "@/pages/portfolio/shared";
import { ConfirmDialog } from "@/pages/screener/shared";
import { JournalDialog } from "./JournalDialog";

const R = (v: number | null | undefined) => (isNum(v) ? <span className={cn("num", v > 0 ? "text-up" : v < 0 ? "text-down" : "")}>{v > 0 ? "+" : v < 0 ? "−" : ""}{fmtNumber(Math.abs(v), 2)}R</span> : <span className="text-faint">{DASH}</span>);

export function Journal() {
  const qc = useQueryClient();
  const [status, setStatus] = useState<"all" | "planned" | "open" | "closed">("all");
  const [editing, setEditing] = useState<JournalEntry | null>(null);
  const [creating, setCreating] = useState(false);
  const [doomed, setDoomed] = useState<JournalEntry | null>(null);
  const q = useQuery({ queryKey: ["journal"], queryFn: () => api<{ entries: JournalEntry[]; stats: JournalStats }>("/api/journal") });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/journal/${id}`), onSuccess: () => { setDoomed(null); void qc.invalidateQueries({ queryKey: ["journal"] }); } });
  const entries = (q.data?.entries ?? []).filter((e) => status === "all" || e.status === status);
  const s = q.data?.stats;
  const cols: Column<JournalEntry>[] = [
    { key: "entry_date", header: "Entry", unit: "text", width: 100, pinned: true, cell: (e) => <span className="num">{fmtDate(e.entry_date)}</span> },
    { key: "symbol", header: "Security", unit: "text", width: 130, cell: (e) => e.isin
      ? <Link to="/company/$id" params={{ id: e.isin }} search={{}} className="font-medium text-accent hover:underline">{e.symbol}</Link>
      : <span className="font-medium text-ink">{e.symbol ?? DASH}</span> },
    { key: "direction", header: "Side", unit: "text", width: 64, cell: (e) => <Badge tone={e.direction === "long" ? "up" : "down"}>{e.direction === "long" ? "Long" : "Short"}</Badge> },
    { key: "setup", header: "Setup", unit: "text", width: 150 },
    { key: "entry_price", header: "Entry", width: 90, value: (e) => (e.entry_price ? Number(e.entry_price) : null) },
    { key: "stop", header: "Stop", width: 84, value: (e) => (e.stop ? Number(e.stop) : null) },
    { key: "target", header: "Target", width: 84, value: (e) => (e.target ? Number(e.target) : null) },
    { key: "exit_price", header: "Exit", width: 84, value: (e) => (e.exit_price ? Number(e.exit_price) : null) },
    { key: "r_multiple", header: "R", width: 76, tip: "Result in units of the risk planned: (exit − entry) / (entry − stop) for a long.", cell: (e) => R(e.r_multiple) },
    { key: "pnl", header: "P&L", width: 100, cell: (e) => <Money v={e.pnl} signed colored reason={e.status !== "closed" ? "Not closed yet." : "Needs a quantity."} /> },
    { key: "return_pct", header: "Return", width: 76, cell: (e) => (isNum(e.return_pct) ? <span className={cn("num", e.return_pct > 0 ? "text-up" : "text-down")}>{fmtPct(e.return_pct, 1, true)}</span> : <span className="text-faint">{DASH}</span>) },
    { key: "days_held", header: "Days", width: 60, unit: "days" },
    { key: "status", header: "Status", unit: "text", width: 80, cell: (e) => <Badge tone={e.status === "closed" ? "neutral" : e.status === "open" ? "accent" : "outline"}>{e.status}</Badge> },
    { key: "grade", header: "Plan", unit: "text", width: 52 },
    { key: "screenshot", header: "", unit: "text", width: 34, sortable: false, cell: (e) => (e.screenshot ? <ImageIcon className="size-3.5 text-faint" aria-label="Has a screenshot" /> : null) },
    { key: "del", header: "", unit: "text", width: 36, sortable: false, cell: (e) => (
      <button type="button" aria-label="Delete entry" title="Delete" onClick={(ev) => { ev.stopPropagation(); setDoomed(e); }} className="rounded p-1 text-faint hover:bg-down-soft hover:text-down"><Trash2 className="size-3.5" /></button>) },
  ];
  return (
    <div className="space-y-3 p-4">
      <PageHeader title="Journal" subtitle="Plan each trade, record how it went, and see which setups work for you. Private to this Mac."
        right={<Button variant="primary" onClick={() => setCreating(true)}><Plus /> New entry</Button>} />
      {q.isLoading ? <SkeletonRows rows={8} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <>
          {s ? (
            <div className="flex flex-wrap gap-2">
              <Stat label="Closed trades" hint={`${s.open} open · ${s.planned} planned`}>{s.closed}</Stat>
              <Stat label="Win rate" tip="Closed trades with a profit / all closed trades." hint={s.closed ? `${s.wins} won, ${s.losses} lost` : undefined}>{isNum(s.win_rate) ? fmtPct(s.win_rate * 100, 0) : DASH}</Stat>
              <Stat label="Average R" tip="Mean R-multiple of closed trades that had a stop: what an average trade earned in units of risk (expectancy)."
                hint={s.without_stop ? `${s.without_stop} closed without a stop` : undefined}>{R(s.avg_r)}</Stat>
              <Stat label="Profit factor" tip="Sum of winning P&L / sum of losing P&L.">{isNum(s.profit_factor) ? fmtNumber(s.profit_factor, 2) : DASH}</Stat>
              <Stat label="Total P&L" hint={isNum(s.avg_win) ? `Avg win ₹${fmtNumber(s.avg_win, 0)} · avg loss ₹${fmtNumber(Math.abs(s.avg_loss ?? 0), 0)}` : undefined}><Money v={s.total_pnl} signed colored /></Stat>
              <Stat label="Best setup" tip="Highest average R among setups with closed trades.">{s.best_setup ?? DASH}</Stat>
              <Stat label="Worst setup">{s.worst_setup ?? DASH}</Stat>
            </div>
          ) : null}
          {s && s.setups.length ? (
            <Card title="By setup" bodyClassName="p-0">
              <table className="w-full text-[12.5px]">
                <thead className="bg-surface-2 text-left text-[11px] uppercase tracking-wide text-muted">
                  <tr><th className="px-3 py-1">Setup</th><th className="px-3 py-1 text-right">Trades</th><th className="px-3 py-1 text-right">Win rate</th><th className="px-3 py-1 text-right">Average R</th><th className="px-3 py-1 text-right">P&L</th></tr>
                </thead>
                <tbody>
                  {s.setups.map((x) => (
                    <tr key={x.setup} className="border-t border-line/70">
                      <td className="px-3 py-1 text-ink">{x.setup}{x.trades < 5 ? <Tip content="Fewer than five trades: too few to judge."><span className="ml-1.5 cursor-help text-[11px] text-faint">small sample</span></Tip> : null}</td>
                      <td className="num px-3 py-1 text-right">{x.trades}</td>
                      <td className="num px-3 py-1 text-right">{fmtPct(x.win_rate * 100, 0)}</td>
                      <td className="px-3 py-1 text-right">{R(x.avg_r)}</td>
                      <td className="px-3 py-1 text-right"><Money v={x.pnl} signed colored /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          ) : null}
          <div className="flex items-center justify-between">
            <Segmented label="Show" value={status} onChange={setStatus}
              options={[{ value: "all", label: "All" }, { value: "planned", label: "Planned" }, { value: "open", label: "Open" }, { value: "closed", label: "Closed" }]} />
          </div>
          {q.data!.entries.length === 0 ? (
            <div className="rounded-xl border border-dashed border-line-strong bg-surface">
              <EmptyState icon={<BookOpen className="size-5" />} title="Start your journal"
                action={<Button variant="primary" onClick={() => setCreating(true)}><Plus /> New entry</Button>}>
                Write down the setup and thesis before you enter, with the entry, stop and target. Close it with the exit and a review.
                Win rate, average R and the best and worst setups build up from your closed trades.
              </EmptyState>
            </div>
          ) : (
            <DataTable columns={cols} rows={entries} rowKey={(e) => String(e.id)} onRowOpen={setEditing} height={Math.min(560, 64 + entries.length * 30)}
              footer="Double-click (or select and press Enter) to open an entry." emptyText="No entries with this status." />
          )}
        </>
      )}
      <JournalDialog open={creating || Boolean(editing)} onOpenChange={(v) => { if (!v) { setCreating(false); setEditing(null); } }}
        editing={editing} setups={s?.setups_known ?? []} />
      <ConfirmDialog open={Boolean(doomed)} onOpenChange={(v) => { if (!v) setDoomed(null); }} title="Delete this journal entry?" confirmLabel="Delete"
        busy={remove.isPending} onConfirm={() => doomed && remove.mutate(doomed.id)}>
        {doomed?.symbol ?? "This entry"}{doomed?.setup ? ` (${doomed.setup})` : ""} and its screenshot are removed. This cannot be undone.
      </ConfirmDialog>
    </div>
  );
}
