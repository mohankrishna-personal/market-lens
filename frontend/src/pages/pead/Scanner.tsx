import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { RotateCcw, SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { type Column, DataTable } from "@/components/DataTable";
import { ShareMenu } from "@/components/ShareMenu";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, del, put, qs } from "@/lib/api";
import { fmtCrore, fmtNumber, isNum } from "@/lib/format";
import { useWatchlists } from "@/lib/hooks";
import { peadScannerSpec } from "@/lib/share/specs";
import type { PeadScanner, PeadScannerRow } from "@/lib/types";
import { ArNum, Dash, day, FormulaTip, SignedNum, StageBadge, SueCell, TimingBadge, when } from "./shared";

const COMPONENT_LABELS: Record<string, string> = {
  surprise: "Surprise", revenue: "Revenue accel.", quality: "Quality", margin: "Margin", reaction: "Reaction",
  liquidity: "Liquidity", strength: "Rel. strength", history: "Own history",
};

function ScoreCell({ r, weights }: { r: PeadScannerRow; weights: Record<string, number> }) {
  const tip = (
    <div className="min-w-[260px] space-y-1.5">
      <div className="font-semibold">PEAD Score {isNum(r.pead_score) ? fmtNumber(r.pead_score, 0) : "not available"}</div>
      <div className="text-muted">Weighted average of the components below (0-100 each). Our own model; weights are editable.</div>
      <div className="grid grid-cols-[1fr_auto_auto] gap-x-3 border-t border-line pt-1.5">
        <span className="text-faint">Component</span><span className="text-right text-faint">Score</span><span className="text-right text-faint">Weight</span>
        {Object.entries(COMPONENT_LABELS).map(([k, label]) => (
          <div key={k} className="contents">
            <span className="text-muted">{label}</span>
            <span className="num text-right">{isNum(r.components[k]) ? fmtNumber(r.components[k] as number, 0) : "—"}</span>
            <span className="num text-right text-faint">{fmtNumber(weights[k] ?? 0, 0)}</span>
          </div>
        ))}
      </div>
      {r.score_detail?.missing?.length ? <div className="text-faint">Missing (left out, rest re-weighted): {r.score_detail.missing.map((m) => COMPONENT_LABELS[m] ?? m).join(", ")}</div> : null}
      {r.score_detail?.reason ? <div className="text-warn">{r.score_detail.reason}</div> : null}
    </div>
  );
  return (
    <Tip content={tip}>
      <span tabIndex={0} className="num cursor-help font-semibold text-ink">{isNum(r.pead_score) ? fmtNumber(r.pead_score, 0) : "—"}</span>
    </Tip>
  );
}

function WeightsDialog({ data }: { data: PeadScanner }) {
  const qc = useQueryClient();
  const [w, setW] = useState<Record<string, number>>(data.weights);
  const [p, setP] = useState<Record<string, number | boolean | null>>(data.preset);
  useEffect(() => { setW(data.weights); setP(data.preset); }, [data.weights, data.preset]);
  const save = useMutation({
    mutationFn: () => put("/api/pead/weights", { weights: w, preset: p }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["pead", "scanner"] }),
  });
  const reset = useMutation({ mutationFn: () => del("/api/pead/weights"), onSuccess: () => qc.invalidateQueries({ queryKey: ["pead", "scanner"] }) });
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const presetFields: [string, string][] = [["pat_yoy_min", "PAT growth YoY at least (%)"], ["rev_yoy_min", "Sales growth YoY at least (%)"],
    ["roce_min", "ROCE at least (%)"], ["mcap_min_cr", "Market cap at least (Rs crore)"], ["mcap_max_cr", "Market cap at most (Rs crore)"]];
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button><SlidersHorizontal />Score weights and preset</Button>
      </DialogTrigger>
      <DialogContent title="PEAD Score weights and the starting preset" description="Saved on this Mac. The score is re-weighted over the components that exist for each company." wide>
        <div className="grid gap-5 md:grid-cols-2">
          <div className="space-y-2">
            <div className="text-[12px] font-semibold text-ink">Component weights</div>
            {Object.entries(data.components).map(([k, desc]) => (
              <label key={k} className="grid grid-cols-[1fr_80px] items-center gap-2 text-[12px]" title={desc}>
                <span className="text-muted">{desc}</span>
                <Input type="number" min={0} max={100} step={1} aria-label={`Weight for ${COMPONENT_LABELS[k] ?? k}`} value={w[k] ?? 0}
                  onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })} />
              </label>
            ))}
          </div>
          <div className="space-y-2">
            <div className="text-[12px] font-semibold text-ink">Community starting preset</div>
            <p className="text-[11.5px] text-muted">A common starting point from the PEAD community, labelled as such. Leave a box empty to drop that condition.</p>
            {presetFields.map(([k, label]) => (
              <label key={k} className="grid grid-cols-[1fr_100px] items-center gap-2 text-[12px]">
                <span className="text-muted">{label}</span>
                <Input type="number" aria-label={label} value={isNum(p[k] as number) ? String(p[k]) : ""} onChange={(e) => setP({ ...p, [k]: num(e.target.value) })} />
              </label>
            ))}
            <label className="flex items-center gap-2 text-[12px] text-muted">
              <input type="checkbox" checked={Boolean(p.margin_expansion)} onChange={(e) => setP({ ...p, margin_expansion: e.target.checked })} />
              EBITDA margin up year on year
            </label>
          </div>
        </div>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => reset.mutate()} disabled={reset.isPending}><RotateCcw />Reset to defaults</Button>
          <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
        </div>
        {save.isError ? <div className="mt-2 text-[12px] text-down">{(save.error as Error).message}</div> : null}
      </DialogContent>
    </Dialog>
  );
}

type Sort = { key: string; desc: boolean };

/** The table's own ordering (missing values always last), done here so the shared card lists the rows as they are on screen. */
function sortRows<R>(rows: R[], columns: Column<R>[], sort: Sort | null): R[] {
  const col = sort ? columns.find((c) => c.key === sort.key) : undefined;
  if (!sort || !col) return rows;
  const val = (r: R) => {
    const v = col.value ? col.value(r) : (r as Record<string, unknown>)[col.key];
    return v === null || v === undefined || (typeof v === "number" && !Number.isFinite(v)) ? undefined : (v as number | string);
  };
  return rows
    .map((r, i) => ({ r, i, v: val(r) }))
    .sort((a, b) => {
      if (a.v === undefined || b.v === undefined) return a.v === undefined && b.v === undefined ? a.i - b.i : a.v === undefined ? 1 : -1;
      const d = typeof a.v === "number" && typeof b.v === "number" ? a.v - b.v : String(a.v).localeCompare(String(b.v), "en", { numeric: true, sensitivity: "base" });
      return (sort.desc ? -d : d) || a.i - b.i;
    })
    .map((x) => x.r);
}

export function Scanner() {
  const navigate = useNavigate();
  const [screen, setScreen] = useState("recent");
  const [sessions, setSessions] = useState(60);
  const [watchlist, setWatchlist] = useState<number | null>(null);
  const lists = useWatchlists();
  const q = useQuery({
    queryKey: ["pead", "scanner", screen, sessions, watchlist],
    queryFn: () => api<PeadScanner>(`/api/pead/scanner${qs({ screen, sessions, watchlist })}`),
  });
  const data = q.data;
  const [sort, setSort] = useState<Sort | null>(null);
  const columns = useMemo<Column<PeadScannerRow>[]>(() => {
    const w = data?.weights ?? {};
    return [
      { key: "symbol", header: "Company", unit: "text", width: 150, pinned: true, value: (r) => r.symbol ?? r.isin,
        cell: (r) => (
          <Link to="/company/$id" params={{ id: r.symbol ?? r.isin }} className="font-semibold text-ink hover:text-accent" onClick={(e) => e.stopPropagation()}
            title={r.name ?? undefined}>
            {r.symbol ?? r.isin}
          </Link>
        ) },
      { key: "fiscal_label", header: "Quarter", unit: "text", width: 78, cell: (r) => <span title={`Period ended ${day(r.period_end)}${r.basis === "S" ? " · standalone (S)" : ""}`}>{r.fiscal_label}{r.basis === "S" ? <sup className="ml-0.5 text-[9px] text-warn">S</sup> : null}</span> },
      { key: "event_time", header: "Filed", unit: "text", width: 178, tip: <FormulaTip id="pead_day0" />,
        cell: (r) => <span className="flex items-center gap-1.5 whitespace-nowrap"><TimingBadge timing={r.timing_class} /><span className="text-[11.5px] text-muted">{when(r.event_time)}</span></span> },
      { key: "day0", header: "Day 0", unit: "text", width: 104, value: (r) => r.day0 ?? "",
        cell: (r) => <span className="num whitespace-nowrap" title={`${r.sessions_since} sessions ago`}>{day(r.day0)}</span> },
      { key: "sessions_since", header: "Sess.", unit: "count", width: 56, tip: "Sessions since Day 0 (Day 0 itself is 0)" },
      { key: "sue", header: "SUE", width: 70, tip: <FormulaTip id="pead_sue" />, cell: (r) => <SueCell v={r.sue} flags={r.sue_flags} reason={r.sue_reason} n={r.sue_n} /> },
      { key: "rev_yoy", header: "Sales YoY", width: 92, cell: (r) => <SignedNum v={r.rev_yoy} why="Sales for this quarter or a year earlier is missing, or the base was not positive" /> },
      { key: "pat_yoy", header: "PAT YoY", width: 104, cell: (r) => <SignedNum v={r.pat_yoy} why="Profit growth is not meaningful from a zero or negative base, or a figure is missing" /> },
      { key: "margin_yoy_bps", header: "Margin Δ", width: 104, tip: <FormulaTip id="pead_margin_bps" />, cell: (r) => <SignedNum v={r.margin_yoy_bps} decimals={0} suffix=" bps" why={r.is_lender ? "Lenders have no EBITDA margin" : "Sales or EBITDA missing for one of the quarters"} /> },
      { key: "gap_pct", header: "Gap", width: 74, tip: <FormulaTip id="pead_gap" />, cell: (r) => r.gap_meaningful === false ? <Dash why="Filed during market hours: the Day 0 open came before the news" /> : <SignedNum v={r.gap_pct} why="No Day 0 bar or previous close" /> },
      { key: "vol_ratio", header: "Vol ×", width: 62, tip: <FormulaTip id="pead_vol_ratio" />, cell: (r) => isNum(r.vol_ratio) ? <span className="num">{fmtNumber(r.vol_ratio, 1)}×</span> : <Dash why="Fewer than 10 earlier sessions or no Day 0 bar" /> },
      { key: "deliv_spike", header: "Deliv. Δ", width: 92, tip: <FormulaTip id="pead_deliv_spike" />, cell: (r) => <SignedNum v={r.deliv_spike} decimals={1} suffix=" pt" why="Delivery data is published from 2020; missing for this day or its history" /> },
      { key: "ar0", header: "AR Day 0", width: 88, tip: <FormulaTip id="pead_ar" />, value: (r) => r.ar0, cell: (r) => <ArNum v={r.ar0} why="No Day 0 return or no Nifty 500 close" /> },
      { key: "car_so_far", header: "CAR so far", width: 92, tip: <FormulaTip id="pead_car">Here: from Day 0 to the latest session (at most +120).</FormulaTip>, value: (r) => r.car_so_far, cell: (r) => <ArNum v={r.car_so_far} why="A return is missing between Day 0 and today" /> },
      { key: "mcap_cr", header: "M-cap", width: 92, value: (r) => r.mcap_cr, cell: (r) => isNum(r.mcap_cr) ? <span className="num" title={`Day -1 market cap (${r.mcap_basis === "exchange" ? "exchange figure" : "shares × price"})`}>{fmtCrore(r.mcap_cr)}</span> : <Dash why="No market cap for Day -1" /> },
      { key: "stage", header: "Stage", unit: "text", width: 104, tip: <FormulaTip id="pead_stage" />, cell: (r) => <StageBadge stage={r.stage} rules={data?.stages} /> },
      { key: "pead_score", header: "Score", width: 62, tip: <FormulaTip id="pead_score" />, cell: (r) => <ScoreCell r={r} weights={w} /> },
    ];
  }, [data?.weights, data?.stages]);
  const rows = useMemo(() => sortRows(data?.rows ?? [], columns, sort), [data?.rows, columns, sort]);
  const listName = watchlist === null ? null : (lists.data?.watchlists ?? []).find((l) => l.id === watchlist)?.name ?? null;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Screen" value={screen} onChange={(e) => setScreen(e.target.value)} className="w-[300px]">
          {Object.entries(data?.screens ?? { recent: { name: "All recent results", rule: "" } }).map(([k, s]) => <option key={k} value={k}>{s.name}</option>)}
        </Select>
        <Select aria-label="Window" value={String(sessions)} onChange={(e) => setSessions(Number(e.target.value))} className="w-[160px]">
          {[10, 20, 60, 130].map((n) => <option key={n} value={n}>Last {n} sessions</option>)}
        </Select>
        <Select aria-label="Watchlist" value={watchlist === null ? "" : String(watchlist)} onChange={(e) => setWatchlist(e.target.value ? Number(e.target.value) : null)} className="w-[200px]">
          <option value="">All loaded companies</option>
          {(lists.data?.watchlists ?? []).map((l) => <option key={l.id} value={l.id}>Watchlist: {l.name}</option>)}
        </Select>
        {data ? <WeightsDialog data={data} /> : null}
        <ShareMenu what="the scanner table, in the order shown," disabled={!data?.rows.length}
          spec={() => peadScannerSpec(data as PeadScanner, { screen, sessions, watchlist: listName, rows })}
          filename={`PEAD_scanner_${screen}_${sessions}`} />
      </div>
      {data?.screens?.[screen] ? <p className="text-[12px] text-muted">{data.screens[screen].rule}</p> : null}
      <Card
        title={<span>Latest results {data ? <span className="font-normal text-muted">· {data.rows.length} shown · score sample {data.sample_size} companies · as of {day(data.as_of)}</span> : null}</span>}
        right={<span>Consensus surprise hidden: no licensed estimates provider is configured</span>}
        bodyClassName="p-0"
      >
        {q.isLoading ? <SkeletonRows rows={10} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !data || !data.rows.length ? (
          <EmptyState title="No results match">
            {data?.sample_size === 0
              ? "No result events are built yet. Load filings (Data Management → Load results from NSE filings) and then run “Rebuild PEAD result events”."
              : "No company's latest result passes this screen in the chosen window. Try a longer window or another screen."}
          </EmptyState>
        ) : (
          <DataTable columns={columns} rows={rows} rowKey={(r) => r.event_id} height={560} sort={sort ?? undefined} onSortChange={setSort}
            onRowOpen={(r) => navigate({ to: "/pead", search: { tab: "events", event: r.event_id } })} />
        )}
      </Card>
    </div>
  );
}
