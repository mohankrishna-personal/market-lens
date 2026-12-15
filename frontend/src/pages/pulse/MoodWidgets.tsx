import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { EmptyState, ErrorState } from "@/components/States";
import { TimeChart } from "@/components/TimeChart";
import { Badge } from "@/components/ui/badge";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, qs } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, isNum } from "@/lib/format";
import { useFormulas } from "@/lib/hooks";
import type { MoodPayload, MoodReading } from "@/lib/types";
import { cn } from "@/lib/utils";

const ZONE_TONE: Record<string, { bg: string; text: string }> = {
  "Extreme Fear": { bg: "var(--down-fill)", text: "text-down" },
  Fear: { bg: "var(--down-soft)", text: "text-down" },
  Greed: { bg: "var(--up-soft)", text: "text-up" },
  "Extreme Greed": { bg: "var(--up-fill)", text: "text-up" },
};

export function useMood(days = 250) {
  return useQuery({ queryKey: ["pulse-mood", days], queryFn: () => api<MoodPayload>(`/api/pulse/mood${qs({ days })}`), staleTime: 60_000 });
}

function rawText(r: { unit: string }, v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  if (r.unit === "pct") return `${fmtNumber(v, 1)}%`;
  if (r.unit === "count") return `${v > 0 ? "+" : ""}${fmtNumber(v, 0)}`;
  return fmtNumber(v, 2);
}

/** The headline number, its zone in words, and where it sits on a 0-100 scale split into the four zones. */
export function MoodScale({ score, zone, compact }: { score: number | null; zone: string | null; compact?: boolean }) {
  const zones = ["Extreme Fear", "Fear", "Greed", "Extreme Greed"];
  return (
    <div>
      <div className="flex items-baseline gap-2">
        <span className={cn("num font-semibold leading-none text-ink", compact ? "text-[26px]" : "text-[34px]")}>{isNum(score) ? fmtNumber(score, 0) : DASH}</span>
        <span className={cn("text-[14px] font-semibold", zone ? ZONE_TONE[zone]?.text : "text-muted")}>{zone ?? "No reading"}</span>
      </div>
      <div className="relative mt-2" role="img" aria-label={isNum(score) ? `Market Mood ${fmtNumber(score, 0)} of 100: ${zone}` : "Market Mood not available"}>
        <div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full">
          {zones.map((z) => <div key={z} className="flex-1" style={{ background: ZONE_TONE[z].bg }} />)}
        </div>
        {isNum(score) ? (
          <div className="absolute -top-1 h-[18px] w-1 -translate-x-1/2 rounded-full bg-ink ring-2 ring-surface" style={{ left: `${Math.max(0, Math.min(100, score))}%` }} />
        ) : null}
      </div>
      {!compact ? (
        <div className="mt-1 grid grid-cols-4 text-[10.5px] text-faint">
          <span>Extreme fear</span><span className="text-center">Fear 25</span><span className="text-center">50 Greed</span><span className="text-right">Extreme greed</span>
        </div>
      ) : null}
    </div>
  );
}

function ScoreBar({ v }: { v: number | null }) {
  if (!isNum(v)) return <span className="text-faint">{DASH}</span>;
  return (
    <span className="flex items-center justify-end gap-1.5">
      <span className="relative h-1.5 w-14 overflow-hidden rounded-full bg-surface-3">
        <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${v}%`, background: "var(--s1)" }} />
      </span>
      <span className="num w-7 text-right text-ink">{fmtNumber(v, 0)}</span>
    </span>
  );
}

const STATE_LABEL: Record<MoodReading["state"], string> = { ok: "", stale: "stale", warming: "building history", missing: "not available" };

function ReadingDetail({ r }: { r: MoodReading }) {
  const rows = r.history.map((h) => ({ date: h.date, raw: h.raw, score: h.score }));
  return (
    <div className="grid grid-cols-1 gap-3 border-t border-line/70 bg-surface-2/60 px-3 py-2.5 md:grid-cols-2">
      <div>
        <div className="mb-1 text-[11px] font-medium text-muted">{r.name}: value</div>
        <TimeChart rows={rows} series={[{ key: "raw", name: r.name }]} height={130} ariaLabel={`${r.name} history`}
          fmt={(v) => rawText(r, v)} />
      </div>
      <div>
        <div className="mb-1 text-[11px] font-medium text-muted">Sub-score (0-100, against its last 250 sessions)</div>
        <TimeChart rows={rows} series={[{ key: "score", name: "Sub-score" }]} height={130} yDomain={[0, 100]} ariaLabel={`${r.name} sub-score history`}
          refLines={[{ y: 50 }]} fmt={(v) => fmtNumber(v, 0)} />
      </div>
    </div>
  );
}

/** The gauge with its seven readings: raw value, sub-score, and why any is left out. Click a row for its history. */
export function MoodWidget() {
  const q = useMood(250);
  const formulas = useFormulas();
  const [open, setOpen] = useState<string | null>(null);
  if (q.isLoading) return <SkeletonRows rows={8} className="p-0" />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const m = q.data!;
  if (m.score === null || m.score === undefined) {
    return (
      <EmptyState className="py-6" title="Market Mood is not available yet">
        {m.note}
        {m.missing?.length ? (
          <ul className="mt-2 space-y-0.5 text-left text-[11.5px]">{m.missing.map((r) => <li key={r.key}><span className="text-ink">{r.name}:</span> {r.reason}</li>)}</ul>
        ) : null}
      </EmptyState>
    );
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-[240px] flex-1"><MoodScale score={m.score} zone={m.zone} /></div>
        <div className="text-right text-[11.5px] text-muted">
          <div>End of day, {fmtDate(m.as_of)}</div>
          <div>{m.used} of {m.of} readings</div>
          {m.behind ? <div className="text-warn">Latest session {fmtDate(m.latest_session)} is not scored yet</div> : null}
        </div>
      </div>
      {m.note ? <div className="rounded-md bg-warn-soft px-2.5 py-1.5 text-[11.5px] text-warn">{m.note}</div> : null}
      <table className="w-full text-[12px]">
        <thead>
          <tr className="text-[10.5px] uppercase tracking-wide text-faint">
            <th className="py-1 text-left font-semibold">Reading</th>
            <th className="py-1 text-right font-semibold">Value</th>
            <th className="py-1 text-right font-semibold">Sub-score</th>
          </tr>
        </thead>
        <tbody>
          {m.readings.map((r) => {
            const f = formulas[r.formula_id];
            return (
              <FragmentRow key={r.key} open={open === r.key} onToggle={() => setOpen(open === r.key ? null : r.key)}
                detail={<ReadingDetail r={r} />}>
                <td className="py-1.5 pr-2">
                  <Tip content={
                    <div className="max-w-[320px] space-y-1">
                      <div className="font-semibold">{r.name}</div>
                      <div className="text-muted">{r.why}</div>
                      {f ? <div className="text-muted">Formula: {f.formula}</div> : null}
                      <div className="text-muted">{r.higher_means === "fear" ? "Higher means more fear (inverted in the gauge)." : "Higher means more greed."}</div>
                      <div className="text-faint">Source: {r.source}{r.date ? `, ${fmtDate(r.date)}` : ""}.</div>
                      {r.reason ? <div className="text-warn">{r.reason}</div> : null}
                    </div>
                  }>
                    <span className="flex flex-wrap items-center gap-x-1.5" tabIndex={0}>
                      <span className={cn(r.used ? "text-ink" : "text-muted")}>{r.name}</span>
                      {!r.used ? <Badge tone={r.state === "missing" ? "warn" : "neutral"}>{STATE_LABEL[r.state] || "left out"}</Badge> : null}
                    </span>
                  </Tip>
                </td>
                <td className="num py-1.5 text-right text-ink">{rawText(r, r.raw)}</td>
                <td className="py-1.5 pl-2"><ScoreBar v={r.used ? r.score : null} /></td>
              </FragmentRow>
            );
          })}
        </tbody>
      </table>
      <div className="text-[11px] leading-snug text-faint">{m.method} Click a reading for its history. Our own model; not investment advice.</div>
    </div>
  );
}

function FragmentRow({ children, detail, open, onToggle }: { children: React.ReactNode; detail: React.ReactNode; open: boolean; onToggle: () => void }) {
  return (
    <>
      <tr className="cursor-pointer border-t border-line/70 hover:bg-surface-2" onClick={onToggle} aria-expanded={open}>{children}</tr>
      {open ? <tr><td colSpan={3} className="p-0">{detail}</td></tr> : null}
    </>
  );
}

const RANGES = [{ value: "126", label: "6M" }, { value: "250", label: "1Y" }, { value: "500", label: "2Y" }, { value: "1250", label: "5Y" }];

/** The gauge over time, with the fear and greed extremes shaded. */
export function MoodHistoryWidget() {
  const [days, setDays] = useState("250");
  const q = useMood(Number(days));
  if (q.isLoading) return <SkeletonRows rows={6} className="p-0" />;
  if (q.isError) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const rows = (q.data?.history ?? []).map((h) => ({ date: h.date, score: h.score }));
  return (
    <div className="space-y-2">
      <div className="flex justify-end"><Segmented label="Range" value={days} onChange={setDays} options={RANGES} /></div>
      {rows.length ? (
        <TimeChart rows={rows} series={[{ key: "score", name: "Market Mood" }]} height={190} yDomain={[0, 100]} ariaLabel="Market Mood history"
          bands={[{ from: 0, to: 25, tone: "down" }, { from: 75, to: 100, tone: "up" }]} refLines={[{ y: 50 }]} fmt={(v) => fmtNumber(v, 0)} />
      ) : <EmptyState className="py-6" title="No history yet">{q.data?.note}</EmptyState>}
      <div className="text-[11px] text-faint">Shaded: extreme fear (below 25) and extreme greed (75 and above). Days with fewer than four readings have no value.</div>
    </div>
  );
}
