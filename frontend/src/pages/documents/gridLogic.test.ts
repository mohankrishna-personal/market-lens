import { describe, expect, it } from "vitest";
import { countFilters, direction, filterCompanies, latestRead, NO_FILTERS, sortCompanies, summarise } from "./gridLogic";
import type { GridCell, GridChange, GridCompany, GuidanceGridData } from "./types";

const cell = (text: string, change: GridChange | null, low = 0, unit = "pct") => ({ text, change, others: [], statements: [], figure: text ? { low, high: low, unit, bound: null } : null }) as unknown as GridCell;
const company = (name: string, sales: (GridCell | null)[], margin: (GridCell | null)[] = [null, null], over: Partial<GridCompany> = {}): GridCompany => ({
  isin: name, symbol: name.toUpperCase(), name, sector: "Pharma", starred: false, none_on: null, read: 2, unread: 0,
  calls: [{ doc_id: "a", published_at: "2026-08-01", read: true }, { doc_id: "b", published_at: "2026-11-01", read: true }],
  rows: { sales, margin, profit: [null, null] }, ...over,
});

const up = company("Alpha", [cell("20%", null, 20), cell(">30%", "raised", 30)], [null, cell("+100 bps", "raised", 100, "bps")]);
const mixed = company("Beta", [cell("40%", null, 40), cell("30-35%", "lowered", 32)], [null, cell("12%", "raised", 12)], { sector: "Materials", starred: true });
const silent = company("Gamma", [cell("10%", null, 10), null]);
const words = company("Delta", [null, cell("", null)]);
const unread = company("Epsilon", [cell("15%", null, 15), null], [null, null], { calls: [{ doc_id: "a", published_at: "2026-08-01", read: true }, { doc_id: "b", published_at: "2026-11-01", read: false }] });
const all = [mixed, up, unread, silent, words];
const names = (x: GridCompany[]) => x.map((c) => c.name);

describe("guidance grid: filters", () => {
  it("filters on the chosen quarter, a metric, a sector, the shortlist and text", () => {
    expect(names(filterCompanies(all, 1, { ...NO_FILTERS, changes: ["lowered"] }, "", false))).toEqual(["Beta"]);
    expect(names(filterCompanies(all, 0, { ...NO_FILTERS, changes: ["lowered"] }, "", false))).toEqual([]);
    expect(names(filterCompanies(all, 1, { ...NO_FILTERS, changes: ["raised"], metric: "sales" }, "", false))).toEqual(["Alpha"]);
    expect(names(filterCompanies(all, 1, { ...NO_FILTERS, changes: ["raised"] }, "", false))).toEqual(["Beta", "Alpha"]);
    expect(names(filterCompanies(all, 1, { ...NO_FILTERS, figuresOnly: true }, "", false))).toEqual(["Beta", "Alpha"]);        // words alone are not a figure
    expect(names(filterCompanies(all, 1, { ...NO_FILTERS, sector: "Materials" }, "", false))).toEqual(["Beta"]);
    expect(names(filterCompanies(all, 1, NO_FILTERS, "", true))).toEqual(["Beta"]);
    expect(names(filterCompanies(all, 1, NO_FILTERS, " gam", false))).toEqual(["Gamma"]);
    expect(countFilters({ changes: ["raised", "new"], metric: "sales", sector: "", figuresOnly: true })).toBe(3);
  });
});

describe("guidance grid: sorting", () => {
  it("sorts by name, by change and by a column, with nothing said last", () => {
    expect(names(sortCompanies(all, "az", 1))).toEqual(["Alpha", "Beta", "Delta", "Epsilon", "Gamma"]);
    expect(names(sortCompanies(all, "raised", 1))[0]).toBe("Alpha");
    expect(names(sortCompanies(all, "lowered", 1))[0]).toBe("Beta");
    expect(names(sortCompanies(all, "sales:0", 1))).toEqual(["Beta", "Alpha", "Epsilon", "Gamma", "Delta"]);
    expect(names(sortCompanies(all, "margin:1", 1)).slice(0, 2)).toEqual(["Beta", "Alpha"]);        // a 12% level before "+100 bps"
    expect(names(all)).toEqual(["Beta", "Alpha", "Epsilon", "Gamma", "Delta"]);                     // the original order is left alone
  });
});

describe("guidance grid: summary", () => {
  it("counts companies and figures of the quarter, and keeps unread calls out", () => {
    const s = summarise(all, 1);
    expect(s.read).toBe(4);
    expect(s.spoke).toBe(2);
    expect(names(s.silent)).toEqual(["Gamma", "Delta"]);
    expect(s.counts.sales).toEqual({ raised: 1, lowered: 1, maintained: 0, new: 0 });
    expect(s.companies.raised.map((x) => [x.company.name, x.cells.length])).toEqual([["Alpha", 2], ["Beta", 1]]);
    expect([direction(up, 1), direction(mixed, 1), direction(silent, 1)]).toEqual(["up", "mixed", "flat"]);
    expect(latestRead({ quarters: [{}, {}], companies: [unread] } as unknown as GuidanceGridData)).toBe(0);
  });
});
