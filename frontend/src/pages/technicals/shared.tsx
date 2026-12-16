import { Link } from "@tanstack/react-router";
import { AlertTriangle, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtDate, fmtNumber, fmtPrice, isNum } from "@/lib/format";
import { cn } from "@/lib/utils";
import { Dash, FormulaTip, SignedNum } from "@/pages/pead/shared";
import type { Direction } from "./types";

export { Dash, FormulaTip, SignedNum };

/** A price in rupees, or "—" with the reason. */
export function Price({ v, why = "Not available for this session" }: { v: number | null | undefined; why?: string }) {
  return isNum(v) ? <span className="num">{fmtPrice(v)}</span> : <Dash why={why} />;
}

/** "3.2×" for a volume multiple, or "—" with the reason. */
export function Multiple({ v, why = "Fewer than 20 earlier sessions with volume" }: { v: number | null | undefined; why?: string }) {
  return isNum(v) ? <span className="num">{fmtNumber(v, v >= 100 ? 0 : 1)}×</span> : <Dash why={why} />;
}

export function Day({ iso }: { iso: string | null | undefined }) {
  return iso ? <span className="num whitespace-nowrap">{fmtDate(iso)}</span> : <Dash why="No date" />;
}

/** Direction as a word with an arrow, so it never relies on colour alone. */
export function DirBadge({ direction, up = "Up", down = "Down" }: { direction: Direction; up?: string; down?: string }) {
  return direction === "up"
    ? <Badge tone="up">▲ {up}</Badge>
    : <Badge tone="down">▼ {down}</Badge>;
}

/** Yes / No / "—" (with why) for a check that may not be decidable yet. */
export function YesNo({ v, why }: { v: boolean | null | undefined; why: string }) {
  if (v === null || v === undefined) return <Dash why={why} />;
  return v ? <span className="text-up">Yes</span> : <span className="text-down">No</span>;
}

/** A marker for a reading whose window contains a corporate-action data break. */
export function BreakMark({ on, text }: { on: boolean | null | undefined; text?: string }) {
  if (!on) return null;
  return (
    <Tip content={text ?? "A data break (a corporate action the prices are not adjusted for) lies inside this reading's window, so it mixes prices from before and after it."}>
      <span className="ml-1 inline-flex cursor-help items-center text-warn" aria-label="Spans a data break"><AlertTriangle className="size-3" /></span>
    </Tip>
  );
}

/** The symbol opens the stock on this page; the small icon opens the company page. */
export function StockLinks({ symbol, name, isin }: { symbol: string; name?: string | null; isin: string }) {
  const id = symbol || isin;
  return (
    <span className="flex min-w-0 items-center gap-1">
      <Link to="/technicals" search={{ id, tab: "stock" }} className="truncate font-semibold text-ink hover:text-accent" title={name ? `${name}: open its technicals` : "Open its technicals"}>
        {id}
      </Link>
      <Link to="/company/$id" params={{ id }} className="shrink-0 text-faint hover:text-accent" title={`Open the company page${name ? ` of ${name}` : ""}`} aria-label={`Company page of ${id}`}>
        <ExternalLink className="size-3" />
      </Link>
    </span>
  );
}

export interface Col<R> {
  key: string;
  header: ReactNode;
  tip?: ReactNode;
  right?: boolean;
  className?: string;
  cell: (row: R) => ReactNode;
}

/** A small, dense table (the per-stock and scan tables are tens of rows, not thousands). */
export function MiniTable<R>({ cols, rows, rowKey, empty, maxHeight = 420, label, rowClass }: {
  cols: Col<R>[]; rows: R[]; rowKey: (r: R, i: number) => string; empty: ReactNode; maxHeight?: number; label: string;
  rowClass?: (r: R) => string | undefined;
}) {
  if (!rows.length) return <div className="px-3.5 py-6 text-center text-[12.5px] text-muted">{empty}</div>;
  return (
    <div className="overflow-auto" style={{ maxHeight }}>
      <table className="w-full text-[12px]" aria-label={label}>
        <thead className="sticky top-0 z-10 bg-surface-2">
          <tr className="text-[10.5px] uppercase tracking-wide text-muted">
            {cols.map((c) => {
              const inner = <span className={cn(c.tip && "cursor-help underline decoration-dotted underline-offset-4")}>{c.header}</span>;
              return (
                <th key={c.key} scope="col" className={cn("whitespace-nowrap px-2.5 py-1.5 font-semibold first:pl-3.5 last:pr-3.5", c.right ? "text-right" : "text-left")}>
                  {c.tip ? <Tip content={c.tip} side="bottom">{inner}</Tip> : inner}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={rowKey(r, i)} className={cn("border-t border-line/70 hover:bg-surface-2", rowClass?.(r))}>
              {cols.map((c) => (
                <td key={c.key} className={cn("whitespace-nowrap px-2.5 py-1.5 first:pl-3.5 last:pr-3.5", c.right && "num text-right", c.className)}>{c.cell(r)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Plain text for share cards: a signed percentage or null. */
export function signedText(v: number | null | undefined, decimals = 1): string | null {
  if (!isNum(v)) return null;
  return `${v > 0 ? "+" : v < 0 ? "−" : ""}${fmtNumber(Math.abs(v), decimals, "international")}%`;
}

export const dash = DASH;
