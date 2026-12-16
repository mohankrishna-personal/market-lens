import { useRef } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DASH, fmtNumber, fmtStatement, fmtUnit, isNum, statementUnit } from "@/lib/format";
import { useSettings } from "@/lib/settings";
import { ChartShareButton, type ChartShareInfo } from "./ShareMenu";

interface Point {
  label: string;
  v: number | null;
}

function axisTick(v: number, unit: string): string {
  if (unit === "pct") return `${fmtNumber(v, Math.abs(v) >= 10 ? 0 : 1, "international")}%`;
  if (unit === "INR_CR") return fmtStatement(v);
  return fmtNumber(v, Math.abs(v) >= 100 ? 0 : Math.abs(v) >= 10 ? 1 : 2);
}

function valueText(v: number | null, unit: string): string {
  if (!isNum(v)) return DASH;
  if (unit === "INR_CR") return `${fmtStatement(v)} (${statementUnit()})`;
  return fmtUnit(v, unit);
}

function ChartTip({ active, payload, title, unit }: { active?: boolean; payload?: { payload?: Point }[]; title: string; unit: string }) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="text-muted">{title} · {p.label}</div>
      <div className="num font-semibold text-ink">{valueText(p.v, unit)}</div>
    </div>
  );
}

/**
 * One statement row or ratio across periods. A single series, so a single colour (slot 1) and
 * no legend; the title names it. Missing periods are left as gaps, never drawn as zero.
 * `share` adds a small button that shares the chart as a picture or a PDF, with its source and date.
 */
export function FinChart({ title, unit, labels, values, kind = "bar", height = 190, share }: {
  title: string; unit: string; labels: string[]; values: (number | null)[]; kind?: "bar" | "line"; height?: number; share?: ChartShareInfo;
}) {
  useSettings();
  const box = useRef<HTMLDivElement>(null);
  const data: Point[] = labels.map((label, i) => ({ label, v: isNum(values[i]) ? (values[i] as number) : null }));
  const present = data.filter((d) => d.v !== null);
  if (present.length === 0) {
    return <div className="flex items-center justify-center text-[12px] text-muted" style={{ height }}>No values to chart for {title}.</div>;
  }
  const hasNegative = present.some((d) => (d.v as number) < 0);
  const missing = data.length - present.length;
  const common = {
    data,
    margin: { top: 8, right: 10, bottom: 0, left: 4 },
  };
  const axes = (
    <>
      <CartesianGrid stroke="var(--grid)" vertical={false} />
      <XAxis dataKey="label" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }} interval="preserveStartEnd" minTickGap={8} />
      <YAxis width={58} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={(v: number) => axisTick(v, unit)} />
      {hasNegative ? <ReferenceLine y={0} stroke="var(--border-strong)" /> : null}
      <Tooltip cursor={{ fill: "var(--surface-2)", stroke: "var(--border-strong)" }} content={<ChartTip title={title} unit={unit} />} isAnimationActive={false} />
    </>
  );
  const caption = `${title}${unit === "INR_CR" ? `, ${statementUnit()}` : unit === "pct" ? ", %" : unit === "days" ? ", days" : unit === "INR" ? ", Rs" : ""}`
    + (missing ? ` · ${missing} period${missing > 1 ? "s" : ""} not available (left blank)` : "");
  return (
    <figure className="m-0">
      <div ref={box} style={{ height }} role="img" aria-label={`${title} by period`}>
        <ResponsiveContainer width="100%" height="100%">
          {kind === "line" ? (
            <LineChart {...common}>
              {axes}
              <Line type="linear" dataKey="v" stroke="var(--s1)" strokeWidth={2} dot={{ r: 3, fill: "var(--s1)", stroke: "var(--surface)", strokeWidth: 2 }}
                activeDot={{ r: 4.5 }} connectNulls={false} isAnimationActive={false} />
            </LineChart>
          ) : (
            <BarChart {...common} barCategoryGap="22%">
              {axes}
              <Bar dataKey="v" fill="var(--s1)" radius={[3, 3, 0, 0]} maxBarSize={38} isAnimationActive={false} />
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-1 flex items-center justify-between gap-2 text-[10.5px] text-faint">
        <span>{caption}</span>
        {share ? <ChartShareButton target={box} info={{ ...share, caption: share.caption ?? caption }} /> : null}
      </figcaption>
    </figure>
  );
}
