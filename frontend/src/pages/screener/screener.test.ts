import { describe, expect, it } from "vitest";
import { completionAt, tokenAt } from "@/components/QueryEditor";
import type { CustomRatio, ScreenerField } from "@/lib/types";
import { type Group, type Rule, toQuery } from "./VisualBuilder";

function field(key: string, name: string, extra: Partial<ScreenerField> = {}): ScreenerField {
  return { key, name, category: "Test", unit: "pct", description: `${name} meaning`, formula_id: null, aliases: [], kind: "number", available: true, note: "", default_column: false, ...extra };
}

const FIELDS: ScreenerField[] = [
  field("roce", "ROCE", { aliases: ["Return on capital employed"] }),
  field("roe", "ROE", { aliases: ["Return on equity"] }),
  field("roce_3y", "ROCE 3Years"),
  field("debt_to_equity", "Debt to equity", { unit: "x", aliases: ["D/E"] }),
  field("market_cap", "Market Cap", { unit: "INR_CR", aliases: ["Mcap"] }),
  field("sales", "Sales", { unit: "INR_CR", aliases: ["Revenue"] }),
  field("sales_growth", "Sales growth"),
  field("pe", "P/E", { unit: "x", aliases: ["PE", "Price to earning"] }),
  field("pb", "P/B", { unit: "x" }),
  field("high_52w", "52w High", { unit: "INR" }),
  field("sector", "Sector", { unit: "text", kind: "text" }),
  field("promoter_holding", "Promoter holding", { available: false, note: "Arrives in Phase 2." }),
];
const CUSTOM: CustomRatio[] = [{ id: 1, name: "Mcap to sales", expression: "Market Cap / Sales", description: null }];
const labels = (text: string, caret = text.length) => completionAt(text, caret, FIELDS, CUSTOM)?.items.map((i) => i.label) ?? [];

describe("query autocomplete", () => {
  it("suggests fields by name prefix, best match first", () => {
    const c = completionAt("RO", 2, FIELDS, CUSTOM)!;
    expect(c.from).toBe(0);
    expect(c.items.map((i) => i.label).slice(0, 2)).toEqual(["ROE", "ROCE"]);
    expect(labels("roc")[0]).toBe("ROCE");
  });

  it("matches aliases and later words", () => {
    expect(labels("return on cap")).toContain("ROCE");
    expect(labels("equity")).toContain("Debt to equity");
    expect(labels("mcap")).toEqual(expect.arrayContaining(["Market Cap", "Mcap to sales"]));
  });

  it("completes the operand after an operator or keyword, not the whole line", () => {
    const text = "ROCE > 20 AND Deb";
    const c = completionAt(text, text.length, FIELDS, CUSTOM)!;
    expect(c.items[0].label).toBe("Debt to equity");
    expect(text.slice(c.from, c.to)).toBe("Deb");
    const arith = "Market Cap / Sa";
    const d = completionAt(arith, arith.length, FIELDS, CUSTOM)!;
    expect(arith.slice(d.from, d.to)).toBe("Sa");
    expect(d.items.map((i) => i.label)).toContain("Sales");
  });

  it("handles names with a slash or a leading digit", () => {
    expect(labels("P/")).toEqual(expect.arrayContaining(["P/E", "P/B"]));
    expect(labels("52w")).toContain("52w High");
  });

  it("stays quiet while a number or quoted text is being typed", () => {
    expect(completionAt("ROCE > 2", 8, FIELDS, CUSTOM)).toBeNull();
    expect(completionAt("ROCE > 20.5", 11, FIELDS, CUSTOM)).toBeNull();
    expect(completionAt("Sector = 'En", 12, FIELDS, CUSTOM)).toBeNull();
    expect(completionAt("", 0, FIELDS, CUSTOM)).toBeNull();
  });

  it("offers AND / OR after a finished value and replaces only the typed letters", () => {
    const text = "ROCE > 20 a";
    const c = completionAt(text, text.length, FIELDS, CUSTOM)!;
    expect(c.items.map((i) => i.label)).toEqual(["AND"]);
    expect(text.slice(c.from, c.to)).toBe("a");
    expect(labels("Sector = 'Energy' o")).toEqual(["OR"]);
    expect(labels("ROCE > ROE an")).toEqual(["AND"]);
  });

  it("shows fields that arrive later as unavailable, never as usable", () => {
    const item = completionAt("Promoter", 8, FIELDS, CUSTOM)!.items[0];
    expect(item.label).toBe("Promoter holding");
    expect(item.available).toBe(false);
    expect(item.detail).toContain("Phase 2");
  });

  it("after a complete field and a space, offers only longer names", () => {
    expect(labels("ROCE ")).toEqual(["ROCE 3Years"]);
    expect(labels("Sales ")).toEqual(["Sales growth"]);
  });
});

describe("error token", () => {
  it("covers the misspelt name only", () => {
    expect(tokenAt("ROCEE > 20", 0)).toEqual({ from: 0, to: 5 });
    expect(tokenAt("Market Capp / Sales", 0)).toEqual({ from: 0, to: 11 });
    expect(tokenAt("ROE > 1 AND Debt too equity < 1", 12)).toEqual({ from: 12, to: 27 });
    expect(tokenAt("ROCE > ", 7)).toEqual({ from: 7, to: 7 });
  });
});

describe("visual builder", () => {
  const rule = (f: string, op: string, value: string): Rule =>
    ({ kind: "rule", id: `${f}${op}${value}`, field: f, op, rhs: "value", value, rhsField: "" });

  it("writes nested AND / OR groups with brackets and NOT", () => {
    const tree: Group = {
      kind: "group", id: "root", join: "AND", not: false,
      items: [
        rule("Market Cap", ">", "500"),
        { kind: "group", id: "g1", join: "OR", not: false, items: [rule("ROCE", ">", "20"), rule("ROE", ">", "18")] },
        { kind: "group", id: "g2", join: "AND", not: true, items: [rule("Debt to equity", ">", "1")] },
      ],
    };
    expect(toQuery(tree, FIELDS)).toBe("Market Cap > 500 AND (ROCE > 20 OR ROE > 18) AND NOT (Debt to equity > 1)");
  });

  it("leaves out unfinished conditions and quotes text values", () => {
    const tree: Group = {
      kind: "group", id: "root", join: "AND", not: false,
      items: [
        rule("", ">", "5"),
        rule("ROCE", ">", ""),
        rule("ROCE", ">", "abc"),
        rule("Sector", "=", "Energy"),
        { kind: "rule", id: "ff", field: "ROCE", op: ">", rhs: "field", value: "", rhsField: "ROE" },
        { kind: "group", id: "empty", join: "OR", not: false, items: [rule("", ">", "")] },
      ],
    };
    expect(toQuery(tree, FIELDS)).toBe("Sector = 'Energy' AND ROCE > ROE");
    expect(toQuery({ kind: "group", id: "r", join: "AND", not: false, items: [] }, FIELDS)).toBe("");
  });
});
