import { flexRender, getCoreRowModel, getSortedRowModel, type ColumnDef, type SortingState, useReactTable } from "@tanstack/react-table";
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtUnit, isNum, trend } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { cn } from "@/lib/utils";

export interface Column<R> {
  key: string;
  header: string;
  unit?: string;                      // number formatting; "text" for text columns
  width?: number;
  align?: "left" | "right";
  tip?: ReactNode;                    // header tooltip: meaning + formula
  colored?: boolean;                  // colour by sign (always shown with a sign as well)
  pinned?: boolean;
  sortable?: boolean;
  value?: (row: R) => number | string | null | undefined;
  cell?: (row: R) => ReactNode;
  missingReason?: (row: R) => string;
}

const ROW_HEIGHT = 30;

/** Dense, virtualised table: sticky header, pinned first column, monospaced right-aligned
 *  numbers, client-side sorting with missing values always last, keyboard row navigation. */
export function DataTable<R>({ columns, rows, rowKey, onRowOpen, initialSort, sort, onSortChange, footer, emptyText, className, height }: {
  columns: Column<R>[];
  rows: R[];
  rowKey: (row: R) => string;
  onRowOpen?: (row: R) => void;
  initialSort?: { key: string; desc: boolean };
  sort?: { key: string; desc: boolean };
  onSortChange?: (s: { key: string; desc: boolean }) => void;
  footer?: ReactNode;
  emptyText?: string;
  className?: string;
  height?: number | string;
}) {
  useSettings();
  const [internal, setInternal] = useState<SortingState>(initialSort ? [{ id: initialSort.key, desc: initialSort.desc }] : []);
  const sorting: SortingState = sort ? [{ id: sort.key, desc: sort.desc }] : internal;
  const [active, setActive] = useState(-1);
  const scrollRef = useRef<HTMLDivElement>(null);

  const defs = useMemo<ColumnDef<R>[]>(
    () =>
      columns.map((c) => ({
        id: c.key,
        accessorFn: (row: R) => {
          const v = c.value ? c.value(row) : (row as Record<string, unknown>)[c.key];
          return v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v)) ? undefined : v;
        },
        header: c.header,
        enableSorting: c.sortable !== false,
        sortUndefined: "last",
        sortingFn: (a, b, id) => {
          const x = a.getValue(id) as number | string;
          const y = b.getValue(id) as number | string;
          if (typeof x === "number" && typeof y === "number") return x - y;
          return String(x).localeCompare(String(y), "en", { numeric: true, sensitivity: "base" });
        },
      })),
    [columns],
  );

  const table = useReactTable({
    data: rows,
    columns: defs,
    state: { sorting },
    onSortingChange: (updater) => {
      const next = typeof updater === "function" ? updater(sorting) : updater;
      if (onSortChange && next[0]) onSortChange({ key: next[0].id, desc: next[0].desc });
      else if (!sort) setInternal(next);
    },
    manualSorting: Boolean(sort && onSortChange),
    enableSortingRemoval: false,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });
  const model = table.getRowModel().rows;

  const virtual = useVirtualizer({ count: model.length, getScrollElement: () => scrollRef.current, estimateSize: () => ROW_HEIGHT, overscan: 14 });
  const template = columns.map((c) => `${c.width ?? (c.unit === "text" ? 220 : 104)}px`).join(" ");
  const totalWidth = columns.reduce((a, c) => a + (c.width ?? (c.unit === "text" ? 220 : 104)), 0);
  const byKey = useMemo(() => Object.fromEntries(columns.map((c) => [c.key, c])), [columns]);

  useEffect(() => setActive(-1), [rows]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!model.length) return;
    if (e.key === "ArrowDown" || e.key === "j") {
      e.preventDefault();
      const n = Math.min(model.length - 1, active + 1);
      setActive(n);
      virtual.scrollToIndex(n);
    } else if (e.key === "ArrowUp" || e.key === "k") {
      e.preventDefault();
      const n = Math.max(0, active - 1);
      setActive(n);
      virtual.scrollToIndex(n);
    } else if (e.key === "Enter" && active >= 0 && onRowOpen) {
      e.preventDefault();
      onRowOpen(model[active].original);
    }
  };

  return (
    <div className={cn("flex min-h-0 flex-col overflow-hidden rounded-xl border border-line bg-surface", className)} style={{ height }}>
      <div ref={scrollRef} className="min-h-0 flex-1 overflow-auto outline-none" tabIndex={0} onKeyDown={onKeyDown} role="grid" aria-rowcount={model.length}>
        <div style={{ minWidth: totalWidth }}>
          <div className="sticky top-0 z-20 grid border-b border-line bg-surface-2" style={{ gridTemplateColumns: template }} role="row">
            {table.getHeaderGroups()[0].headers.map((h) => {
              const c = byKey[h.id];
              const sorted = h.column.getIsSorted();
              const right = (c.align ?? (c.unit === "text" ? "left" : "right")) === "right";
              const inner = (
                <button
                  type="button"
                  onClick={h.column.getCanSort() ? h.column.getToggleSortingHandler() : undefined}
                  className={cn(
                    "flex h-8 w-full items-center gap-1 px-2.5 text-[11px] font-semibold uppercase tracking-wide text-muted hover:text-ink",
                    right ? "justify-end text-right" : "justify-start text-left", !h.column.getCanSort() && "cursor-default",
                  )}
                >
                  <span className="truncate">{flexRender(h.column.columnDef.header, h.getContext())}</span>
                  {sorted === "asc" ? <ArrowUp className="size-3 shrink-0 text-accent" /> : sorted === "desc" ? <ArrowDown className="size-3 shrink-0 text-accent" /> : null}
                </button>
              );
              return (
                <div key={h.id} role="columnheader" aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : "none"}
                  className={cn(c.pinned && "sticky left-0 z-30 border-r border-line bg-surface-2")}>
                  {c.tip ? <Tip content={c.tip} side="bottom">{inner}</Tip> : inner}
                </div>
              );
            })}
          </div>
          {model.length === 0 ? (
            <div className="px-4 py-10 text-center text-[12.5px] text-muted">{emptyText ?? "Nothing to show."}</div>
          ) : (
            <div style={{ height: virtual.getTotalSize(), position: "relative" }}>
              {virtual.getVirtualItems().map((vi) => {
                const row = model[vi.index];
                const r = row.original;
                return (
                  <div
                    key={rowKey(r)}
                    role="row"
                    aria-rowindex={vi.index + 1}
                    onClick={() => setActive(vi.index)}
                    onDoubleClick={() => onRowOpen?.(r)}
                    className={cn(
                      "group absolute left-0 grid w-full border-b border-line/70 hover:bg-surface-2",
                      vi.index === active && "bg-accent-soft hover:bg-accent-soft",
                    )}
                    style={{ gridTemplateColumns: template, height: ROW_HEIGHT, transform: `translateY(${vi.start}px)` }}
                  >
                    {columns.map((c) => {
                      const raw = c.value ? c.value(r) : (r as Record<string, unknown>)[c.key];
                      const right = (c.align ?? (c.unit === "text" ? "left" : "right")) === "right";
                      let content: ReactNode;
                      if (c.cell) content = c.cell(r);
                      else if (c.unit === "text") content = raw === null || raw === undefined || raw === "" ? <span className="dash">{DASH}</span> : String(raw);
                      else if (isNum(raw)) {
                        const t = trend(raw);
                        content = (
                          <span className={cn(c.colored && t === "up" && "text-up", c.colored && t === "down" && "text-down")}>
                            {c.colored && raw > 0 ? "+" : ""}
                            {fmtUnit(raw, c.unit ?? "x")}
                          </span>
                        );
                      } else content = <span className="dash" title={c.missingReason ? c.missingReason(r) : "Not available for this company"}>{DASH}</span>;
                      return (
                        <div
                          key={c.key}
                          role="gridcell"
                          className={cn(
                            "flex items-center overflow-hidden px-2.5 text-[12.5px]",
                            right ? "num justify-end" : "justify-start",
                            c.pinned && "sticky left-0 z-10 border-r border-line bg-surface group-hover:bg-surface-2",
                            c.pinned && vi.index === active && "bg-accent-soft group-hover:bg-accent-soft",
                          )}
                        >
                          <span className="truncate">{content}</span>
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
      {footer ? <div className="border-t border-line bg-surface-2 px-3 py-1.5 text-[11.5px] text-muted">{footer}</div> : null}
    </div>
  );
}
