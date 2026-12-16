import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowDown, ArrowUp, Crosshair, X } from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, del, patch, post } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, fmtPct, fmtPrice, isNum } from "@/lib/format";
import { useWatchlists } from "@/lib/hooks";
import type { TrackerRow } from "@/lib/types";
import { cn } from "@/lib/utils";
import { AddStock } from "./AddStock";

type Payload = { rows: TrackerRow[]; as_of: string | null; notes: Record<string, string> };
type SortKey = keyof TrackerRow | "accel" | "pead_score";

const signed = (v: number | null | undefined, d = 1, unit = "%") => (isNum(v)
  ? <span className={cn("num", v > 0 ? "text-up" : v < 0 ? "text-down" : "")}>{v > 0 ? "+" : v < 0 ? "−" : ""}{fmtNumber(Math.abs(v), d)}{unit}</span>
  : <span className="text-faint">{DASH}</span>);

function Growths({ g, quarters }: { g: (number | null)[]; quarters: string[] }) {
  return (
    <Tip content={quarters.length ? quarters.map((q, i) => `${fmtDate(q)}: ${isNum(g[i]) ? fmtPct(g[i]!, 1, true) : "—"}`).join(" · ") : "No quarterly figures loaded."}>
      <span className="num inline-flex gap-1 text-[11.5px]">
        {[...g].reverse().map((x, i) => <span key={i} className={cn(isNum(x) ? (x >= 0 ? "text-up" : "text-down") : "text-faint")}>{isNum(x) ? Math.round(x) : "—"}</span>)}
      </span>
    </Tip>
  );
}

function sortValue(r: TrackerRow, key: SortKey): number | string | null {
  if (key === "accel") return r.acceleration?.profit_accel ?? r.acceleration?.sales_accel ?? null;
  if (key === "pead_score") return r.pead?.pead_score ?? null;
  const v = r[key as keyof TrackerRow];
  return typeof v === "number" || typeof v === "string" ? v : null;
}

export function MasterTracker() {
  const qc = useQueryClient();
  const lists = useWatchlists();
  const q = useQuery({ queryKey: ["master-tracker"], queryFn: () => api<Payload>("/api/master-tracker") });
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean } | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const changed = () => void qc.invalidateQueries({ queryKey: ["master-tracker"] });
  const add = useMutation({ mutationFn: (body: { isin?: string; watchlist_id?: number }) => post("/api/master-tracker", body), onSuccess: changed });
  const upd = useMutation({ mutationFn: ({ isin, body }: { isin: string; body: Record<string, unknown> }) => patch(`/api/master-tracker/${isin}`, body), onSuccess: changed });
  const remove = useMutation({ mutationFn: (isin: string) => del(`/api/master-tracker/${isin}`), onSuccess: changed });
  const rows = useMemo(() => {
    const all = q.data?.rows ?? [];
    if (!sort) return all;
    return [...all].sort((a, b) => {
      const x = sortValue(a, sort.key), y = sortValue(b, sort.key);
      if (x === null) return 1;
      if (y === null) return -1;
      const d = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
      return sort.desc ? -d : d;
    });
  }, [q.data, sort]);
  if (q.isLoading) return <SkeletonRows rows={6} />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const notes = q.data!.notes;
  const H = ({ k, children, tip, left }: { k?: SortKey; children: ReactNode; tip?: string; left?: boolean }) => {
    const active = k && sort?.key === k;
    const btn = (
      <button type="button" disabled={!k} onClick={() => k && setSort({ key: k, desc: active ? !sort!.desc : true })}
        className={cn("flex h-8 w-full items-center gap-1 px-2 text-[11px] font-semibold uppercase tracking-wide text-muted", left ? "justify-start" : "justify-end", k && "hover:text-ink")}>
        {children}{active ? (sort!.desc ? <ArrowDown className="size-3 text-accent" /> : <ArrowUp className="size-3 text-accent" />) : null}
      </button>
    );
    return <th scope="col" className="sticky top-0 z-10 border-b border-line bg-surface-2 p-0 font-normal">{tip ? <Tip content={tip} side="bottom">{btn}</Tip> : btn}</th>;
  };
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <AddStock existing={new Set(rows.map((r) => r.isin))} busy={add.isPending} onAdd={(hit) => add.mutate({ isin: hit.isin })} />
        <Select value="" aria-label="Add every company of a watchlist" className="h-7" onChange={(e) => { if (e.target.value) add.mutate({ watchlist_id: Number(e.target.value) }); }}>
          <option value="">Add a whole watchlist…</option>
          {(lists.data?.watchlists ?? []).map((w) => <option key={w.id} value={w.id}>{w.name} ({w.items})</option>)}
        </Select>
        <span className="text-[11.5px] text-faint">{q.data!.as_of ? `End-of-day data, ${fmtDate(q.data!.as_of)}` : null}{sort ? " · sorted view" : ""}</span>
      </div>
      {rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line-strong bg-surface">
          <EmptyState icon={<Crosshair className="size-5" />} title="Your best ideas, in one table">
            Add the companies you are most interested in. Each row brings together earnings acceleration, relative strength, institutional buying,
            the scorecard, the latest PEAD stage and your own conviction and note.
          </EmptyState>
        </div>
      ) : (
        <div className="max-h-[560px] overflow-auto rounded-xl border border-line bg-surface">
          <table className="w-full border-separate border-spacing-0 whitespace-nowrap text-[12.5px]">
            <thead>
              <tr>
                <H k="symbol" left>Symbol</H>
                <H k="price">Price</H>
                <H k="change_pct">Day</H>
                <H k="rs_rank" tip="Relative strength rank 1-99 (3, 6, 9 and 12-month returns, our published formula).">RS</H>
                <H k="return_3m">3M</H>
                <H k="from_52w_high" tip="Percent below the 52-week high.">From high</H>
                <H k="accel" tip={notes.acceleration}>Sales · Profit YoY</H>
                <H k="institutional_change" tip={notes.institutional}>FII+DII Δ</H>
                <H k="composite_score" tip="Composite score 0-100 (our own scorecard model).">Score</H>
                <H k="pead_score" tip={notes.pead}>PEAD</H>
                <H k="red_flags">Flags</H>
                <H k="conviction">Conviction</H>
                <H left>My note</H>
                <th className="sticky top-0 z-10 w-8 border-b border-line bg-surface-2" aria-label="Remove" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.isin} className="hover:bg-surface-2">
                  <td className="border-b border-line/70 px-2 py-1">
                    <Link to="/company/$id" params={{ id: r.isin }} search={{}} className="font-medium text-accent hover:underline">{r.symbol}</Link>
                    {r.held_in.length ? <Tip content={`Held in: ${r.held_in.join(", ")}`}><Badge tone="accent" className="ml-1.5">held</Badge></Tip> : null}
                    <div className="max-w-[180px] truncate text-[11px] text-faint">{r.name}</div>
                  </td>
                  <td className="num border-b border-line/70 px-2 text-right">{isNum(r.price) ? fmtPrice(r.price) : DASH}</td>
                  <td className="border-b border-line/70 px-2 text-right">{signed(r.change_pct, 2)}</td>
                  <td className="num border-b border-line/70 px-2 text-right">{isNum(r.rs_rank) ? Math.round(r.rs_rank) : DASH}</td>
                  <td className="border-b border-line/70 px-2 text-right">{signed(r.return_3m)}</td>
                  <td className="border-b border-line/70 px-2 text-right">{isNum(r.from_52w_high) ? <span className="num">{fmtPct(r.from_52w_high, 1)}</span> : DASH}</td>
                  <td className="border-b border-line/70 px-2 text-right">
                    {r.acceleration ? (
                      <span className="inline-flex items-center gap-2">
                        <Growths g={r.acceleration.sales_yoy} quarters={r.acceleration.quarters} />
                        <span className="text-faint">·</span>
                        <Growths g={r.acceleration.profit_yoy} quarters={r.acceleration.quarters} />
                        {r.acceleration.accelerating ? <Badge tone="up">accelerating</Badge> : null}
                      </span>
                    ) : <Tip content="No quarterly results loaded for this company."><span className="cursor-help text-faint">{DASH}</span></Tip>}
                  </td>
                  <td className="border-b border-line/70 px-2 text-right">{signed(r.institutional_change, 2, " pp")}</td>
                  <td className="num border-b border-line/70 px-2 text-right">{isNum(r.composite_score) ? Math.round(r.composite_score) : DASH}</td>
                  <td className="border-b border-line/70 px-2 text-right">
                    {r.pead ? (
                      <Tip content={`Latest result: Day 0 ${fmtDate(r.pead.day0)}, ${r.pead.sessions_since ?? "—"} sessions ago; SUE ${isNum(r.pead.sue) ? fmtNumber(r.pead.sue, 2) : "—"}`}>
                        <Link to="/pead" search={{ tab: "events", event: r.pead.event_id }} className="inline-flex items-center gap-1 hover:underline">
                          <span className="text-[11.5px] text-muted">{r.pead.stage ?? ""}</span><span className="num text-ink">{isNum(r.pead.pead_score) ? Math.round(r.pead.pead_score) : DASH}</span>
                        </Link>
                      </Tip>
                    ) : <Tip content="No result in the last 130 sessions in PEAD Research."><span className="cursor-help text-faint">{DASH}</span></Tip>}
                  </td>
                  <td className="num border-b border-line/70 px-2 text-right">{isNum(r.red_flags) ? (r.red_flags ? <span className="text-warn">{r.red_flags}</span> : "0") : DASH}</td>
                  <td className="border-b border-line/70 px-2 text-right">
                    <Select value={r.conviction ?? ""} aria-label={`Conviction for ${r.symbol}`} className="h-6 text-[12px]"
                      onChange={(e) => upd.mutate({ isin: r.isin, body: { conviction: e.target.value ? Number(e.target.value) : null } })}>
                      <option value="">—</option>{[1, 2, 3, 4, 5].map((c) => <option key={c} value={c}>{"★".repeat(c)}</option>)}
                    </Select>
                  </td>
                  <td className="min-w-[200px] border-b border-line/70 px-2">
                    {editing === r.isin ? (
                      <input autoFocus value={draft} maxLength={2000} aria-label={`Note for ${r.symbol}`} onChange={(e) => setDraft(e.target.value)}
                        onBlur={() => { if (draft !== (r.note ?? "")) upd.mutate({ isin: r.isin, body: { note: draft.trim() } }); setEditing(null); }}
                        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); if (e.key === "Escape") setEditing(null); e.stopPropagation(); }}
                        className="h-6 w-full rounded border border-accent bg-surface px-1.5 text-[12.5px] text-ink focus:outline-none" />
                    ) : (
                      <button type="button" onClick={() => { setDraft(r.note ?? ""); setEditing(r.isin); }} className="w-full truncate text-left text-muted hover:text-ink" title={r.note ?? "Add a note"}>
                        {r.note || <span className="text-faint">Add a note…</span>}
                      </button>
                    )}
                  </td>
                  <td className="border-b border-line/70 px-1">
                    <button type="button" aria-label={`Remove ${r.symbol}`} onClick={() => remove.mutate(r.isin)} className="rounded p-0.5 text-faint hover:bg-down-soft hover:text-down"><X className="size-3.5" /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-[11px] text-faint">Sales and profit: year-on-year growth of the last three quarters, oldest first (hover for dates). {notes.institutional}</p>
    </div>
  );
}
