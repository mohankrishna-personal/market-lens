/**
 * The arithmetic behind the P/E and P/B bands on the price chart. A band line is
 * `close at the month's reading / that month's multiple` (the per-share figure) times the
 * multiple's mean or a standard-deviation level, held flat to the next reading. The last test
 * runs the real ITC payloads (prices and valuation history captured from the backend).
 */
import { describe, expect, it } from "vitest";
import { bandBase, bandLines, type BandLine } from "@/components/PriceChart";
import prices from "@/pages/company/__fixtures__/prices.json";
import valuation from "@/pages/company/__fixtures__/valuation_itc.json";

const BAND = { mean: 20, low1: 15, high1: 25, low2: 10, high2: 30 };

/** Daily bars: Mon-Fri sessions around three month ends. */
const bars = {
  t: ["2026-08-27", "2026-08-28", "2026-08-31", "2026-09-01", "2026-09-29", "2026-09-30", "2026-10-01", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"],
  c: [98, 99, 100, 101, 118, 120, 121, 88, 90, 91, 92],
};
const line = (lines: BandLine[], level: BandLine["level"]) => lines.find((l) => l.level === level);

describe("bandBase", () => {
  it("is the close on the reading's date divided by the multiple, held flat until the next reading and on to the last bar", () => {
    const base = bandBase([{ d: "2026-08-31", v: 20 }, { d: "2026-09-30", v: 24 }, { d: "2026-10-30", v: 15 }], bars);
    expect(base).toEqual([null, null, 5, 5, 5, 5, 5, 5, 6, 6, 6]);        // 100/20, 120/24, 90/15
  });

  it("matches a reading to the latest bar on or before its date", () => {
    // 2026-09-05 is a Saturday: the latest bar is 2026-09-01 (close 101).
    const base = bandBase([{ d: "2026-09-05", v: 10.1 }], bars);
    expect(base.slice(0, 3)).toEqual([null, null, null]);
    expect(base[3]).toBeCloseTo(10, 10);
    expect(base[4]).toBeCloseTo(10, 10);
  });

  it("skips readings with no bar: before the first bar, or with only a stale bar to lean on", () => {
    expect(bandBase([{ d: "2026-07-31", v: 20 }], bars).every((v) => v === null)).toBe(true);
    // The latest bar on or before 2026-09-25 is 2026-09-01, 24 days earlier: too old to stand for that date.
    expect(bandBase([{ d: "2026-09-25", v: 20 }], bars).every((v) => v === null)).toBe(true);
  });

  it("skips non-positive multiples and missing or non-positive closes, and never divides by zero", () => {
    const points = [{ d: "2026-08-31", v: 20 }, { d: "2026-09-30", v: 0 }, { d: "2026-10-30", v: -4 }];
    const base = bandBase(points, bars);
    // August's figure carries through September (the month after its own) and then stops: no reading stands behind October.
    expect(base).toEqual([null, null, 5, 5, 5, 5, null, null, null, null, null]);
    const holes = { t: bars.t, c: [98, 99, null, 101, 118, 0, 121, 88, 90, 91, 92] };
    const withHoles = bandBase([{ d: "2026-08-31", v: 20 }, { d: "2026-09-30", v: 24 }], holes);
    expect(withHoles[1]).toBeCloseTo(99 / 20, 10);                         // 31 Aug has no close: the bar before it is used
    expect(withHoles[5]).toBeCloseTo(99 / 20, 10);                         // 30 Sep closed at 0: skipped, the earlier figure holds
    for (const v of [...base, ...withHoles]) expect(v === null || Number.isFinite(v)).toBe(true);
  });

  it("does not carry a figure past the month after its reading", () => {
    const base = bandBase([{ d: "2026-08-31", v: 20 }, { d: "2026-10-30", v: 15 }], bars);
    expect(base).toEqual([null, null, 5, 5, 5, 5, null, null, 6, 6, 6]);  // September has no reading: October is blank until its own
  });

  it("takes the later reading when two fall on one bar, whatever order they arrive in", () => {
    const weekly = { t: ["2026-11-20", "2026-11-27", "2026-12-04"], c: [100, 110, 120] };
    // 28 and 30 November both lean on the bar of 27 November.
    expect(bandBase([{ d: "2026-11-30", v: 11 }, { d: "2026-11-28", v: 22 }], weekly)).toEqual([null, 10, 10]);
  });

  it("returns one null per bar when there is nothing to work with", () => {
    expect(bandBase([], bars)).toEqual(bars.t.map(() => null));
    expect(bandBase([{ d: "2026-08-31", v: 20 }], { t: [], c: [] })).toEqual([]);
    expect(bandBase([{ d: "not a date", v: 20 }], bars).every((v) => v === null)).toBe(true);
  });
});

describe("bandLines", () => {
  it("draws the mean and the levels 1 and 2 SD either side as the per-share figure times each multiple", () => {
    const lines = bandLines([{ d: "2026-08-31", v: 20 }, { d: "2026-09-30", v: 24 }, { d: "2026-10-30", v: 15 }], bars, BAND);
    expect(lines.map((l) => l.level)).toEqual(["high2", "high1", "mean", "low1", "low2"]);
    expect(lines.map((l) => l.multiple)).toEqual([30, 25, 20, 15, 10]);
    expect(line(lines, "mean")?.values).toEqual([null, null, 100, 100, 100, 100, 100, 100, 120, 120, 120]);
    expect(line(lines, "high1")?.values).toEqual([null, null, 125, 125, 125, 125, 125, 125, 150, 150, 150]);
    expect(line(lines, "low2")?.values).toEqual([null, null, 50, 50, 50, 50, 50, 50, 60, 60, 60]);
    for (const l of lines) expect(l.values).toHaveLength(bars.t.length);
  });

  it("leaves out a level that is missing or not positive", () => {
    const lines = bandLines([{ d: "2026-08-31", v: 20 }], bars, { mean: 8, low1: 3, high1: 13, low2: -2, high2: null });
    expect(lines.map((l) => l.level)).toEqual(["high1", "mean", "low1"]);
  });

  it("draws nothing without a positive mean or without a usable reading", () => {
    expect(bandLines([{ d: "2026-08-31", v: 20 }], bars, { mean: null, low1: null, high1: null, low2: null, high2: null })).toEqual([]);
    expect(bandLines([{ d: "2026-08-31", v: 20 }], bars, { ...BAND, mean: 0 })).toEqual([]);
    expect(bandLines([{ d: "2025-01-31", v: 20 }], bars, BAND)).toEqual([]);
    expect(bandLines([], bars, BAND)).toEqual([]);
  });

  it("works on the real ITC prices and valuation history", () => {
    const pe = valuation.bands.find((b) => b.key === "pe");
    if (!pe) throw new Error("the fixture has no P/E band");
    const lines = bandLines(pe.points, { t: prices.t, c: prices.c }, pe);
    expect(lines.map((l) => l.level)).toEqual(["high2", "high1", "mean", "low1", "low2"]);
    const mean = line(lines, "mean")?.values ?? [];
    const last = prices.t.length - 1;
    const reading = pe.points[pe.points.length - 1];
    expect(reading.d).toBe(prices.t[last]);                                // the latest reading is the latest session
    // Valued at its average P/E instead of today's, the share would stand at close x mean / today's P/E.
    expect(mean[last]).toBeCloseTo(((prices.c[last] as number) / reading.v) * pe.mean, 8);
    // The first reading inside these bars is 29 May 2026; before it there is nothing to draw.
    const first = prices.t.indexOf("2026-05-29");
    expect(first).toBeGreaterThan(0);
    expect(mean.slice(0, first).every((v) => v === null)).toBe(true);
    expect(mean.slice(first).every((v) => typeof v === "number" && Number.isFinite(v) && v > 0)).toBe(true);
    // Flat between readings: every session of June before the 30th carries May's level.
    const june = prices.t.map((d, i) => (d > "2026-05-29" && d < "2026-06-30" ? i : -1)).filter((i) => i >= 0);
    expect(june.length).toBeGreaterThan(10);
    for (const i of june) expect(mean[i]).toBe(mean[first]);
    // The five lines keep their order at every bar.
    const [h2, h1, , l1, l2] = lines.map((l) => l.values[last] as number);
    expect(h2).toBeGreaterThan(h1);
    expect(h1).toBeGreaterThan(mean[last] as number);
    expect(mean[last] as number).toBeGreaterThan(l1);
    expect(l1).toBeGreaterThan(l2);
  });
});
