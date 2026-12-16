import { describe, expect, it } from "vitest";
import { cagr, DASH, fmtCount, fmtCrore, fmtDate, fmtNumber, fmtPct, fmtPrice, fmtStatement, fmtUnit, isNum, trend } from "./format";

describe("Indian number formatting", () => {
  it("groups as lakh and crore", () => {
    expect(fmtNumber(12345678, 0, "indian")).toBe("1,23,45,678");
    expect(fmtNumber(1234.5, 2, "indian")).toBe("1,234.50");
    expect(fmtNumber(12345678, 0, "international")).toBe("12,345,678");
  });

  it("formats rupee-crore amounts in both systems", () => {
    expect(fmtCrore(1234.56, "indian")).toBe("₹1,235 Cr");
    expect(fmtCrore(45.678, "indian")).toBe("₹45.68 Cr");
    expect(fmtCrore(1737172, "indian")).toBe("₹17.37 L Cr");
    expect(fmtCrore(1234.56, "international")).toBe("₹12.35 B");     // 1 crore = 10 million
    expect(fmtCrore(45, "international")).toBe("₹450.0 M");
    expect(fmtCrore(1737172, "international")).toBe("₹17.37 T");
  });

  it("formats share counts", () => {
    expect(fmtCount(8438357, "indian")).toBe("84.38 L");
    expect(fmtCount(13532472634, "indian")).toBe("1,353.25 Cr");
    expect(fmtCount(8438357, "international")).toBe("8.44 M");
    expect(fmtCount(950, "indian")).toBe("950");
  });

  it("formats prices, percentages and statements", () => {
    expect(fmtPrice(1283.7, "indian")).toBe("₹1,283.70");
    expect(fmtPct(12.345)).toBe("12.3%");
    expect(fmtPct(-3.21, 2, true)).toBe("−3.21%");
    expect(fmtPct(3.21, 2, true)).toBe("+3.21%");
    expect(fmtStatement(1199033, "indian")).toBe("11,99,033");
    expect(fmtStatement(12.345, "indian")).toBe("12.35");
    expect(fmtStatement(100, "international")).toBe("1,000");        // crore -> million
  });
});

describe("missing data", () => {
  it("is always a dash, never 0, NaN or Infinity", () => {
    for (const bad of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY]) {
      expect(fmtNumber(bad as number)).toBe(DASH);
      expect(fmtCrore(bad as number)).toBe(DASH);
      expect(fmtPct(bad as number)).toBe(DASH);
      expect(fmtPrice(bad as number)).toBe(DASH);
      expect(fmtCount(bad as number)).toBe(DASH);
      expect(fmtStatement(bad as number)).toBe(DASH);
      for (const unit of ["pct", "x", "INR_CR", "INR", "days", "score", "count"]) expect(fmtUnit(bad as number, unit)).toBe(DASH);
    }
    expect(isNum(0)).toBe(true);
    expect(fmtUnit(0, "pct")).toBe("0.0%");                           // a real zero is shown as zero
  });
});

describe("units", () => {
  it("picks the right presentation for each unit", () => {
    expect(fmtUnit(21.163, "x")).toBe("21.16");
    expect(fmtUnit(36.5, "days")).toBe("37");
    expect(fmtUnit(87, "score")).toBe("87");
    expect(fmtUnit(1, "flag")).toBe("Yes");
    expect(fmtUnit(0, "flag")).toBe("No");
    expect(fmtUnit(245310.5, "INR_CR", "indian")).toBe("₹2.45 L Cr");
  });
});

describe("dates and direction", () => {
  it("formats ISO dates without time-zone drift", () => {
    expect(fmtDate("2026-12-14")).toBe("14 Dec 2026");
    expect(fmtDate("2026-03-31", false)).toBe("31 Mar");
    expect(fmtDate(null)).toBe(DASH);
  });
  it("classifies direction", () => {
    expect(trend(1.2)).toBe("up");
    expect(trend(-0.1)).toBe("down");
    expect(trend(0)).toBe("flat");
    expect(trend(null)).toBe("flat");
  });
});

describe("measure tool", () => {
  it("computes CAGR only for spans of a year or more", () => {
    expect(cagr(100, 200, 365 * 5)).toBeCloseTo(14.88, 1);
    expect(cagr(100, 121, 730.5)).toBeCloseTo(10, 1);
    expect(cagr(100, 150, 200)).toBeNull();
    expect(cagr(0, 150, 800)).toBeNull();
  });
});

describe("negative rupee amounts", () => {
  it("put the minus sign before the rupee symbol", () => {
    expect(fmtPrice(-4.06, "indian")).toBe("-₹4.06");
    expect(fmtCrore(-1234, "indian")).toBe("-₹1,234 Cr");
    expect(fmtCrore(-250000, "indian")).toBe("-₹2.50 L Cr");
  });
});
