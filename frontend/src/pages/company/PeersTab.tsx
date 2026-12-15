import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Columns3, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { BasisBadge } from "@/components/Num";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { DASH, fmtUnit, isNum } from "@/lib/format";
import { useFields, useFormulas, useLocalState } from "@/lib/hooks";
import { useSettings } from "@/lib/settings";
import type { CompanyHeader, PeerColumn, Peers, ScreenerField } from "@/lib/types";
import { cn } from "@/lib/utils";
import { tdBase, thBase } from "./shared";

const MAX_COLUMNS = 14;

function ColumnTip({ c }: { c: PeerColumn }) {
  const formulas = useFormulas();
  const f = c.formula_id ? formulas[c.formula_id] : undefined;
  return (
    <div className="space-y-1">
      <div className="font-semibold">{c.name}</div>
      <div className="text-muted">{c.description}</div>
      {f ? <div><span className="text-faint">Formula: </span>{f.formula}</div> : null}
      {c.higher_is_better === true ? <div className="text-faint">Higher is usually better.</div> : c.higher_is_better === false ? <div className="text-faint">Lower is usually better.</div> : null}
    </div>
  );
}

export function PeersTab({ head }: { head: CompanyHeader }) {
  useSettings();
  const navigate = useNavigate();
  const fields = useFields();
  const [cols, setCols] = useLocalState<string[] | null>("ml.peers.cols", null);
  const [filter, setFilter] = useState("");
  const q = useQuery({
    queryKey: ["peers", head.isin, cols?.join(",") ?? "default"],
    queryFn: () => api<Peers>(`/api/company/${head.isin}/peers${qs({ columns: cols?.length ? cols.join(",") : undefined })}`),
    placeholderData: keepPreviousData,
  });
  const peers = q.data;
  const columns = useMemo(() => peers?.columns ?? [], [peers]);
  const rows = useMemo(() => peers?.rows ?? [], [peers]);

  // Best value in each column (among the companies shown), where "better" has a direction.
  const best = useMemo(() => {
    const out: Record<string, number> = {};
    for (const c of columns) {
      if (c.higher_is_better === null || c.higher_is_better === undefined) continue;
      const vals = rows.map((r) => r[c.key]).filter(isNum);
      if (vals.length < 2) continue;
      out[c.key] = c.higher_is_better ? Math.max(...vals) : Math.min(...vals);
    }
    return out;
  }, [columns, rows]);

  const chooser = (
    <Popover>
      <PopoverTrigger asChild>
        <Button><Columns3 />Columns</Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72">
        <div className="mb-2 flex items-center gap-2">
          <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a metric" className="h-7" />
          <Button variant="ghost" size="icon" title="Back to the default columns" aria-label="Reset columns" onClick={() => setCols(null)}><RotateCcw /></Button>
        </div>
        <div className="max-h-72 space-y-2 overflow-auto pr-1 text-[12.5px]">
          {fields.isLoading ? <div className="text-muted">Loading fields…</div> : null}
          {Object.entries(
            (fields.data?.fields ?? [])
              .filter((f) => f.kind === "number" && f.available && f.unit !== "flag")
              .filter((f) => !filter.trim() || `${f.name} ${f.category}`.toLowerCase().includes(filter.trim().toLowerCase()))
              .reduce<Record<string, ScreenerField[]>>((acc, f) => {
                (acc[f.category] ??= []).push(f);
                return acc;
              }, {}),
          ).map(([cat, list]) => (
            <div key={cat}>
              <div className="pb-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-faint">{cat}</div>
              {list.map((f) => {
                const current = cols ?? columns.map((c) => c.key);
                const on = current.includes(f.key);
                const full = !on && current.length >= MAX_COLUMNS;
                return (
                  <label key={f.key} className={cn("flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 hover:bg-surface-2", full && "cursor-not-allowed opacity-50")} title={f.description}>
                    <input type="checkbox" className="accent-[var(--accent)]" checked={on} disabled={full}
                      onChange={(e) => setCols(e.target.checked ? [...current, f.key] : current.filter((k) => k !== f.key))} />
                    <span className="truncate">{f.name}</span>
                  </label>
                );
              })}
            </div>
          ))}
        </div>
        <div className="mt-2 text-[11px] text-faint">Up to {MAX_COLUMNS} columns. The choice is remembered for every company.</div>
      </PopoverContent>
    </Popover>
  );

  if (q.isLoading) return <div className="rounded-xl border border-line bg-surface"><SkeletonRows rows={10} /></div>;
  if (q.error) return <div className="rounded-xl border border-line bg-surface"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  if (!peers) return null;
  if (!peers.available) {
    return (
      <div className="rounded-xl border border-line bg-surface">
        <EmptyState title="Peers cannot be chosen yet">
          {peers.reason} Industry classification is loaded together with fundamentals (Data Management → Load fundamentals).
        </EmptyState>
      </div>
    );
  }

  return (
    <Card
      title={<span>Peers in {peers.industry}{peers.sector && peers.sector !== peers.industry ? <span className="font-normal text-muted"> · {peers.sector}</span> : null}</span>}
      right={<>{q.isFetching ? <span>updating…</span> : null}{chooser}</>}
      bodyClassName="p-0"
    >
      <div className="overflow-auto">
        <table className="w-max min-w-full border-separate border-spacing-0">
          <thead>
            <tr>
              <th scope="col" className={cn(thBase, "sticky left-0 z-20 min-w-[250px] border-r text-left")}>Company</th>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={cn(thBase, "text-right")}>
                  <Tip side="bottom" content={<ColumnTip c={c} />}><span className="cursor-help">{c.name}</span></Tip>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.isin} onClick={() => navigate({ to: "/company/$id", params: { id: r.isin } })}
                className={cn("group cursor-pointer", r.is_self ? "bg-accent-soft" : "hover:bg-surface-2")} title={r.is_self ? "This company" : `Open ${r.name}`}>
                <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r text-left font-normal", r.is_self ? "bg-accent-soft" : "bg-surface group-hover:bg-surface-2")}>
                  <span className="flex items-center gap-2">
                    <span className={cn("num w-[104px] shrink-0 truncate font-semibold", r.is_self ? "text-accent" : "text-ink")}>{r.symbol}</span>
                    <span className="max-w-[190px] truncate text-muted">{r.name}</span>
                    <BasisBadge basis={typeof r.basis === "string" ? r.basis : null} />
                    {r.is_self ? <Badge tone="accent">this company</Badge> : null}
                  </span>
                </th>
                {columns.map((c) => {
                  const v = r[c.key];
                  const isBest = isNum(v) && best[c.key] === v;
                  return (
                    <td key={c.key} className={cn(tdBase, "num text-right", !isNum(v) && "dash", isBest && "font-semibold text-ink")}
                      title={isNum(v) ? (isBest ? `Best ${c.name} among the companies shown` : undefined) : `${c.name} is not available for ${r.symbol}`}>
                      {isBest ? <span className="rounded bg-up-soft px-1 py-px">★ {fmtUnit(v, c.unit)}</span> : isNum(v) ? fmtUnit(v, c.unit) : DASH}
                    </td>
                  );
                })}
              </tr>
            ))}
            <tr className="bg-surface-2">
              <th scope="row" className={cn(tdBase, "sticky left-0 z-10 border-r border-t border-line-strong bg-surface-2 text-left font-semibold")}>
                <Tip side="right" content={`Median of all ${peers.industry_count ?? 0} companies classified in this industry (not only the ones shown). Half are above, half below.`}>
                  <span className="cursor-help">Industry median <span className="font-normal text-muted">({peers.industry_count} companies)</span></span>
                </Tip>
              </th>
              {columns.map((c) => {
                const v = c.key === "price" ? null : peers.median?.[c.key];
                const why = c.key === "price" ? "A median share price is not meaningful" : `No company in the industry has ${c.name}`;
                return (
                  <td key={c.key} className={cn(tdBase, "num border-t border-line-strong text-right font-semibold", !isNum(v) && "dash")}
                    title={isNum(v) ? `Median ${c.name} across the industry` : why}>
                    {isNum(v) ? fmtUnit(v, c.unit) : DASH}
                  </td>
                );
              })}
            </tr>
          </tbody>
        </table>
      </div>
      <div className="space-y-0.5 border-t border-line px-3.5 py-2 text-[11.5px] leading-relaxed text-faint">
        <div>{peers.note} The companies shown are the nearest by market cap, so like is compared with like.</div>
        <div>★ marks the best value in a column among the companies shown, where the metric has a clear better direction. Click a row to open that company.</div>
      </div>
    </Card>
  );
}
