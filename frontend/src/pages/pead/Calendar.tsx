import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { useWatchlists } from "@/lib/hooks";
import type { PeadCalendarRow } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ArNum, day, SueCell } from "./shared";

const th = "whitespace-nowrap border-b border-line bg-surface-2 px-2.5 py-1.5 text-left text-[10.5px] font-semibold uppercase tracking-wide text-muted";
const td = "border-b border-line/70 px-2.5 py-[5px] text-[12.5px]";

export function Calendar() {
  const [days, setDays] = useState(30);
  const [watchlist, setWatchlist] = useState<number | null>(null);
  const lists = useWatchlists();
  const q = useQuery({
    queryKey: ["pead", "calendar", days, watchlist],
    queryFn: () => api<{ rows: PeadCalendarRow[]; from: string; to: string; source: string; note: string }>(`/api/pead/calendar${qs({ days, watchlist })}`),
  });
  const today = new Date().toISOString().slice(0, 10);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Days ahead" value={String(days)} onChange={(e) => setDays(Number(e.target.value))} className="w-[160px]">
          {[7, 14, 30, 60, 90].map((n) => <option key={n} value={n}>Next {n} days</option>)}
        </Select>
        <Select aria-label="Watchlist" value={watchlist === null ? "" : String(watchlist)} onChange={(e) => setWatchlist(e.target.value ? Number(e.target.value) : null)} className="w-[220px]">
          <option value="">All companies</option>
          {(lists.data?.watchlists ?? []).map((l) => <option key={l.id} value={l.id}>Watchlist: {l.name}</option>)}
        </Select>
        {q.data ? <span className="text-[12px] text-muted">{q.data.note}</span> : null}
      </div>
      <Card title={<span>Results board meetings {q.data ? <span className="font-normal text-muted">· {day(q.data.from)} to {day(q.data.to)} · {q.data.rows.length} meetings</span> : null}</span>}
        right={<span>Source: {q.data?.source ?? "NSE"}</span>} bodyClassName="p-0">
        {q.isLoading ? <SkeletonRows rows={10} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.rows.length ? (
          <EmptyState title="No results meetings notified for this period">The exchange's daily files list meetings as companies notify them, usually two to three weeks ahead.</EmptyState>
        ) : (
          <div className="max-h-[640px] overflow-y-auto">
            <table className="w-full border-separate border-spacing-0">
              <thead className="sticky top-0"><tr>
                <th className={th}>Meeting</th><th className={th}>Company</th><th className={th}>Purpose (as notified)</th>
                <th className={cn(th, "text-right")}>Last result</th><th className={cn(th, "text-right")}>Its SUE</th><th className={cn(th, "text-right")}>Its CAR +2..+20</th>
              </tr></thead>
              <tbody>
                {q.data.rows.map((r) => (
                  <tr key={`${r.symbol}${r.meeting_date}`} className={r.meeting_date < today ? "opacity-60" : undefined}>
                    <td className={cn(td, "num whitespace-nowrap")}>{day(r.meeting_date)}</td>
                    <td className={td}>
                      <Link to="/company/$id" params={{ id: r.isin ?? r.symbol }} className="font-semibold text-ink hover:text-accent">{r.symbol}</Link>
                      <span className="ml-1.5 text-[11.5px] text-muted">{r.name}</span>
                    </td>
                    <td className={cn(td, "max-w-[420px] truncate text-muted")} title={r.purpose}>{r.purpose}</td>
                    <td className={cn(td, "text-right")}>{r.last_result ?? <span className="text-faint" title="This company's filings are not loaded">not loaded</span>}</td>
                    <td className={cn(td, "text-right")}><SueCell v={r.last_sue} reason={r.has_filings ? "Not enough history" : "Filings not loaded"} /></td>
                    <td className={cn(td, "text-right")}><ArNum v={r.last_car_d2_20} why={r.has_filings ? "Window not complete" : "Filings not loaded"} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
