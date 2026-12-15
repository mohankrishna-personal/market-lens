import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { Check, Download, ListOrdered, Pencil, Plus, Star, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, EmptyState, ErrorState, PlannedState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, patch, post, put } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useFields, useWatchlists } from "@/lib/hooks";
import { native } from "@/lib/native";
import type { Watchlist, WatchlistTable } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ColumnChooser } from "./screener/ColumnChooser";
import { ConfirmDialog } from "./screener/shared";
import { AddStock } from "./watchlists/AddStock";
import { ListTable, type SortState } from "./watchlists/ListTable";
import { ColorDot, tagName } from "./watchlists/palette";

const DEFAULT_COLUMNS = ["price", "change_pct", "market_cap", "pe", "roce", "return_1m", "return_1y", "from_52w_high", "rs_rank", "delivery_1w"];

function csvCell(v: unknown): string {
  if (v === null || v === undefined) return "";
  const s = String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function Watchlists() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { list?: number };
  const lists = useWatchlists();
  const fields = useFields();
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<number | null>(null);
  const [renameText, setRenameText] = useState("");
  const [doomed, setDoomed] = useState<Watchlist | null>(null);
  const [sort, setSort] = useState<SortState | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const all = lists.data?.watchlists ?? [];
  const selected = all.find((w) => w.id === search.list) ?? all[0] ?? null;
  const selectedId = selected?.id ?? null;
  useEffect(() => setSort(null), [selectedId]);

  const table = useQuery({
    queryKey: ["watchlist-table", selectedId],
    queryFn: () => api<WatchlistTable>(`/api/watchlists/${selectedId}/table`),
    enabled: selectedId !== null,
    placeholderData: (prev) => (prev && prev.watchlist.id === selectedId ? prev : undefined),
  });

  const changed = () => {
    setActionError(null);
    void qc.invalidateQueries({ queryKey: ["watchlists"] });
    void qc.invalidateQueries({ queryKey: ["watchlist-table"] });
    void qc.invalidateQueries({ queryKey: ["watch-membership"] });
    void native.refreshMenuBar();
  };
  const failed = (e: unknown) => setActionError(e instanceof Error ? e.message : "That change could not be saved.");
  const select = (id: number) => void navigate({ to: "/watchlists", search: { list: id } });

  const create = useMutation({
    mutationFn: (name: string) => post<Watchlist>("/api/watchlists", { name }),
    onSuccess: (wl) => {
      setNewName("");
      changed();
      select(wl.id);
    },
    onError: failed,
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: { name?: string; color?: string; columns?: string[] } }) => patch<Watchlist>(`/api/watchlists/${id}`, body),
    onSuccess: () => {
      setRenaming(null);
      changed();
    },
    onError: failed,
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/watchlists/${id}`),
    onSuccess: () => {
      setDoomed(null);
      changed();
      void navigate({ to: "/watchlists", search: {} });
    },
    onError: failed,
  });
  const addItem = useMutation({
    mutationFn: (isin: string) => post(`/api/watchlists/${selectedId}/items`, { isin }),
    onSuccess: changed,
    onError: failed,
  });
  const patchItem = useMutation({
    mutationFn: ({ isin, body }: { isin: string; body: { note?: string; tag_color?: string } }) => patch(`/api/watchlists/${selectedId}/items/${isin}`, body),
    onSuccess: changed,
    onError: failed,
  });
  const removeItem = useMutation({
    mutationFn: (isin: string) => del(`/api/watchlists/${selectedId}/items/${isin}`),
    onSuccess: changed,
    onError: failed,
  });
  const reorder = useMutation({
    mutationFn: (isins: string[]) => put(`/api/watchlists/${selectedId}/order`, { isins }),
    onSuccess: changed,
    onError: failed,
  });

  const exportCsv = async () => {
    const t = table.data;
    if (!t) return;
    const cols = t.columns.filter((c) => fields.byKey[c]);
    const header = ["Symbol", "Name", "ISIN", ...cols.map((c) => fields.byKey[c].name), "Tag", "Note"];
    const lines = [header.map(csvCell).join(",")];
    for (const r of t.rows) {
      lines.push([r.symbol, r.name, r.isin, ...cols.map((c) => r[c]), tagName(r.tag_color), r.note].map(csvCell).join(","));
    }
    const name = t.watchlist.name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "watchlist";
    await native.saveBlob(new Blob([`﻿${lines.join("\n")}\n`], { type: "text/csv;charset=utf-8" }), `${name}.csv`);
  };

  const commitRename = (w: Watchlist) => {
    const name = renameText.trim();
    if (!name || name === w.name) setRenaming(null);
    else update.mutate({ id: w.id, body: { name } });
  };

  const rows = table.data?.rows ?? [];
  const existing = new Set(rows.map((r) => r.isin));

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[244px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="border-b border-line p-2.5">
          <div className="mb-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-faint">Watchlists</div>
          <form
            className="flex gap-1"
            onSubmit={(e) => {
              e.preventDefault();
              if (newName.trim()) create.mutate(newName.trim());
            }}
          >
            <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="New watchlist" maxLength={60} className="h-7" aria-label="New watchlist name" />
            <Button type="submit" size="icon" variant="primary" aria-label="Create watchlist" title="Create watchlist" disabled={!newName.trim() || create.isPending}><Plus /></Button>
          </form>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
          {lists.isLoading ? <SkeletonRows rows={4} /> : lists.error ? <ErrorState error={lists.error} retry={() => lists.refetch()} /> : all.length === 0 ? (
            <div className="px-2 py-6 text-center text-[12px] leading-relaxed text-muted">No watchlists yet. Name your first one above.</div>
          ) : (
            <ul className="space-y-0.5">
              {all.map((w) => {
                const active = w.id === selectedId;
                return (
                  <li key={w.id} className={cn("group flex h-8 items-center gap-2 rounded-md px-2", active ? "bg-accent-soft" : "hover:bg-surface-2")}>
                    <ColorDot value={w.color} onChange={(c) => update.mutate({ id: w.id, body: { color: c } })} label="List colour" />
                    {renaming === w.id ? (
                      <form
                        className="flex min-w-0 flex-1 items-center gap-1"
                        onSubmit={(e) => {
                          e.preventDefault();
                          commitRename(w);
                        }}
                      >
                        <input
                          autoFocus
                          value={renameText}
                          maxLength={60}
                          onChange={(e) => setRenameText(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Escape") setRenaming(null);
                            e.stopPropagation();
                          }}
                          aria-label={`Rename ${w.name}`}
                          className="h-6 min-w-0 flex-1 rounded border border-accent bg-surface px-1.5 text-[12.5px] text-ink focus:outline-none"
                        />
                        <button type="submit" aria-label="Save name" className="rounded p-0.5 text-accent hover:bg-surface-3"><Check className="size-3.5" /></button>
                        <button type="button" aria-label="Cancel" onClick={() => setRenaming(null)} className="rounded p-0.5 text-faint hover:bg-surface-3"><X className="size-3.5" /></button>
                      </form>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => select(w.id)}
                          onDoubleClick={() => {
                            setRenameText(w.name);
                            setRenaming(w.id);
                          }}
                          className={cn("min-w-0 flex-1 truncate text-left text-[12.5px]", active ? "font-semibold text-accent" : "text-ink")}
                          title={`${w.name} (double-click to rename)`}
                        >
                          {w.name}
                        </button>
                        <span className="num text-[11px] text-faint group-hover:hidden">{w.items}</span>
                        <span className="hidden items-center gap-0.5 group-hover:flex">
                          <button
                            type="button"
                            aria-label={`Rename ${w.name}`}
                            title="Rename"
                            onClick={() => {
                              setRenameText(w.name);
                              setRenaming(w.id);
                            }}
                            className="rounded p-0.5 text-faint hover:bg-surface-3 hover:text-ink"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                          <button type="button" aria-label={`Delete ${w.name}`} title="Delete" onClick={() => setDoomed(w)} className="rounded p-0.5 text-faint hover:bg-down-soft hover:text-down">
                            <Trash2 className="size-3.5" />
                          </button>
                        </span>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        <div className="border-t border-line bg-surface-2 p-2.5 text-[11px] leading-snug text-faint">
          The first list (or the one chosen in Settings) feeds the menu-bar item. The star button on any company page adds it to a list.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-y-auto p-3">
        {!selected ? (
          lists.isLoading ? (
            <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={8} /></div>
          ) : (
            <div className="rounded-xl border border-dashed border-line-strong bg-surface">
              <EmptyState icon={<Star className="size-5" />} title="Create your first watchlist">
                Give it a name in the box on the left, then add companies by name, symbol, ISIN or brand. You can keep several lists, colour-tag
                the rows, write a note beside each stock and drag them into the order you like.
              </EmptyState>
            </div>
          )
        ) : (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <h1 className="truncate text-[18px] font-semibold tracking-tight text-ink">{selected.name}</h1>
                <div className="mt-0.5 text-[12px] text-muted">
                  {selected.items} {selected.items === 1 ? "company" : "companies"}
                  {table.data?.as_of ? ` · end-of-day data, ${fmtDate(table.data.as_of)}` : ""}
                  {sort ? " · sorted view (saved order unchanged)" : rows.length > 1 ? " · drag rows to reorder" : ""}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <AddStock existing={existing} busy={addItem.isPending} onAdd={(hit) => addItem.mutate(hit.isin)} />
                {sort ? (
                  <Button onClick={() => setSort(null)} title="Go back to the order you arranged by hand"><ListOrdered /> Manual order</Button>
                ) : null}
                <ColumnChooser
                  fields={fields.data?.fields ?? []}
                  selected={table.data?.columns ?? selected.columns ?? DEFAULT_COLUMNS}
                  defaults={DEFAULT_COLUMNS}
                  onChange={(columns) => update.mutate({ id: selected.id, body: { columns } })}
                />
                <Button onClick={() => void exportCsv()} disabled={!rows.length} title="Save this list as a CSV file"><Download /> Export</Button>
              </div>
            </div>
            {actionError ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{actionError}</div> : null}
            <div className="flex min-h-[220px] flex-1 flex-col">
              {table.isLoading || fields.isLoading ? (
                <div className="flex-1 rounded-xl border border-line bg-surface"><SkeletonRows rows={8} /></div>
              ) : table.error ? (
                <div className="flex-1 rounded-xl border border-line bg-surface"><ErrorState error={table.error} retry={() => table.refetch()} /></div>
              ) : rows.length === 0 ? (
                <div className="flex-1 rounded-xl border border-dashed border-line-strong bg-surface">
                  <EmptyState icon={<Star className="size-5" />} title="This list is empty">
                    Type a company name, symbol, ISIN or brand in the “Add a stock” box above and press Enter. You can also press the star on any
                    company page, or use <kbd className="num rounded border border-line-strong bg-surface-2 px-1 text-[10.5px]">⌘K</kbd> to find a company first.
                  </EmptyState>
                </div>
              ) : table.data ? (
                <ListTable
                  table={table.data}
                  fieldsByKey={fields.byKey}
                  sort={sort}
                  onSort={setSort}
                  onReorder={(isins) => reorder.mutate(isins)}
                  onTag={(isin, color) => patchItem.mutate({ isin, body: { tag_color: color } })}
                  onNote={(isin, note) => patchItem.mutate({ isin, body: { note } })}
                  onRemove={(isin) => removeItem.mutate(isin)}
                />
              ) : null}
            </div>
          </>
        )}

        <Card title="Master Tracker" className="shrink-0" bodyClassName="p-0">
          <PlannedState title="The Master Tracker" phase={5}>
            One high-density table of your best ideas, combining earnings acceleration, relative strength rank, institutional accumulation,
            scores, PEAD stage and your notes.
          </PlannedState>
        </Card>
      </div>

      <ConfirmDialog
        open={Boolean(doomed)}
        onOpenChange={(v) => {
          if (!v) setDoomed(null);
        }}
        title={`Delete “${doomed?.name ?? ""}”?`}
        confirmLabel="Delete watchlist"
        busy={remove.isPending}
        onConfirm={() => doomed && remove.mutate(doomed.id)}
      >
        The list and the {doomed?.items ?? 0} {doomed?.items === 1 ? "company" : "companies"} in it, with their notes and tags, are removed. The
        companies themselves are not affected. This cannot be undone.
      </ConfirmDialog>
    </div>
  );
}
