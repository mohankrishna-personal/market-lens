import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowDown, ArrowUp, GripVertical, Pencil, X } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { BasisBadge } from "@/components/Num";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtUnit, isNum, trend } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { ScreenerField, WatchlistTable } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FieldTip, isSignedField } from "../screener/shared";
import { ColorDot } from "./palette";

type Row = WatchlistTable["rows"][number];
export interface SortState {
  key: string;
  desc: boolean;
}

const notInSnapshot = (r: Row) => Boolean((r as unknown as { not_in_snapshot?: boolean }).not_in_snapshot);

function compare(a: unknown, b: unknown, desc: boolean): number {
  const an = a === null || a === undefined || a === "";
  const bn = b === null || b === undefined || b === "";
  if (an && bn) return 0;
  if (an) return 1;                       // missing values always last
  if (bn) return -1;
  const d = typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), "en", { numeric: true, sensitivity: "base" });
  return desc ? -d : d;
}

function HeaderCell({ label, sortKey, sort, onSort, align = "right", tip, className }: {
  label: string; sortKey?: string; sort: SortState | null; onSort: (s: SortState) => void; align?: "left" | "right"; tip?: ReactNode; className?: string;
}) {
  const active = sortKey && sort?.key === sortKey;
  const button = (
    <button
      type="button"
      disabled={!sortKey}
      onClick={() => sortKey && onSort({ key: sortKey, desc: active ? !sort!.desc : true })}
      className={cn(
        "flex h-8 w-full items-center gap-1 px-2.5 text-[11px] font-semibold uppercase tracking-wide text-muted",
        sortKey ? "hover:text-ink" : "cursor-default", align === "right" ? "justify-end text-right" : "justify-start text-left",
      )}
    >
      <span className="truncate">{label}</span>
      {active ? (sort!.desc ? <ArrowDown className="size-3 shrink-0 text-accent" /> : <ArrowUp className="size-3 shrink-0 text-accent" />) : null}
    </button>
  );
  return (
    <th scope="col" aria-sort={active ? (sort!.desc ? "descending" : "ascending") : "none"} className={cn("sticky top-0 z-10 border-b border-line bg-surface-2 p-0 font-normal", className)}>
      {tip ? <Tip content={tip} side="bottom">{button}</Tip> : button}
    </th>
  );
}

/** The watchlist table: drag rows to reorder, colour-tag them, keep a note beside each. */
export function ListTable({ table, fieldsByKey, sort, onSort, onReorder, onTag, onNote, onRemove }: {
  table: WatchlistTable;
  fieldsByKey: Record<string, ScreenerField>;
  sort: SortState | null;
  onSort: (s: SortState) => void;
  onReorder: (isins: string[]) => void;
  onTag: (isin: string, color: string) => void;
  onNote: (isin: string, note: string) => void;
  onRemove: (isin: string) => void;
}) {
  useSettings();
  const navigate = useNavigate();
  const formulas = useFormulas();
  const [order, setOrder] = useState<string[] | null>(null);
  const [dragging, setDragging] = useState<string | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  useEffect(() => setOrder(null), [table.rows]);

  const cols = table.columns.filter((c) => fieldsByKey[c]);
  const manual = useMemo(() => {
    if (!order) return table.rows;
    const by = new Map(table.rows.map((r) => [r.isin, r]));
    return order.map((i) => by.get(i)).filter((r): r is Row => Boolean(r));
  }, [order, table.rows]);
  const rows = useMemo(() => {
    if (!sort) return manual;
    return [...manual].sort((a, b) => compare(a[sort.key], b[sort.key], sort.desc));
  }, [manual, sort]);
  const canDrag = !sort;

  const drop = (target: string) => {
    if (!dragging || dragging === target) return;
    const isins = manual.map((r) => r.isin);
    const from = isins.indexOf(dragging);
    const to = isins.indexOf(target);
    if (from < 0 || to < 0) return;
    isins.splice(from, 1);
    isins.splice(to, 0, dragging);
    setOrder(isins);
    onReorder(isins);
  };

  const saveNote = (isin: string, previous: string | null) => {
    if (draft !== (previous ?? "")) onNote(isin, draft.trim());
    setEditing(null);
  };

  return (
    <div className="min-h-0 flex-1 overflow-auto rounded-xl border border-line bg-surface">
      <table className="w-full border-separate border-spacing-0 text-[12.5px]">
        <thead>
          <tr>
            <th className="sticky top-0 z-10 w-7 border-b border-line bg-surface-2 p-0" aria-label="Drag to reorder" />
            <th className="sticky top-0 z-10 w-7 border-b border-line bg-surface-2 p-0" aria-label="Tag colour" />
            <HeaderCell label="Symbol" sortKey="symbol" sort={sort} onSort={onSort} align="left" tip="NSE symbol (BSE for BSE-only companies). Click a symbol to open the company." className="min-w-[130px]" />
            <HeaderCell label="Name" sortKey="name" sort={sort} onSort={onSort} align="left" className="min-w-[200px]" />
            {cols.map((c) => (
              <HeaderCell key={c} label={fieldsByKey[c].name} sortKey={c} sort={sort} onSort={onSort} tip={<FieldTip field={fieldsByKey[c]} formulas={formulas} />} className="min-w-[96px]" />
            ))}
            <HeaderCell label="My note" sort={sort} onSort={onSort} align="left" tip="A private note kept with this stock in this list. Click to edit." className="min-w-[220px]" />
            <th className="sticky top-0 z-10 w-8 border-b border-line bg-surface-2 p-0" aria-label="Remove" />
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const stale = notInSnapshot(r);
            return (
              <tr
                key={r.isin}
                draggable={canDrag && editing !== r.isin}
                onDragStart={(e) => {
                  setDragging(r.isin);
                  e.dataTransfer.effectAllowed = "move";
                  e.dataTransfer.setData("text/plain", r.isin);
                }}
                onDragOver={(e) => {
                  if (dragging) {
                    e.preventDefault();
                    setOver(r.isin);
                  }
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  drop(r.isin);
                  setDragging(null);
                  setOver(null);
                }}
                onDragEnd={() => {
                  setDragging(null);
                  setOver(null);
                }}
                onDoubleClick={() => void navigate({ to: "/company/$id", params: { id: r.isin } })}
                className={cn(
                  "group h-[30px] hover:bg-surface-2",
                  dragging === r.isin && "opacity-40",
                  over === r.isin && dragging && dragging !== r.isin && "shadow-[inset_0_2px_0_0_var(--accent)]",
                )}
              >
                <td className="border-b border-line/70 px-1 text-center">
                  <span
                    title={canDrag ? "Drag to reorder" : "Sorted view: choose “Manual order” to drag rows"}
                    className={cn("inline-flex text-faint", canDrag ? "cursor-grab active:cursor-grabbing" : "opacity-30")}
                  >
                    <GripVertical className="size-3.5" />
                  </span>
                </td>
                <td className="border-b border-line/70 px-1 text-center">
                  <span className="inline-flex align-middle"><ColorDot size="sm" value={r.tag_color} onChange={(c) => onTag(r.isin, c)} label="Tag colour" /></span>
                </td>
                <td className="border-b border-line/70 px-2.5">
                  <span className="flex items-center gap-1.5">
                    <Link to="/company/$id" params={{ id: r.isin }} className="font-semibold text-ink hover:text-accent hover:underline">{r.symbol}</Link>
                    <BasisBadge basis={typeof r.basis === "string" ? r.basis : null} />
                  </span>
                </td>
                <td className="max-w-[260px] truncate border-b border-line/70 px-2.5 text-muted">{r.name ?? DASH}</td>
                {stale ? (
                  <td colSpan={cols.length} className="border-b border-line/70 px-2.5 text-[12px] text-faint">
                    Not traded recently, so it is not in the latest market snapshot.
                  </td>
                ) : (
                  cols.map((c) => {
                    const f = fieldsByKey[c];
                    const v = r[c];
                    if (f.kind === "text") {
                      return <td key={c} className="max-w-[200px] truncate border-b border-line/70 px-2.5 text-muted">{v === null || v === undefined || v === "" ? <span className="dash">{DASH}</span> : String(v)}</td>;
                    }
                    const signed = isSignedField(f);
                    const t = isNum(v) ? trend(v) : "flat";
                    return (
                      <td key={c} className={cn("num whitespace-nowrap border-b border-line/70 px-2.5 text-right", signed && t === "up" && "text-up", signed && t === "down" && "text-down")}>
                        {isNum(v) ? (
                          <>
                            {signed && v > 0 ? "+" : ""}
                            {fmtUnit(v, f.unit)}
                          </>
                        ) : (
                          <span className="dash" title={r.basis ? "Not available for this company" : "Not available: no fundamentals or not enough price history loaded"}>{DASH}</span>
                        )}
                      </td>
                    );
                  })
                )}
                <td className="border-b border-line/70 px-2.5">
                  {editing === r.isin ? (
                    <input
                      autoFocus
                      value={draft}
                      maxLength={2000}
                      onChange={(e) => setDraft(e.target.value)}
                      onBlur={() => saveNote(r.isin, r.note)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") saveNote(r.isin, r.note);
                        if (e.key === "Escape") setEditing(null);
                        e.stopPropagation();
                      }}
                      aria-label={`Note for ${r.symbol}`}
                      className="h-6 w-full rounded border border-accent bg-surface px-1.5 text-[12.5px] text-ink focus:outline-none"
                    />
                  ) : (
                    <button
                      type="button"
                      onClick={() => {
                        setDraft(r.note ?? "");
                        setEditing(r.isin);
                      }}
                      className="flex w-full items-center gap-1.5 rounded px-1 py-0.5 text-left hover:bg-surface-3"
                      title="Click to edit your note"
                    >
                      <span className={cn("min-w-0 flex-1 truncate", r.note ? "text-ink" : "text-faint")}>{r.note || "Add a note"}</span>
                      <Pencil className="size-3 shrink-0 text-faint opacity-0 group-hover:opacity-100" />
                    </button>
                  )}
                </td>
                <td className="border-b border-line/70 px-1 text-center">
                  <button
                    type="button"
                    onClick={() => onRemove(r.isin)}
                    aria-label={`Remove ${r.symbol} from this watchlist`}
                    title="Remove from this watchlist"
                    className="rounded p-1 text-faint opacity-0 hover:bg-down-soft hover:text-down focus:opacity-100 group-hover:opacity-100"
                  >
                    <X className="size-3.5" />
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
