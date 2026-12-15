import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { DASH, fmtDate, fmtNumber, fmtPct, isNum } from "@/lib/format";
import type { CompareCompany, ComparePayload } from "@/lib/types";
import { SERIES } from "./shared";

type Prices = NonNullable<ComparePayload["prices"]>;
type Point = { d: string } & Record<string, string | number | null>;
interface LineDef {
  isin: string;
  symbol: string;
  color: string;
  dash: string | undefined;
  stroke: string;
  last: number | null;
}

function Stroke({ line, width = 22 }: { line: LineDef; width?: number }) {
  return (
    <svg width={width} height="6" viewBox={`0 0 ${width} 6`} aria-hidden className="shrink-0">
      <line x1="0" y1="3" x2={width} y2="3" stroke={line.color} strokeWidth="2" strokeDasharray={line.dash} />
    </svg>
  );
}

function PriceTip({ active, payload, lines }: { active?: boolean; payload?: { payload?: Point }[]; lines: LineDef[] }) {
  const p = active ? payload?.[0]?.payload : undefined;
  if (!p) return null;
  return (
    <div className="rounded-lg border border-line-strong bg-surface px-2.5 py-1.5 text-[12px] shadow-pop">
      <div className="text-muted">{fmtDate(p.d)}</div>
      <div className="grid grid-cols-[auto_auto] gap-x-3">
        {lines.map((l) => {
          const v = p[l.isin];
          return (
            <div key={l.isin} className="contents">
              <span className="flex items-center gap-1.5 text-ink"><Stroke line={l} width={16} />{l.symbol}</span>
              <span className="num text-right font-semibold text-ink">{isNum(v) ? fmtNumber(v, 1) : DASH}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/**
 * One year of adjusted closes, every company rebased to 100 on the first date they all traded.
 * A line keeps its column's colour and dash pattern, and the legend above names each one.
 */
export function PriceLines({ prices, companies }: { prices: ComparePayload["prices"]; companies: CompareCompany[] }) {
  if (!prices || prices.t.length === 0 || prices.series.length === 0) {
    return (
      <div className="py-6 text-center text-[12px] leading-snug text-muted">
        {companies.length > 1
          ? "There is no common price history to draw: these companies do not share enough trading days in the past year to put their prices on one scale."
          : "There is no price history to draw: too few sessions are loaded for the past year."}
      </div>
    );
  }
  return <Chart prices={prices} companies={companies} />;
}

function Chart({ prices, companies }: { prices: Prices; companies: CompareCompany[] }) {
  const lines: LineDef[] = [];
  const absent: CompareCompany[] = [];
  companies.forEach((c, i) => {
    const s = prices.series.find((x) => x.isin === c.isin);
    if (!s) {
      absent.push(c);
      return;
    }
    const style = SERIES[i % SERIES.length];
    const last = [...s.values].reverse().find((v) => isNum(v));
    lines.push({ isin: c.isin, symbol: s.symbol, ...style, last: isNum(last) ? last : null });
  });
  const data: Point[] = prices.t.map((d, i) => {
    const point: Point = { d };
    for (const s of prices.series) {
      const v = s.values[i];
      point[s.isin] = isNum(v) ? v : null;
    }
    return point;
  });
  const first = prices.t[0];
  const last = prices.t[prices.t.length - 1];
  const summary = lines.map((l) => `${l.symbol} ${isNum(l.last) ? fmtNumber(l.last, 1) : "not available"}`).join(", ");
  return (
    <figure className="m-0">
      <ul className="mb-1.5 flex flex-wrap items-center gap-x-5 gap-y-1 text-[12px] text-ink" aria-label="Lines in the chart, with their latest values">
        {lines.map((l) => (
          <li key={l.isin} className="flex items-center gap-1.5">
            <Stroke line={l} />
            <span className="font-medium">{l.symbol}</span>
            <span className="sr-only">({l.stroke})</span>
            {isNum(l.last) ? (
              <>
                <span className="num font-semibold">{fmtNumber(l.last, 1)}</span>
                <span className="num text-muted" title={`Change since ${fmtDate(prices.from)}`}>({fmtPct(l.last - 100, 1, true)})</span>
              </>
            ) : <span className="dash" title="No rebased value could be worked out: the first close is missing or zero">{DASH}</span>}
          </li>
        ))}
        {absent.map((c) => (
          <li key={c.isin} className="flex items-center gap-1.5 text-muted">
            <span className="font-medium">{c.symbol}</span>
            <span className="dash" title="No prices are loaded for this company in the past year, so it has no line">{DASH}</span>
          </li>
        ))}
        <li className="text-faint">latest values, {fmtDate(last)}</li>
      </ul>
      <div style={{ height: 260 }} role="img" aria-label={`Price of ${lines.map((l) => l.symbol).join(", ")} rebased to 100 on ${fmtDate(prices.from)}. On ${fmtDate(last)}: ${summary}.`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="d" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }}
              tickFormatter={(d: string) => fmtDate(d, false)} interval="preserveStartEnd" minTickGap={56} />
            <YAxis width={44} domain={["auto", "auto"]} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false}
              tickFormatter={(v: number) => fmtNumber(v, 0)} />
            <ReferenceLine y={100} stroke="var(--border-strong)" strokeDasharray="3 3" />
            <Tooltip cursor={{ stroke: "var(--border-strong)" }} content={<PriceTip lines={lines} />} isAnimationActive={false} />
            {lines.map((l) => (
              <Line key={l.isin} type="linear" dataKey={l.isin} name={l.symbol} stroke={l.color} strokeWidth={2} strokeDasharray={l.dash}
                dot={false} activeDot={{ r: 4 }} connectNulls={false} isAnimationActive={false} />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="mt-1 text-[11px] leading-snug text-faint">
        {prices.note} 110 means up 10% since {fmtDate(prices.from)}; the dashed grey line marks the starting level.{" "}
        {prices.t.length.toLocaleString("en-IN")} dates from {fmtDate(first)} to {fmtDate(last)}.
      </figcaption>
    </figure>
  );
}
