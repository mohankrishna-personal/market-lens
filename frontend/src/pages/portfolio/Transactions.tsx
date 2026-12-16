import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2, Undo2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { type Column, DataTable } from "@/components/DataTable";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, del, post } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtMoney } from "@/lib/format";
import type { PortfolioImport, PortfolioTxn } from "@/lib/types";
import { ConfirmDialog } from "@/pages/screener/shared";
import { TradeDialog } from "./TradeDialog";
import { KIND_LABELS, SOURCE_LABELS } from "./shared";

export function TransactionsTab({ pid }: { pid: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["portfolio", pid, "txns"], queryFn: () => api<{ transactions: PortfolioTxn[] }>(`/api/portfolios/${pid}/transactions`) });
  const [filter, setFilter] = useState("");
  const [editing, setEditing] = useState<PortfolioTxn | null>(null);
  const [doomed, setDoomed] = useState<PortfolioTxn | null>(null);
  const remove = useMutation({
    mutationFn: (id: number) => post(`/api/portfolios/${pid}/transactions/delete`, { ids: [id] }),
    onSuccess: () => { setDoomed(null); void qc.invalidateQueries({ queryKey: ["portfolio"] }); void qc.invalidateQueries({ queryKey: ["portfolios"] }); },
  });
  const rows = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const all = q.data?.transactions ?? [];
    return f ? all.filter((t) => `${t.symbol} ${t.name ?? ""} ${t.isin} ${t.kind} ${t.note ?? ""}`.toLowerCase().includes(f)) : all;
  }, [q.data, filter]);
  if (q.isLoading) return <SkeletonRows rows={8} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const cols: Column<PortfolioTxn>[] = [
    { key: "trade_date", header: "Date", unit: "text", width: 104, pinned: true, cell: (t) => <span className="num">{fmtDate(t.trade_date)}</span> },
    { key: "kind", header: "Kind", unit: "text", width: 120, cell: (t) => <Badge tone={t.kind === "buy" ? "up" : t.kind === "sell" ? "down" : "neutral"}>{KIND_LABELS[t.kind]}</Badge> },
    { key: "symbol", header: "Security", unit: "text", width: 240, cell: (t) => (
      <span title={`${t.name ?? ""} · ${t.asset_label}`}><span className="font-medium text-ink">{t.symbol}</span> <span className="text-muted">{t.name !== t.symbol ? t.name : ""}</span>
        {t.asset !== "equity" ? <Badge tone="outline" className="ml-1">{t.asset === "equity_fund" ? "equity fund" : "other fund"}</Badge> : null}</span>) },
    { key: "quantity", header: "Qty", width: 86, value: (t) => Number(t.quantity), cell: (t) => <span className="num">{t.kind === "dividend" ? "" : t.kind === "split" ? `×${t.quantity}` : t.quantity}</span> },
    { key: "price", header: "Price", width: 104, value: (t) => (t.price === null ? null : Number(t.price)), cell: (t) => t.price === null
      ? <Tip content="Not recorded: gains on these shares show — until you enter it."><span className="cursor-help text-warn">unknown</span></Tip>
      : <span className="num">{t.kind === "dividend" ? fmtMoney(Number(t.price), { paise: true }) : `₹${t.price}`}</span> },
    { key: "charges", header: "Charges", width: 92, value: (t) => Number(t.charges), cell: (t) => <Tip content={`STT ₹${t.stt} of these.`}><span className="num">{fmtMoney(Number(t.charges), { paise: true })}</span></Tip> },
    { key: "amount", header: "Amount", width: 112, value: (t) => (t.price === null ? null : Number(t.price) * (t.kind === "dividend" ? 1 : Number(t.quantity))),
      cell: (t) => (t.price === null || t.kind === "split" ? <span className="text-faint">—</span> : <span className="num">{fmtMoney(Number(t.price) * (t.kind === "dividend" ? 1 : Number(t.quantity)))}</span>) },
    { key: "source", header: "Source", unit: "text", width: 150, cell: (t) => <span className="text-muted" title={t.source_ref ? `Reference ${t.source_ref}` : undefined}>{SOURCE_LABELS[t.source] ?? t.source}</span> },
    { key: "note", header: "Note", unit: "text", width: 180 },
    { key: "actions", header: "", unit: "text", width: 70, sortable: false, cell: (t) => (
      <span className="flex gap-0.5">
        <button type="button" aria-label="Edit" title="Edit" onClick={() => setEditing(t)} className="rounded p-1 text-faint hover:bg-surface-3 hover:text-ink"><Pencil className="size-3.5" /></button>
        <button type="button" aria-label="Delete" title="Delete" onClick={() => setDoomed(t)} className="rounded p-1 text-faint hover:bg-down-soft hover:text-down"><Trash2 className="size-3.5" /></button>
      </span>) },
  ];
  return (
    <div className="space-y-2">
      <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by security, kind or note" className="h-7 max-w-[320px]" aria-label="Filter transactions" />
      <DataTable columns={cols} rows={rows} rowKey={(t) => String(t.id)} height={Math.min(620, 64 + rows.length * 30)} onRowOpen={setEditing}
        emptyText="No transactions yet." footer="Every edit and deletion keeps the earlier version in the revision log. Double-click a row to edit it." />
      <TradeDialog open={Boolean(editing)} onOpenChange={(v) => { if (!v) setEditing(null); }} portfolioId={pid} editing={editing} />
      <ConfirmDialog open={Boolean(doomed)} onOpenChange={(v) => { if (!v) setDoomed(null); }} title="Delete this transaction?"
        confirmLabel="Delete" busy={remove.isPending} onConfirm={() => doomed && remove.mutate(doomed.id)}>
        {doomed ? `${KIND_LABELS[doomed.kind]} of ${doomed.symbol} on ${fmtDate(doomed.trade_date)}. The deleted row is kept in the revision log.` : null}
      </ConfirmDialog>
    </div>
  );
}

export function ImportsTab({ pid }: { pid: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["portfolio", pid, "imports"], queryFn: () => api<{ imports: PortfolioImport[] }>(`/api/portfolios/${pid}/imports`) });
  const [openId, setOpenId] = useState<number | null>(null);
  const [undoing, setUndoing] = useState<PortfolioImport | null>(null);
  const rejects = useQuery({
    queryKey: ["portfolio", pid, "rejects", openId], enabled: openId !== null,
    queryFn: () => api<{ rejects: { id: number; row_no: number | null; raw: Record<string, unknown>; reason: string }[] }>(`/api/portfolios/${pid}/imports/${openId}/rejects`),
  });
  const undo = useMutation({
    mutationFn: (id: number) => del(`/api/portfolios/${pid}/imports/${id}`),
    onSuccess: () => { setUndoing(null); void qc.invalidateQueries({ queryKey: ["portfolio"] }); void qc.invalidateQueries({ queryKey: ["portfolios"] }); },
  });
  if (q.isLoading) return <SkeletonRows rows={4} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const list = q.data!.imports;
  if (!list.length) return <EmptyState title="No imports yet">Use Import to bring in a tradebook, a contract note or a CAS statement.</EmptyState>;
  return (
    <div className="space-y-2">
      {list.map((i) => (
        <Card key={i.id} title={<>{SOURCE_LABELS[`import:${i.kind}`] ?? i.kind} · <span className="font-normal text-muted">{i.filename}</span></>}
          right={<>
            <span>{fmtDateTime(i.created_at)}</span>
            {i.rows_rejected ? <Button onClick={() => setOpenId(openId === i.id ? null : i.id)}>{openId === i.id ? "Hide" : "Show"} {i.rows_rejected} refused</Button> : null}
            <Button variant="danger" onClick={() => setUndoing(i)} disabled={!i.rows_present}><Undo2 /> Undo</Button>
          </>}>
          <div className="text-[12.5px] text-muted">{i.rows_added} added · {i.rows_duplicate} already there · {i.rows_rejected} refused · {i.rows_present} still in the portfolio</div>
          {openId === i.id ? (
            <ul className="mt-2 max-h-56 space-y-1 overflow-auto text-[12px]">
              {(rejects.data?.rejects ?? []).map((r) => (
                <li key={r.id} className="rounded bg-surface-2 px-2 py-1">
                  <div className="text-ink">{r.row_no ? `Row ${r.row_no}: ` : ""}{r.reason}</div>
                  <div className="truncate text-faint">{Object.entries(r.raw).map(([k, v]) => `${k}: ${String(v)}`).join(" · ")}</div>
                </li>
              ))}
            </ul>
          ) : null}
        </Card>
      ))}
      <ConfirmDialog open={Boolean(undoing)} onOpenChange={(v) => { if (!v) setUndoing(null); }} title="Undo this import?" confirmLabel="Remove its rows"
        busy={undo.isPending} onConfirm={() => undoing && undo.mutate(undoing.id)}>
        The {undoing?.rows_present} transactions this import added are removed (kept in the revision log). Rows you added by hand are not touched.
      </ConfirmDialog>
    </div>
  );
}
