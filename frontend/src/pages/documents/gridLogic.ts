/** Filtering, sorting and counting for the many-company guidance grid. Pure functions, so they are tested on their own. */
import type { GridCell, GridChange, GridCompany, GridRow, GuidanceGridData } from "./types";

export const ROWS: { key: GridRow; label: string }[] = [
  { key: "sales", label: "Sales" }, { key: "margin", label: "Margin" }, { key: "profit", label: "Profit" },
];
export const CHANGES: { key: GridChange; label: string; mark: string }[] = [
  { key: "raised", label: "Raised", mark: "▲" }, { key: "lowered", label: "Lowered", mark: "▼" },
  { key: "maintained", label: "Maintained", mark: "=" }, { key: "new", label: "New", mark: "✦" },
];

export interface GridFilters {
  changes: GridChange[];           // in the selected quarter; empty means any
  metric: GridRow | "any";
  sector: string;
  figuresOnly: boolean;            // only companies that gave a figure in the selected quarter
}
export const NO_FILTERS: GridFilters = { changes: [], metric: "any", sector: "", figuresOnly: false };
export const countFilters = (f: GridFilters) => Number(f.changes.length > 0) + Number(f.metric !== "any") + Number(Boolean(f.sector)) + Number(f.figuresOnly);

const rowsOf = (metric: GridFilters["metric"]) => (metric === "any" ? ROWS.map((r) => r.key) : [metric]);
export const cellsAt = (c: GridCompany, q: number, metric: GridFilters["metric"] = "any"): GridCell[] =>
  rowsOf(metric).map((r) => c.rows[r][q]).filter((x): x is GridCell => Boolean(x));

export function filterCompanies(companies: GridCompany[], q: number, f: GridFilters, text: string, starredOnly: boolean): GridCompany[] {
  const t = text.trim().toLowerCase();
  return companies.filter((c) => {
    if (starredOnly && !c.starred) return false;
    if (t && !`${c.symbol ?? ""} ${c.name} ${c.sector ?? ""}`.toLowerCase().includes(t)) return false;
    if (f.sector && c.sector !== f.sector) return false;
    const cells = cellsAt(c, q, f.metric);
    if (f.figuresOnly && !cells.some((x) => x.text)) return false;
    if (f.changes.length && !cells.some((x) => x.change && f.changes.includes(x.change))) return false;
    if (f.metric !== "any" && !f.changes.length && !f.figuresOnly && !cells.length) return false;
    return true;
  });
}

export type SortKey = "az" | "za" | "raised" | "lowered" | "recent" | `${GridRow}:${number}`;

/** Levels in % sort above changes in basis points, and those above amounts: a 20% margin and "+100 bps" are not the same scale. */
function size(cell: GridCell | null): [number, number] | null {
  if (!cell?.figure || !cell.text) return null;
  const rank = cell.figure.unit === "pct" ? 2 : cell.figure.unit === "bps" ? 1 : 0;
  return [rank, (cell.figure.low + cell.figure.high) / 2];
}

export const score = (c: GridCompany, q: number, change: GridChange) => cellsAt(c, q).filter((x) => x.change === change).length;

export function sortCompanies(companies: GridCompany[], key: SortKey, q: number): GridCompany[] {
  const az = (a: GridCompany, b: GridCompany) => a.name.localeCompare(b.name, "en", { sensitivity: "base" });
  const out = [...companies];
  if (key === "za") return out.sort((a, b) => az(b, a));
  if (key === "raised") return out.sort((a, b) => score(b, q, "raised") - score(b, q, "lowered") - score(a, q, "raised") + score(a, q, "lowered") || az(a, b));
  if (key === "lowered") return out.sort((a, b) => score(b, q, "lowered") - score(b, q, "raised") - score(a, q, "lowered") + score(a, q, "raised") || az(a, b));
  if (key === "recent") {
    const last = (c: GridCompany) => c.calls.reduce((m, x) => (x?.published_at && x.published_at > m ? x.published_at : m), "");
    return out.sort((a, b) => last(b).localeCompare(last(a)) || az(a, b));
  }
  if (key.includes(":")) {
    const [row, at] = key.split(":") as [GridRow, string];
    return out.sort((a, b) => {
      const x = size(a.rows[row][Number(at)]), y = size(b.rows[row][Number(at)]);
      if (!x || !y) return x ? -1 : y ? 1 : az(a, b);          // nothing said goes last
      return y[0] - x[0] || y[1] - x[1] || az(a, b);
    });
  }
  return out.sort(az);
}

/** The colour of a company's edge: how its latest shown call went overall. */
export function direction(c: GridCompany, q: number): "up" | "down" | "mixed" | "flat" {
  const up = score(c, q, "raised"), down = score(c, q, "lowered");
  return up && down ? "mixed" : up ? "up" : down ? "down" : "flat";
}

export interface GridSummary {
  counts: Record<GridRow, Record<GridChange, number>>;
  companies: Record<GridChange, { company: GridCompany; cells: { row: GridRow; cell: GridCell }[] }[]>;
  spoke: number;                   // companies with a figure in this quarter
  read: number;                    // companies whose call of this quarter was read
  silent: GridCompany[];           // read, but no company-wide figure for sales, margin or profit
}

export function summarise(companies: GridCompany[], q: number): GridSummary {
  const none = () => ({ raised: 0, lowered: 0, maintained: 0, new: 0 });
  const out: GridSummary = { counts: { sales: none(), margin: none(), profit: none() }, companies: { raised: [], lowered: [], maintained: [], new: [] }, spoke: 0, read: 0, silent: [] };
  for (const c of companies) {
    if (!c.calls[q]?.read) continue;
    out.read += 1;
    if (cellsAt(c, q).some((x) => x.text)) out.spoke += 1;
    else out.silent.push(c);
    for (const { key } of CHANGES) {
      const cells = ROWS.flatMap(({ key: row }) => { const cell = c.rows[row][q]; return cell?.change === key ? [{ row, cell }] : []; });
      for (const x of cells) out.counts[x.row][key] += 1;
      if (cells.length) out.companies[key].push({ company: c, cells });
    }
  }
  for (const { key } of CHANGES) out.companies[key].sort((a, b) => b.cells.length - a.cells.length || a.company.name.localeCompare(b.company.name));
  return out;
}

/** The latest quarter for which any call in the list has been read. */
export const latestRead = (d: GuidanceGridData) => {
  for (let q = d.quarters.length - 1; q >= 0; q--) if (d.companies.some((c) => c.calls[q]?.read)) return q;
  return d.quarters.length - 1;
};
