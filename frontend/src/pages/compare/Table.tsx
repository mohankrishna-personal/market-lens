import { Link } from "@tanstack/react-router";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { BasisBadge } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Tip } from "@/components/ui/tooltip";
import { DASH, fmtDate, fmtUnit, isNum } from "@/lib/format";
import type { CompareCompany, ComparePayload, CompareRow, Formula } from "@/lib/types";
import { cn } from "@/lib/utils";
import { BASIS_NAME } from "../company/shared";
import { directionUnreliable, KIND_NAME, missingReason, SERIES } from "./shared";

const STATUS_NOTE: Record<string, string> = {
  reported: "As reported in the company's filings.", adjusted: "Restated from the reported figures.",
  estimated: "An input was approximated.", imported: "Imported from a file you supplied.", demo: "Demonstration data, not real.",
};
const NOT_IN_SNAPSHOT = "Not in the latest market snapshot (not traded recently), so nothing is loaded for it here";

const rowHead = "sticky left-0 z-[1] border-b border-line/70 bg-surface px-3 py-[5px] text-left text-[12.5px] font-normal text-ink group-hover:bg-surface-2";
const cell = "border-b border-line/70 px-3 py-[5px] text-right text-[12.5px] text-ink";

/** The marker put beside the better figure in a row. Always paired with screen-reader text, and explained once under the table. */
export function BestMark({ className }: { className?: string }) {
  return <span aria-hidden className={cn("text-[9px] leading-none text-accent", className)}>◆</span>;
}

function Missing({ why }: { why: string }) {
  return <span className="dash" title={why}>{DASH}</span>;
}

/** Hover card for a measure: what it is, the catalogue formula behind it, and which direction counts as better. */
function MeasureTip({ row, formula }: { row: CompareRow; formula: Formula | undefined }) {
  const direction = directionUnreliable(row) ? null
    : row.higher_is_better === true ? "By this measure alone, a higher figure counts as the better one."
    : row.higher_is_better === false ? "By this measure alone, a lower figure counts as the better one." : null;
  return (
    <div className="space-y-1.5">
      <div className="font-semibold">{row.name}</div>
      {row.description ? <div className="text-muted">{row.description}</div> : null}
      {formula ? (
        <>
          {formula.meaning && formula.meaning !== row.description ? (
            <div className="text-muted">{formula.name !== row.name ? `${formula.name}: ` : ""}{formula.meaning}</div>
          ) : null}
          <div><span className="text-faint">Formula: </span>{formula.formula}</div>
          {formula.notes ? <div className="text-faint">{formula.notes}</div> : null}
        </>
      ) : null}
      {direction ? <div className="text-faint">{direction}</div> : null}
    </div>
  );
}

function ColumnHead({ c, index, drawn, busy, onRemove }: { c: CompareCompany; index: number; drawn: boolean; busy: boolean; onRemove: (isin: string) => void }) {
  const series = SERIES[index % SERIES.length];
  const name = c.name ?? c.symbol;
  return (
    <th scope="col" className="min-w-[160px] border-b border-line-strong bg-surface px-3 py-2 text-left align-top font-normal">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            {drawn ? (
              <svg width="18" height="6" viewBox="0 0 18 6" aria-hidden className="shrink-0">
                <line x1="0" y1="3" x2="18" y2="3" stroke={series.color} strokeWidth="2" strokeDasharray={series.dash} />
              </svg>
            ) : null}
            <Link to="/company/$id" params={{ id: c.isin }} className="text-[13.5px] font-semibold text-ink hover:text-accent hover:underline">{c.symbol}</Link>
            {c.financial_kind ? <Badge tone="accent">{KIND_NAME[c.financial_kind] ?? c.financial_kind}</Badge> : null}
          </div>
          <Link to="/company/$id" params={{ id: c.isin }} tabIndex={-1}
            className="mt-0.5 block text-[12px] leading-snug text-muted hover:text-accent hover:underline">{name}</Link>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => onRemove(c.isin)}
          aria-label={`Remove ${c.symbol} from the comparison`}
          title={`Remove ${c.symbol} from the comparison`}
          className="-mr-1 -mt-0.5 shrink-0 rounded p-1 text-muted hover:bg-surface-2 hover:text-ink disabled:opacity-40"
        >
          <X className="size-3.5" />
        </button>
      </div>
    </th>
  );
}

/** A row of words about each company (industry, statements used, dates), above the measures. */
function AboutRow({ label, tip, companies, children }: { label: string; tip: string; companies: CompareCompany[]; children: (c: CompareCompany) => ReactNode }) {
  return (
    <tr className="group hover:bg-surface-2">
      <th scope="row" className={rowHead}>
        <Tip side="right" content={tip}><span tabIndex={0} className="cursor-help rounded-sm decoration-dotted underline-offset-4 hover:underline">{label}</span></Tip>
      </th>
      {companies.map((c) => <td key={c.isin} className={cn(cell, "whitespace-normal text-muted")}>{children(c)}</td>)}
    </tr>
  );
}

function GroupHead({ title, companies }: { title: string; companies: CompareCompany[] }) {
  return (
    <tr>
      <th scope="rowgroup" className="sticky left-0 z-[1] border-b border-line bg-surface-2 px-3 py-1.5 text-left text-[10.5px] font-semibold uppercase tracking-wide text-muted">{title}</th>
      {/* The symbols are repeated so a long table can be read without scrolling back up; the column headers already name them. */}
      {companies.map((c) => (
        <td key={c.isin} aria-hidden className="border-b border-line bg-surface-2 px-3 py-1.5 text-right text-[10.5px] font-semibold tracking-wide text-faint">{c.symbol}</td>
      ))}
    </tr>
  );
}

/**
 * One column per company, measures down the side in the API's groups. Values are formatted by
 * their unit; a missing one is "—" with the reason on hover; the better figure in a row carries
 * a marker and screen-reader text (never colour alone).
 */
export function CompareTable({ data, formulas, drawn, busy, onRemove }: {
  data: ComparePayload; formulas: Record<string, Formula>; drawn: ReadonlySet<string>; busy: boolean; onRemove: (isin: string) => void;
}) {
  const { companies, groups } = data;
  const markerNote = data.notes.length ? data.notes[data.notes.length - 1] : null;
  return (
    <div>
      <div className="overflow-x-auto rounded-t-xl" aria-busy={busy}>
        <table className={cn("w-full border-separate border-spacing-0 transition-opacity", busy && "opacity-60")} style={{ minWidth: 200 + companies.length * 160, maxWidth: 260 + companies.length * 320 }}>
          <caption className="sr-only">
            {companies.length === 1 ? `Figures for ${companies[0].symbol}` : `Side-by-side figures for ${companies.map((c) => c.symbol).join(", ")}`}
          </caption>
          <thead>
            <tr>
              <th scope="col" className="sticky left-0 z-[1] w-[200px] min-w-[200px] border-b border-line-strong bg-surface px-3 py-2 text-left align-bottom text-[10.5px] font-semibold uppercase tracking-wide text-muted">
                Measure
              </th>
              {companies.map((c, i) => <ColumnHead key={c.isin} c={c} index={i} drawn={drawn.has(c.isin)} busy={busy} onRemove={onRemove} />)}
            </tr>
          </thead>
          <tbody>
            <GroupHead title="Company and data used" companies={companies} />
            <AboutRow label="Industry" tip="The company's industry group, and the broader sector it belongs to." companies={companies}>
              {(c) => (c.industry
                ? <span title={c.sector ? `Sector: ${c.sector}` : undefined}>{c.industry}</span>
                : <Missing why="No industry classification is loaded for this company" />)}
            </AboutRow>
            <AboutRow label="Statements" tip="Consolidated figures (the company with its subsidiaries) are used when they are loaded; otherwise standalone figures, marked S." companies={companies}>
              {(c) => (c.basis
                ? <span className="inline-flex items-center justify-end gap-1.5"><BasisBadge basis={c.basis} />{BASIS_NAME[c.basis] ?? c.basis}</span>
                : <Missing why={c.in_snapshot ? "No financial statements are loaded for this company" : NOT_IN_SNAPSHOT} />)}
            </AboutRow>
            <AboutRow label="Period" tip="The financial period the profit and loss figures cover." companies={companies}>
              {(c) => c.period ?? <Missing why={c.in_snapshot ? "No financial statements are loaded for this company" : NOT_IN_SNAPSHOT} />}
            </AboutRow>
            <AboutRow label="Statement source" tip="Where the financial statements came from, and whether they are as reported." companies={companies}>
              {(c) => (c.source ? (
                <span>
                  {c.source}
                  {c.status === "demo" ? <Badge tone="down" className="ml-1.5">DEMO DATA</Badge>
                    : c.status ? <span className="text-faint" title={STATUS_NOTE[c.status]}> · {c.status}</span> : null}
                </span>
              ) : <Missing why={c.in_snapshot ? "The statement source was not recorded" : NOT_IN_SNAPSHOT} />)}
            </AboutRow>
            <AboutRow label="Prices as of" tip="The latest trading day behind the price, market value and price-behaviour figures (end-of-day)." companies={companies}>
              {(c) => (c.as_of ? <span className="num">{fmtDate(c.as_of)}</span> : <Missing why={c.in_snapshot ? "No price is loaded for this company" : NOT_IN_SNAPSHOT} />)}
            </AboutRow>
          </tbody>
          {groups.map((g) => (
            <tbody key={g.title}>
              <GroupHead title={g.title} companies={companies} />
              {g.rows.map((row) => (
                <tr key={row.key} className="group hover:bg-surface-2">
                  <th scope="row" className={rowHead}>
                    <Tip side="right" content={<MeasureTip row={row} formula={row.formula_id ? formulas[row.formula_id] : undefined} />}>
                      <span tabIndex={0} className="cursor-help rounded-sm decoration-dotted underline-offset-4 hover:underline">{row.name}</span>
                    </Tip>
                  </th>
                  {companies.map((c, j) => {
                    const v = row.values[j];
                    const best = row.best === j && isNum(v) && !directionUnreliable(row);
                    return (
                      <td key={c.isin} className={cn(cell, "num whitespace-nowrap", best && "font-semibold")} title={best ? "The better figure in this row, by this measure alone" : undefined}>
                        {isNum(v) ? (
                          <>
                            {best ? <><BestMark className="mr-1.5 align-middle" /><span className="sr-only">Better by this measure: </span></> : null}
                            {fmtUnit(v, row.unit)}
                          </>
                        ) : <Missing why={missingReason(c, row.key)} />}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
      <div className="space-y-0.5 px-3.5 py-2 text-[11.5px] leading-snug text-muted">
        {markerNote ? <p className="flex items-baseline gap-1.5"><BestMark /><span>{markerNote}</span></p> : null}
        <p>{DASH} means the figure is not available; hover over it for the reason. Hover over a measure's name for what it is and how it is calculated.</p>
      </div>
    </div>
  );
}
