import { ColorType, createChart, CrosshairMode, LineSeries, LineStyle, type Time } from "lightweight-charts";
import { useEffect, useRef } from "react";
import { DASH, fmtNumber, isNum } from "@/lib/format";
import { useThemeVersion } from "@/lib/hooks";
import { cn, cssVar } from "@/lib/utils";
import type { IndicatorLine, IndicatorSeries } from "./types";

/** Series colour slots for my indicators: --s1 is the close, then --s2 … --s8 in turn. */
export function slotFor(index: number): string {
  return `--s${2 + (index % 7)}`;
}

function lineData(t: string[], values: (number | null)[], gaps = false) {
  const out: ({ time: Time; value: number } | { time: Time })[] = [];
  for (let i = 0; i < t.length && i < values.length; i++) {
    const v = values[i];
    if (isNum(v)) out.push({ time: t[i] as Time, value: v });
    else if (gaps) out.push({ time: t[i] as Time });
  }
  return out;
}

export function hasValues(s: IndicatorSeries): boolean {
  return !s.reason && s.lines.some((l) => l.values.some((v) => isNum(v)));
}

function lastValue(line: IndicatorLine): number | null {
  for (let i = line.values.length - 1; i >= 0; i--) if (isNum(line.values[i])) return line.values[i];
  return null;
}

function lineColor(line: IndicatorLine, slot: string): string {
  return line.tone === "up" ? cssVar("--up-fill") : line.tone === "down" ? cssVar("--down-fill") : cssVar(slot);
}

const VISIBLE: Record<string, number> = { D: 260, W: 156, M: 120 };

/**
 * The close with my saved indicators drawn on it (TradingView Lightweight Charts). Indicators that live on the
 * price (averages, bands, Supertrend, VWAP) share the price pane; RSI, ATR and ADX each get their own pane with
 * their guide lines. The values come from the backend's calculation library; nothing is computed here.
 */
export function IndicatorChart({ t, close, indT, series, slots, tf, label }: {
  t: string[]; close: (number | null)[]; indT: string[]; series: IndicatorSeries[]; slots: Record<number, string>; tf: string; label: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const theme = useThemeVersion();
  const drawn = series.filter(hasValues);
  const ownPanes = drawn.filter((s) => s.pane === "own").length;
  const height = 320 + ownPanes * 120;

  useEffect(() => {
    const el = box.current;
    if (!el || t.length === 0) return;
    const c = {
      surface: cssVar("--surface"), text: cssVar("--text-muted"), faint: cssVar("--text-faint"), grid: cssVar("--grid"),
      border: cssVar("--border"), borderStrong: cssVar("--border-strong"),
    };
    const chart = createChart(el, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: c.surface }, textColor: c.text, fontSize: 11,
        fontFamily: getComputedStyle(document.body).fontFamily, attributionLogo: true,
        panes: { separatorColor: c.border, separatorHoverColor: c.borderStrong, enableResize: true },
      },
      grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
      rightPriceScale: { borderColor: c.border },
      timeScale: { borderColor: c.border, rightOffset: 3, minBarSpacing: 0.4 },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: c.borderStrong, labelBackgroundColor: c.faint },
        horzLine: { color: c.borderStrong, labelBackgroundColor: c.faint },
      },
      localization: { locale: "en-IN", dateFormat: "dd MMM yyyy" },
    });
    const fmt2 = { type: "custom" as const, minMove: 0.01, formatter: (v: number) => fmtNumber(v, 2) };
    chart.addSeries(LineSeries, { color: cssVar("--s1"), lineWidth: 2, priceLineVisible: false, title: "Close", priceFormat: fmt2 }, 0)
      .setData(lineData(t, close));
    let pane = 1;
    for (const s of drawn) {
      const p = s.pane === "price" ? 0 : pane++;
      const slot = slots[s.id] ?? "--s2";
      s.lines.forEach((line, i) => {
        const ls = chart.addSeries(LineSeries, {
          color: lineColor(line, slot), lineWidth: line.style === "thin" || (p === 0 && s.lines.length > 1) ? 1 : 2,
          lineStyle: line.style === "dotted" ? LineStyle.Dotted : LineStyle.Solid, priceLineVisible: false,
          lastValueVisible: p !== 0, title: p !== 0 && i === 0 ? s.name : "", priceFormat: fmt2, crosshairMarkerVisible: !line.gaps,
        }, p);
        ls.setData(lineData(indT, line.values, Boolean(line.gaps)));
        if (i === 0) {
          for (const g of s.guides) ls.createPriceLine({ price: g, color: c.faint, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: "" });
        }
      });
    }
    chart.panes().forEach((pn, i) => pn.setStretchFactor(i === 0 ? 4 : 1.4));
    const n = t.length;
    const show = VISIBLE[tf] ?? n;
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - show) - 0.5, to: n - 1 + 3 });
    return () => chart.remove();
    // `drawn` is derived from `series`; the chart is rebuilt when the data, the colours or the theme change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [t, close, indT, series, slots, tf, theme]);

  return (
    <figure className="m-0">
      <div ref={box} style={{ height }} role="img" aria-label={label} />
      <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-muted">
        <span className="flex items-center gap-1.5"><span className="inline-block h-0.5 w-3.5 rounded" style={{ background: "var(--s1)" }} />Close</span>
        {series.map((s) => (
          <span key={s.id} className={cn("flex items-center gap-1.5", !hasValues(s) && "text-faint")}>
            <span className="inline-block h-0.5 w-3.5 rounded" style={{ background: `var(${slots[s.id] ?? "--s2"})` }} />
            <span className="text-ink">{s.name}</span>
            {hasValues(s)
              ? <span className="num">latest {s.lines.map((l) => { const v = lastValue(l); return isNum(v) ? fmtNumber(v, 2) : DASH; }).join(" / ")}</span>
              : <span title={s.reason ?? undefined}>{DASH} {s.reason ?? "no values"}</span>}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}
