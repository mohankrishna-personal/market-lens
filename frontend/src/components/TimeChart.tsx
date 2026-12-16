import { useRef } from "react";
import { Bar, BarChart, CartesianGrid, Cell, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DASH, fmtDate, isNum } from "@/lib/format";
import { useThemeVersion } from "@/lib/hooks";
import { cssVar } from "@/lib/utils";
import { ChartShareButton, type ChartShareInfo } from "./ShareMenu";

/** One line of a time chart. Colours are the fixed series slots, in order; text never wears them. */
export interface TimeSeriesDef {
  key: string;
  name: string;
  slot?: 1 | 2 | 3 | 4;
}

/** Any object with an ISO `date` and numeric fields, read by key. */
type Row = { date: string };
const val = (r: Row, key: string): unknown => (r as unknown as Record<string, unknown>)[key];

function shortDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "2-digit" });
}

function TipBox({ active, payload, label, series, fmt }: {
  active?: boolean; payload?: { dataKey?: string | number; value?: number | null }[]; label?: string;
  series: TimeSeriesDef[]; fmt: (v: number) => string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="mb-0.5 text-muted">{label ? fmtDate(label) : ""}</div>
      {series.map((s) => {
        const p = payload.find((x) => x.dataKey === s.key);
        const v = p?.value;
        return (
          <div key={s.key} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-muted">
              {series.length > 1 ? <span className="inline-block h-0.5 w-3 rounded" style={{ background: `var(--s${s.slot ?? 1})` }} /> : null}
              {s.name}
            </span>
            <span className="num font-semibold text-ink">{isNum(v) ? fmt(v) : DASH}</span>
          </div>
        );
      })}
    </div>
  );
}

/**
 * A date-indexed line chart with a crosshair tooltip. Gaps stay gaps (never drawn as zero). One y-axis only;
 * two series share it only when they share a unit. A legend appears for two or more series.
 * `share` adds a small button that shares the chart as a picture or a PDF, with its source and date.
 */
export function TimeChart({ rows, series, height = 180, fmt = (v) => v.toFixed(1), axisFmt, yDomain, refLines = [], bands = [], ariaLabel, share }: {
  rows: Row[]; series: TimeSeriesDef[]; height?: number; fmt?: (v: number) => string; axisFmt?: (v: number) => string; yDomain?: [number | "auto", number | "auto"];
  refLines?: { y: number; label?: string }[]; bands?: { from: number; to: number; tone: "up" | "down" }[]; ariaLabel: string; share?: ChartShareInfo;
}) {
  useThemeVersion();
  const box = useRef<HTMLDivElement>(null);
  const present = rows.some((r) => series.some((s) => isNum(val(r, s.key))));
  if (!present) return <div className="flex items-center justify-center text-[12px] text-muted" style={{ height }}>No values to chart yet.</div>;
  return (
    <figure className="m-0">
      <div ref={box} style={{ height }} role="img" aria-label={ariaLabel}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows as object[]} margin={{ top: 6, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            {bands.map((b) => (
              <ReferenceArea key={`${b.from}-${b.to}`} y1={b.from} y2={b.to} fill={b.tone === "up" ? "var(--up-soft)" : "var(--down-soft)"} fillOpacity={0.6} ifOverflow="hidden" />
            ))}
            <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false}
              axisLine={{ stroke: "var(--border)" }} minTickGap={36} />
            <YAxis width={48} domain={yDomain ?? ["auto", "auto"]} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false}
              tickFormatter={(v: number) => (axisFmt ?? fmt)(v)} />
            {refLines.map((r) => (
              <ReferenceLine key={r.y} y={r.y} stroke="var(--border-strong)" strokeDasharray="3 3"
                label={r.label ? { value: r.label, position: "insideTopLeft", fontSize: 10, fill: "var(--text-faint)" } : undefined} />
            ))}
            <Tooltip content={<TipBox series={series} fmt={fmt} />} cursor={{ stroke: "var(--border-strong)", strokeWidth: 1 }} isAnimationActive={false} />
            {series.map((s) => (
              <Line key={s.key} type="linear" dataKey={s.key} name={s.name} stroke={`var(--s${s.slot ?? 1})`} strokeWidth={2} dot={false}
                activeDot={{ r: 4, stroke: "var(--surface)", strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      {series.length > 1 || share ? (
        <figcaption className="mt-1 flex flex-wrap items-center gap-3 text-[11px] text-muted">
          {series.length > 1 ? series.map((s) => (
            <span key={s.key} className="flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-3.5 rounded" style={{ background: `var(--s${s.slot ?? 1})` }} />{s.name}
            </span>
          )) : null}
          {share ? (
            <ChartShareButton target={box} className="ml-auto"
              info={{ ...share, legend: share.legend ?? (series.length > 1 ? series.map((s) => ({ label: s.name, color: cssVar(`--s${s.slot ?? 1}`) })) : undefined) }} />
          ) : null}
        </figcaption>
      ) : null}
    </figure>
  );
}

/** Daily bars around zero: the sign sets the colour (up/down tokens), the tooltip prints the value. */
export function SignedBars({ rows, valueKey, name, height = 150, fmt, ariaLabel }: {
  rows: Row[]; valueKey: string; name: string; height?: number; fmt: (v: number) => string; ariaLabel: string;
}) {
  useThemeVersion();
  if (!rows.some((r) => isNum(val(r, valueKey)))) return <div className="flex items-center justify-center text-[12px] text-muted" style={{ height }}>No values yet.</div>;
  return (
    <div style={{ height }} role="img" aria-label={ariaLabel}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows as object[]} margin={{ top: 6, right: 8, bottom: 0, left: 0 }} barCategoryGap="18%">
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false}
            axisLine={{ stroke: "var(--border)" }} minTickGap={30} />
          <YAxis width={56} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={(v: number) => fmt(v)} />
          <ReferenceLine y={0} stroke="var(--border-strong)" />
          <Tooltip content={<TipBox series={[{ key: valueKey, name }]} fmt={fmt} />} cursor={{ fill: "var(--surface-2)" }} isAnimationActive={false} />
          <Bar dataKey={valueKey} radius={[3, 3, 3, 3]} maxBarSize={22} isAnimationActive={false}>
            {rows.map((r) => {
              const v = val(r, valueKey);
              return <Cell key={r.date} fill={isNum(v) && v < 0 ? "var(--down-fill)" : "var(--up-fill)"} />;
            })}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
