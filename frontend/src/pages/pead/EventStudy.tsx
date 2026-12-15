import { useQuery } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { useMemo, useState } from "react";
import { Area, CartesianGrid, ComposedChart, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { post } from "@/lib/api";
import { fmtNumber, isNum } from "@/lib/format";
import { useWatchlists } from "@/lib/hooks";
import type { MeanT, PeadStudy } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Dash, FormulaTip, PCT_TICK, SERIES, TIMING } from "./shared";

type Model = "mkt" | "sector" | "mm";
type Group = "sign" | "deciles" | "none";

const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-right text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "num whitespace-nowrap border-b border-line/70 px-2.5 py-[5px] text-right text-[12.5px]";

function WindowCell({ m }: { m: MeanT | undefined }) {
  if (!m || !isNum(m.mean)) return <Dash why="No event in this group has a complete window yet" />;
  const pct = m.mean * 100;
  const sig = isNum(m.t) && Math.abs(m.t) >= 1.96;
  return (
    <Tip content={<div className="space-y-0.5"><div>Mean {fmtNumber(pct, 2, "international")}% · median {isNum(m.median) ? fmtNumber(m.median * 100, 2, "international") : "—"}%</div>
      <div>t = {isNum(m.t) ? fmtNumber(m.t, 2, "international") : "—"} · n = {m.n} · positive {isNum(m.positive_pct) ? fmtNumber(m.positive_pct, 0) : "—"}%</div>
      <div className="text-faint">|t| ≥ 1.96 is marked in bold (about 95% confidence if events were independent; they are not quite).</div></div>}>
      <span tabIndex={0} className={cn("cursor-help", pct > 0 ? "text-up" : pct < 0 ? "text-down" : "", sig && "font-bold")}>
        {pct > 0 ? "+" : pct < 0 ? "−" : ""}{fmtNumber(Math.abs(pct), 2, "international")}%
        <span className="ml-1 text-[10px] font-normal text-faint">n{m.n}</span>
      </span>
    </Tip>
  );
}

export function EventStudy() {
  const [model, setModel] = useState<Model>("mkt");
  const [group, setGroup] = useState<Group>("sign");
  const [post_, setPost] = useState(60);
  const [threshold, setThreshold] = useState("0");
  const [sueMin, setSueMin] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [timing, setTiming] = useState<string[]>([]);
  const [excludeLenders, setExcludeLenders] = useState(false);
  const [watchlist, setWatchlist] = useState<number | null>(null);
  const lists = useWatchlists();
  const body = useMemo(() => ({
    model, group, pre: -10, post: post_, sign_threshold: Number(threshold) || 0, sue_min: sueMin.trim() === "" ? null : Number(sueMin),
    start: start || null, end: end || null, timing, exclude_lenders: excludeLenders, watchlist,
  }), [model, group, post_, threshold, sueMin, start, end, timing, excludeLenders, watchlist]);
  const q = useQuery({ queryKey: ["pead", "study", body], queryFn: () => post<PeadStudy>("/api/pead/study", body) });
  const data = q.data;
  const shown = useMemo(() => {
    if (!data) return [];
    if (group === "deciles") return data.groups.filter((g) => g.name.endsWith(" 1") || g.name.endsWith(" 10"));
    return data.groups;
  }, [data, group]);
  const chartRows = useMemo(() => {
    if (!data) return [];
    return data.days.map((d, i) => {
      const row: Record<string, number | [number, number] | null> = { day: d };
      shown.forEach((g, gi) => {
        const p = g.curve[i];
        row[`car${gi}`] = p && isNum(p.car) ? p.car * 100 : null;
        row[`band${gi}`] = p && isNum(p.lo) && isNum(p.hi) ? [p.lo * 100, p.hi * 100] : null;
      });
      return row;
    });
  }, [data, shown]);
  const windows = data ? [...Object.keys(data.window_labels), ...data.snapshots.map((t) => `t${t}`)].filter((k) => data.groups[0]?.windows[k]) : [];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3 rounded-xl border border-line bg-surface p-3 text-[12px]">
        <label className="space-y-1"><div className="text-muted">Abnormal return vs</div>
          <Segmented<Model> label="Benchmark model" value={model} onChange={setModel} options={[
            { value: "mkt", label: "Nifty 500", title: "Stock return minus the Nifty 500 return" },
            { value: "sector", label: "Sector index", title: "Stock return minus its NSE sector index (where one exists)" },
            { value: "mm", label: "Market model", title: "Stock return minus alpha + beta × Nifty 500, beta from Day -250 to -30" }]} /></label>
        <label className="space-y-1"><div className="text-muted">Compare</div>
          <Segmented<Group> label="Grouping" value={group} onChange={setGroup} options={[
            { value: "sign", label: "Positive vs negative" }, { value: "deciles", label: "SUE deciles" }, { value: "none", label: "All together" }]} /></label>
        {group === "sign" ? (
          <label className="w-[110px] space-y-1"><div className="text-muted">|SUE| above</div>
            <Input type="number" step="0.5" min="0" value={threshold} onChange={(e) => setThreshold(e.target.value)} aria-label="SUE threshold" /></label>
        ) : null}
        <label className="space-y-1"><div className="text-muted">Window after Day 0</div>
          <Segmented label="Window" value={String(post_)} onChange={(v) => setPost(Number(v))} options={[20, 60, 120].map((n) => ({ value: String(n), label: `+${n}` }))} /></label>
        <label className="w-[110px] space-y-1"><div className="text-muted">SUE at least</div>
          <Input type="number" step="0.5" value={sueMin} onChange={(e) => setSueMin(e.target.value)} aria-label="Minimum SUE" placeholder="any" /></label>
        <label className="space-y-1"><div className="text-muted">Day 0 from</div><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} aria-label="From date" /></label>
        <label className="space-y-1"><div className="text-muted">to</div><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} aria-label="To date" /></label>
        <label className="space-y-1"><div className="text-muted">Companies</div>
          <Select aria-label="Watchlist" value={watchlist === null ? "" : String(watchlist)} onChange={(e) => setWatchlist(e.target.value ? Number(e.target.value) : null)} className="w-[180px]">
            <option value="">All loaded</option>
            {(lists.data?.watchlists ?? []).map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </Select></label>
        <fieldset className="space-y-1"><legend className="text-muted">Filing time</legend>
          <div className="flex gap-2">
            {(Object.keys(TIMING) as (keyof typeof TIMING)[]).map((k) => (
              <label key={k} className="flex items-center gap-1" title={TIMING[k].note}>
                <input type="checkbox" checked={timing.includes(k)} onChange={(e) => setTiming(e.target.checked ? [...timing, k] : timing.filter((t) => t !== k))} />
                {TIMING[k].label}
              </label>
            ))}
          </div></fieldset>
        <label className="flex items-center gap-1.5 pb-1"><input type="checkbox" checked={excludeLenders} onChange={(e) => setExcludeLenders(e.target.checked)} />Leave out banks and NBFCs</label>
      </div>

      {q.isLoading ? <SkeletonRows rows={8} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !data || data.n_events === 0 ? (
        <EmptyState title="No events with a SUE match these filters">Widen the dates or remove a filter. SUE needs twelve earlier quarters of figures, so it starts around 2021-22 for most companies.</EmptyState>
      ) : (
        <>
          <Card title={<span>Cumulative abnormal return around results <span className="font-normal text-muted">· {data.n_events} events · {data.model_label}</span></span>}
            right={<Tip content={<FormulaTip id="pead_aar" />}><span tabIndex={0} className="cursor-help underline decoration-dotted">How it is calculated</span></Tip>}>
            <div className="mb-2 flex flex-wrap gap-4 text-[12px]">
              {shown.map((g, gi) => (
                <span key={g.name} className="flex items-center gap-1.5 text-ink">
                  <span className="h-0.5 w-4 rounded" style={{ background: SERIES[gi] }} aria-hidden />{g.name}
                  <span className="text-muted">n = {g.n}{isNum(g.mean_sue) ? ` · mean SUE ${fmtNumber(g.mean_sue, 2, "international")}` : ""}</span>
                </span>
              ))}
            </div>
            <div className="h-[320px]" role="img" aria-label="Average cumulative abnormal return by day relative to Day 0, with 95% bands">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={chartRows} margin={{ top: 6, right: 12, bottom: 4, left: 0 }}>
                  <CartesianGrid stroke="var(--grid)" vertical={false} />
                  <XAxis dataKey="day" tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={{ stroke: "var(--border)" }}
                    tickFormatter={(v: number) => (v === 0 ? "Day 0" : v > 0 ? `+${v}` : String(v))} interval="preserveStartEnd" minTickGap={18} />
                  <YAxis width={52} tick={{ fontSize: 10.5, fill: "var(--text-muted)" }} tickLine={false} axisLine={false} tickFormatter={PCT_TICK} />
                  <ReferenceLine y={0} stroke="var(--border-strong)" />
                  <ReferenceLine x={0} stroke="var(--border-strong)" strokeDasharray="3 3" />
                  <Tooltip isAnimationActive={false} formatter={(v, name) => {
                    if (Array.isArray(v)) return [`${PCT_TICK(Number(v[0]))} to ${PCT_TICK(Number(v[1]))}`, "95% band"];
                    return [PCT_TICK(Number(v)), String(name)];
                  }} labelFormatter={(d) => `Day ${Number(d) > 0 ? "+" : ""}${d}`} contentStyle={{ background: "var(--surface)", border: "1px solid var(--border)", fontSize: 12 }} />
                  {shown.map((g, gi) => <Area key={`b${gi}`} dataKey={`band${gi}`} stroke="none" fill={SERIES[gi]} fillOpacity={0.12} isAnimationActive={false} name={`${g.name} band`} legendType="none" />)}
                  {shown.map((g, gi) => <Line key={`l${gi}`} dataKey={`car${gi}`} stroke={SERIES[gi]} strokeWidth={2} dot={false} isAnimationActive={false} name={g.name} connectNulls={false} />)}
                  <Legend wrapperStyle={{ display: "none" }} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
            <p className="mt-2 text-[11.5px] text-muted">{data.method.band} {data.method.t}</p>
          </Card>

          <Card title="Average CAR by window" bodyClassName="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[760px] border-separate border-spacing-0">
                <caption className="sr-only">Mean cumulative abnormal return per group and window, with the number of events</caption>
                <thead><tr>
                  <th scope="col" className={cn(th, "text-left")}>Group</th>
                  {windows.map((k) => <th key={k} scope="col" className={th} title={k.startsWith("t") ? `CAR from Day 0 to Day +${k.slice(1)}` : undefined}>{data.window_labels[k] ?? `0 to +${k.slice(1)}`}</th>)}
                </tr></thead>
                <tbody>
                  {data.groups.map((g) => (
                    <tr key={g.name}>
                      <th scope="row" className={cn(td, "text-left font-medium text-ink")}>{g.name} <span className="text-[10.5px] font-normal text-faint">n{g.n}</span></th>
                      {windows.map((k) => <td key={k} className={td}><WindowCell m={g.windows[k]} /></td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <div className="grid gap-3 lg:grid-cols-[1fr_1fr]">
            <Card title="Events per quarter (data coverage)" bodyClassName="p-0">
              <div className="max-h-[260px] overflow-y-auto">
                <table className="w-full border-separate border-spacing-0">
                  <thead><tr><th className={cn(th, "text-left")}>Quarter</th><th className={th}>Events with SUE</th><th className={th}>Share of companies</th></tr></thead>
                  <tbody>
                    {data.coverage.map((c) => (
                      <tr key={c.quarter}>
                        <td className={cn(td, "text-left")}>{c.quarter}{c.incomplete ? <span className="ml-1.5 rounded bg-warn-soft px-1 text-[10px] font-semibold text-warn" title="Results for under half of the loaded companies: a partial universe">incomplete</span> : null}</td>
                        <td className={td}>{c.events}</td>
                        <td className={td}>{isNum(c.share_of_companies_pct) ? `${fmtNumber(c.share_of_companies_pct, 0)}%` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
            <Card title={<span className="flex items-center gap-1.5"><AlertTriangle className="size-3.5 text-warn" />Read this before trusting the curve</span>}>
              <ul className="list-disc space-y-1.5 pl-4 text-[12px] text-muted">
                {data.warnings.map((w) => <li key={w}>{w}</li>)}
                <li>{data.method.car}</li>
                <li>Do not conclude that PEAD pays in India from this page alone: check costs, out-of-sample results and data gaps in Backtests.</li>
              </ul>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
