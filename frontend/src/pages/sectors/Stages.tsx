import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { PieChart } from "lucide-react";
import { useMemo, useState } from "react";
import { type Column, DataTable } from "@/components/DataTable";
import { Change } from "@/components/Num";
import { EmptyState, ErrorState, FreshnessChip, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, isNum } from "@/lib/format";
import { useFormulas, useLocalState } from "@/lib/hooks";
import type { SectorStagesPayload, StageGroup } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FigureTip, signedPct } from "./shared";

type Level = "sector" | "industry";
type Weight = "equal" | "cap";
type SortKey = "return" | "vs" | "day" | "newest" | "name";
const PERIODS = [
  { value: "1m", label: "1M", long: "1 month" }, { value: "3m", label: "3M", long: "3 months" }, { value: "6m", label: "6M", long: "6 months" },
  { value: "1y", label: "1Y", long: "1 year" }, { value: "3y", label: "3Y", long: "3 years" }, { value: "5y", label: "5Y", long: "5 years" },
];
const TONE = { 1: "info", 2: "up", 3: "warn", 4: "down" } as const;
const NO_RETURN = "Fewer than three of its companies have prices back to the start of this period";

function StageBadge({ g, stages }: { g: StageGroup; stages: SectorStagesPayload["stages"] }) {
  if (!g.stage) return <Tip content={g.reason ?? "No stage"}><span><Badge tone="outline" className="cursor-help">No stage</Badge></span></Tip>;
  const s = stages[String(g.stage)];
  return (
    <Tip content={
      <div className="space-y-1">
        <div className="font-semibold">Stage {g.stage}: {s?.name}</div>
        <div>{s?.rule}</div>
        <div className="text-muted">
          {signedPct(g.distance_pct, 1)} from its 150-session average; that average moved {signedPct(g.slope_pct, 1)} in 20 sessions.
          {" "}{g.at_least ? "In this stage at least since" : "In this stage since the week ending"} {fmtDate(g.since)}.
        </div>
      </div>
    }>
      <span><Badge tone={TONE[g.stage]} className="cursor-help">{g.stage} · {s?.name} <span className="num font-normal">{g.at_least ? "≥" : ""}{g.weeks}w</span></Badge></span>
    </Tip>
  );
}

const W = 340, H = 150, RIGHT = 34, TOP = 8, BOTTOM = 16;

/** Group, its 150-session average and the Nifty 500, all 100 at the start. Hover or touch to read a date. */
function StageChart({ g, benchmark }: { g: StageGroup; benchmark: string }) {
  const [at, setAt] = useState<number | null>(null);
  const pts = g.points;
  const c = useMemo(() => {
    const all = pts.flatMap((p) => [p[1], p[2], p[3]]).filter(isNum);
    if (pts.length < 2 || !all.length) return null;
    const lo = Math.min(...all), hi = Math.max(...all), pad = (hi - lo || 1) * 0.04;
    const x = (i: number) => (i / (pts.length - 1)) * (W - RIGHT);
    const y = (v: number) => TOP + (1 - (v - lo + pad) / (hi - lo + 2 * pad)) * (H - TOP - BOTTOM);
    const line = (k: 1 | 2 | 3) => {
      let pen = false;
      return pts.map((p, i) => {
        const v = p[k];
        if (!isNum(v)) { pen = false; return ""; }
        const cmd = `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
        pen = true;
        return cmd;
      }).join("");
    };
    const rough = (hi - lo) / 5 || 1, mag = 10 ** Math.floor(Math.log10(rough));
    const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= rough) ?? rough;
    const ticks: number[] = [];
    for (let t = Math.ceil(lo / step) * step; t <= hi; t += step) ticks.push(t);
    return { x, y, ticks, group: line(1), avg: line(2), bench: line(3) };
  }, [pts]);
  if (!c) return <div className="flex h-[150px] items-center justify-center text-[12px] text-muted">Not enough prices to draw.</div>;
  const last = pts[pts.length - 1];
  const p = pts[at ?? pts.length - 1] ?? last;
  const move = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left) / r.width) * (W / (W - RIGHT)) * (pts.length - 1));
    setAt(Math.max(0, Math.min(pts.length - 1, i)));
  };
  return (
    <figure className="m-0">
      <svg viewBox={`0 0 ${W} ${H}`} className="block w-full" onPointerMove={move} onPointerLeave={() => setAt(null)} role="img"
        aria-label={`${g.name} ${fmtNumber(last[1], 1)}${isNum(last[3]) ? `, ${benchmark} ${fmtNumber(last[3], 1)}` : ""} on ${fmtDate(last[0])}, both 100 on ${fmtDate(pts[0][0])}`}>
        {c.ticks.map((t) => (
          <g key={t}>
            <line x1={0} x2={W - RIGHT} y1={c.y(t)} y2={c.y(t)} stroke="var(--grid)" />
            <text x={W - RIGHT + 5} y={c.y(t) + 3} fontSize={9.5} fill="var(--text-muted)">{fmtNumber(t, Number.isInteger(t) ? 0 : 1)}</text>
          </g>
        ))}
        <path d={c.bench} fill="none" stroke="var(--text-muted)" strokeWidth={1.2} strokeDasharray="3 3" />
        <path d={c.avg} fill="none" stroke="var(--s4)" strokeWidth={1.3} />
        <path d={c.group} fill="none" stroke="var(--s1)" strokeWidth={1.8} strokeLinejoin="round" />
        {at !== null ? <line x1={c.x(at)} x2={c.x(at)} y1={TOP} y2={H - BOTTOM} stroke="var(--border-strong)" /> : null}
        {at !== null ? <circle cx={c.x(at)} cy={c.y(p[1])} r={2.8} fill="var(--s1)" /> : null}
        {at !== null ? <text x={c.x(at)} y={TOP} fontSize={9.5} textAnchor={at < pts.length / 5 ? "start" : at > pts.length * 0.8 ? "end" : "middle"} fill="var(--text)">{fmtDate(p[0])}</text> : null}
        <text x={0} y={H - 3} fontSize={9.5} fill="var(--text-muted)">{fmtDate(pts[0][0])}</text>
        <text x={W - RIGHT} y={H - 3} fontSize={9.5} textAnchor="end" fill="var(--text-muted)">{fmtDate(last[0])}</text>
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-x-3 text-[11px] text-muted">
        <span><Key color="var(--s1)" />Group <b className="num font-medium text-ink">{fmtNumber(p[1], 1)}</b></span>
        <span><Key color="var(--s4)" />150-session avg <b className="num font-medium text-ink">{isNum(p[2]) ? fmtNumber(p[2], 1) : DASH}</b></span>
        <span><Key color="var(--text-muted)" dashed />{benchmark} <b className="num font-medium text-ink">{isNum(p[3]) ? fmtNumber(p[3], 1) : DASH}</b></span>
      </figcaption>
    </figure>
  );
}

function Key({ color, dashed }: { color: string; dashed?: boolean }) {
  return <span aria-hidden className="mr-1 inline-block w-3 align-middle" style={{ borderTop: `2px ${dashed ? "dashed" : "solid"} ${color}` }} />;
}

function Return({ v }: { v: number | null }) {
  return isNum(v) ? <Change v={v} /> : <span className="dash" title={NO_RETURN}>{DASH}</span>;
}

function GroupCard({ g, data, onOpen }: { g: StageGroup; data: SectorStagesPayload; onOpen: () => void }) {
  return (
    <section aria-label={g.name} className="min-w-0 rounded-xl border border-line bg-surface p-3">
      <div className="flex items-start justify-between gap-2">
        <h3 className="min-w-0 text-[13px] font-semibold leading-snug text-ink">
          {data.level === "sector" ? <Link to="/sectors" search={{ name: g.name }} className="hover:text-accent hover:underline">{g.name}</Link> : g.name}
        </h3>
        <div className="shrink-0 text-right">
          <div className="text-[14px] font-semibold"><Return v={g.return_pct} /></div>
          <div className="text-[11px] text-muted" title="The latest session">Last day <span className="num">{signedPct(g.day_pct)}</span></div>
        </div>
      </div>
      <div className="mb-2 mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-muted">
        <StageBadge g={g} stages={data.stages} />
        <button type="button" onClick={onOpen} className="text-accent hover:underline">{g.companies} companies</button>
        <span className="num" title={`Over the period: ${g.up} up, ${g.down} down${g.not_counted ? `, ${g.not_counted} unchanged or without prices for all of it` : ""}`}>▲{g.up} ▼{g.down}</span>
      </div>
      <StageChart g={g} benchmark={data.benchmark} />
    </section>
  );
}

export function SectorStages() {
  const formulas = useFormulas();
  const [level, setLevel] = useLocalState<Level>("ml.stages.level", "sector");
  const [weight, setWeight] = useLocalState<Weight>("ml.stages.weight", "equal");
  const [period, setPeriod] = useLocalState<string>("ml.stages.period", "1y");
  const [view, setView] = useLocalState<"grid" | "table">("ml.stages.view", "grid");
  const [sort, setSort] = useLocalState<SortKey>("ml.stages.sort", "return");
  const [stage, setStage] = useState<number | null>(null);
  const [find, setFind] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ["sector-stages", level, weight, period], placeholderData: keepPreviousData,
    queryFn: () => api<SectorStagesPayload>(`/api/sector-stages?level=${level}&weight=${weight}&period=${period}`),
  });
  const data = q.data;

  const rows = useMemo(() => {
    const text = find.trim().toLowerCase();
    const out = (data?.groups ?? []).filter((g) => (stage === null || g.stage === stage)
      && (!text || g.name.toLowerCase().includes(text) || g.members.some((m) => m.symbol?.toLowerCase().includes(text) || m.name?.toLowerCase().includes(text))));
    const value = (g: StageGroup) => sort === "vs" ? g.vs_benchmark : sort === "day" ? g.day_pct : sort === "newest" ? (isNum(g.weeks) ? -g.weeks : null) : g.return_pct;
    return [...out].sort((a, b) => sort === "name" ? a.name.localeCompare(b.name) : (value(b) ?? -Infinity) - (value(a) ?? -Infinity) || a.name.localeCompare(b.name));
  }, [data, find, stage, sort]);

  const columns = useMemo<Column<StageGroup>[]>(() => [
    { key: "name", header: level === "sector" ? "Sector" : "Industry", unit: "text", width: 260, pinned: true,
      cell: (g) => level === "sector" ? <Link to="/sectors" search={{ name: g.name }} className="font-semibold text-ink hover:text-accent hover:underline">{g.name}</Link> : <span className="font-semibold text-ink">{g.name}</span> },
    { key: "stage", header: "Stage", unit: "text", width: 150, tip: <FigureTip title="Stage" formula={formulas.group_stage} how="Hover a stage for the figures behind it." />,
      value: (g) => g.stage, cell: (g) => (data ? <StageBadge g={g} stages={data.stages} /> : null) },
    { key: "return_pct", header: "Return", unit: "pct", width: 100, colored: true, missingReason: () => NO_RETURN, tip: <FigureTip title="Return" formula={formulas.group_index} how="Change in the group's index over the chosen period." /> },
    { key: "vs_benchmark", header: "Vs Nifty 500", unit: "pct", width: 118, colored: true, missingReason: () => NO_RETURN, tip: "The group's return minus the Nifty 500's, in percentage points. Above zero means it did better." },
    { key: "day_pct", header: "Last day", unit: "pct", width: 92, colored: true },
    { key: "distance_pct", header: "From average", unit: "pct", width: 120, tip: "How far the group's index is from its 150-session average.", missingReason: (g) => g.reason ?? "Not enough prices" },
    { key: "slope_pct", header: "Average's slope", unit: "pct", width: 134, tip: "Change in the 150-session average over the last 20 sessions.", missingReason: (g) => g.reason ?? "Not enough prices" },
    { key: "companies", header: "Companies", unit: "count", width: 100, cell: (g) => <button type="button" onClick={(e) => { e.stopPropagation(); setOpen(g.name); }} className="num text-accent hover:underline">{g.companies}</button> },
    { key: "up", header: "Up / down", unit: "text", width: 96, tip: "Companies up and down over the period.", cell: (g) => <span className="num">{g.up} / {g.down}</span> },
  ], [level, formulas, data]);

  const frame = (body: React.ReactNode) => (
    <div className="space-y-3 p-4"><PageHeader title="Sector stages" /><div className="rounded-xl border border-line bg-surface">{body}</div></div>
  );
  if (q.isLoading) return frame(<SkeletonRows rows={14} />);
  if (q.isError) return frame(<ErrorState error={q.error} retry={() => q.refetch()} />);
  if (!data?.available) {
    return frame(
      <EmptyState icon={<PieChart className="size-5" />} title="Stages are not available yet" action={<Button asChild><Link to="/data">Open Data Management</Link></Button>}>
        {data?.reason ?? "The sector data has not been built yet."}
      </EmptyState>);
  }

  const long = PERIODS.find((p) => p.value === data.period)?.long ?? data.period;
  const counts = (n: number) => data.groups.filter((g) => g.stage === n).length;
  const chosen = data.groups.find((g) => g.name === open);
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Sector stages"
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <FreshnessChip label="end-of-day" date={fmtDate(data.as_of)} />
            <span>Where each {data.level} stands against its own 30-week average. {data.benchmark} over {long}: <span className="num">{signedPct(data.benchmark_return)}</span></span>
          </span>
        }
        right={<Button asChild><Link to="/sectors" search={{}}>All sectors</Link></Button>}
      />

      <div className="flex flex-wrap items-center gap-2">
        <Segmented<Level> label="Group by" value={level} onChange={(v) => { setLevel(v); setStage(null); }} options={[
          { value: "sector", label: "Sectors", title: "NSE's own industry classification" },
          { value: "industry", label: "Industries", title: "Narrower groups, as named by Yahoo Finance" }]} />
        <Segmented label="Period" value={period} onChange={setPeriod} options={PERIODS.map((p) => ({ value: p.value, label: p.label, title: p.long }))} />
        <Segmented<Weight> label="Weighting" value={weight} onChange={setWeight} options={[
          { value: "equal", label: "Equal weight", title: "Every company counts the same" },
          { value: "cap", label: "Market-cap weight", title: "Larger companies count for more" }]} />
        <Segmented<"grid" | "table"> label="View" value={view} onChange={setView} options={[{ value: "grid", label: "Grid" }, { value: "table", label: "Table" }]} />
        {view === "grid" ? (
          <Select aria-label="Sort by" value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className="w-[190px]">
            <option value="return">Highest return</option>
            <option value="vs">Best against {data.benchmark}</option>
            <option value="day">Best last day</option>
            <option value="newest">Newest stage change</option>
            <option value="name">Name</option>
          </Select>
        ) : null}
        <Input aria-label="Find a group or stock" placeholder="Find a group or stock" value={find} onChange={(e) => setFind(e.target.value)} className="h-8 w-[190px]" />
      </div>

      <div role="group" aria-label="Filter by stage" className="flex flex-wrap items-center gap-1.5">
        {[1, 2, 3, 4].map((n) => (
          <button key={n} type="button" aria-pressed={stage === n} title={data.stages[String(n)]?.rule} onClick={() => setStage(stage === n ? null : n)}
            className={cn("h-7 rounded-md border px-2.5 text-[12px] font-medium", stage === n ? "border-accent bg-accent-soft text-accent" : "border-line-strong bg-surface text-muted hover:text-ink")}>
            {n} · {data.stages[String(n)]?.name} <span className="num text-faint">{counts(n)}</span>
          </button>
        ))}
        {stage !== null || find ? <button type="button" className="px-1 text-[12px] text-accent hover:underline" onClick={() => { setStage(null); setFind(""); }}>Clear</button> : null}
        <span className="text-[12px] text-muted" aria-live="polite">{q.isPlaceholderData ? "Updating…" : `${rows.length} of ${data.groups.length} shown`}</span>
      </div>

      {!rows.length ? (
        <div className="rounded-xl border border-line bg-surface"><EmptyState title="Nothing matches">No group fits this stage and search.</EmptyState></div>
      ) : view === "grid" ? (
        <div className={cn("grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4", q.isPlaceholderData && "opacity-60")}>
          {rows.map((g) => <GroupCard key={g.name} g={g} data={data} onOpen={() => setOpen(g.name)} />)}
        </div>
      ) : (
        <DataTable columns={columns} rows={rows} rowKey={(g) => g.name} initialSort={{ key: "return_pct", desc: true }} onRowOpen={(g) => setOpen(g.name)}
          height={Math.min(rows.length * 30 + 70, 720)} emptyText="Nothing matches." footer={<span>Click a row to see its companies.</span>} />
      )}

      <div className="space-y-1 pb-2 text-[11px] leading-snug text-faint">
        <p>{formulas.group_stage ? `How stages are set: ${formulas.group_stage.formula}. ${formulas.group_stage.notes ?? ""}` : null}</p>
        <p>{data.note}</p>
        {data.too_small.length ? <p>Not shown, with fewer than three companies with enough prices: {data.too_small.map((t) => t.name).join(", ")}.</p> : null}
        <p>Source: {data.source}.</p>
      </div>

      <Dialog open={!!chosen} onOpenChange={(v) => { if (!v) setOpen(null); }}>
        {chosen ? (
          <DialogContent title={chosen.name} description={`${chosen.companies} companies, by ${long} return`}>
            <table className="w-full text-[12.5px]">
              <thead><tr className="text-left text-[11px] text-muted"><th scope="col" className="py-1 font-medium">Company</th><th scope="col" className="py-1 text-right font-medium">Return</th></tr></thead>
              <tbody>
                {chosen.members.map((m) => (
                  <tr key={m.isin} className="border-t border-line">
                    <td className="py-1.5 pr-3"><Link to="/company/$id" params={{ id: m.symbol ?? m.isin }} className="font-semibold text-ink hover:text-accent hover:underline">{m.symbol ?? m.isin}</Link> <span className="text-muted">{m.name}</span></td>
                    <td className="py-1.5 text-right">{isNum(m.return_pct) ? <Change v={m.return_pct} /> : <span className="dash" title="Was not trading for all of this period">{DASH}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </DialogContent>
        ) : null}
      </Dialog>
    </div>
  );
}
