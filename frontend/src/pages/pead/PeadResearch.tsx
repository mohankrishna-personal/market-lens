import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { RefreshCw } from "lucide-react";
import { Card, PageHeader } from "@/components/States";
import { Button } from "@/components/ui/button";
import { api, post } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import type { PeadStatus } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Calendar } from "./Calendar";
import { Events } from "./Events";
import { EventStudy } from "./EventStudy";
import { Scanner } from "./Scanner";
import { day, when } from "./shared";

const TABS = [
  { key: "scanner", label: "Scanner" },
  { key: "study", label: "Event study" },
  { key: "events", label: "Event database" },
  { key: "calendar", label: "Results calendar" },
] as const;

function StatusBar() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["pead", "status"], queryFn: () => api<PeadStatus>("/api/pead/status"), refetchInterval: 15000 });
  const rebuild = useMutation({
    mutationFn: () => post("/api/data/jobs/pead_events"),
    onSuccess: () => setTimeout(() => qc.invalidateQueries({ queryKey: ["pead"] }), 2000),
  });
  const s = q.data;
  if (!s) return null;
  return (
    <Card bodyClassName="flex flex-wrap items-center gap-x-5 gap-y-1 px-3.5 py-2 text-[12px] text-muted">
      <span><span className="num font-semibold text-ink">{fmtNumber(s.events, 0)}</span> result events · <span className="num font-semibold text-ink">{s.companies}</span> companies · <span className="num font-semibold text-ink">{fmtNumber(s.with_sue, 0)}</span> with SUE</span>
      <span>Day 0 from {day(s.first_day0)} to {day(s.last_day0)}</span>
      <span title="Event times taken from the results announcement rather than the later XBRL listing">{s.from_announcement} timed by the announcement</span>
      <span>Built {s.built_at ? when(s.built_at) : "never"}</span>
      <Button className="ml-auto" onClick={() => rebuild.mutate()} disabled={rebuild.isPending} title="Rebuild events from the filings and prices already loaded (no download)">
        <RefreshCw className={cn(rebuild.isPending && "animate-spin")} />Rebuild events
      </Button>
      {rebuild.isSuccess ? <span className="w-full text-up">Rebuild started in the background (about a minute). Progress shows in Data Management.</span> : null}
      {rebuild.isError ? <span className="w-full text-down">{(rebuild.error as Error).message}</span> : null}
      {s.notes.length ? <ul className="w-full list-disc pl-4 text-[11.5px]">{s.notes.map((n) => <li key={n}>{n}</li>)}</ul> : null}
    </Card>
  );
}

export function PeadResearch() {
  const search = useSearch({ strict: false }) as { tab?: string; event?: string };
  const navigate = useNavigate();
  const tab = TABS.some((t) => t.key === search.tab) ? (search.tab as (typeof TABS)[number]["key"]) : "scanner";
  return (
    <div className="space-y-3 p-4">
      <PageHeader title="PEAD Research"
        subtitle="Post-earnings announcement drift: does a stock keep moving after a surprising result? Every number here is built from exchange filings and end-of-day prices; nothing is estimated or made up." />
      <StatusBar />
      <div role="tablist" aria-label="PEAD sections" className="flex gap-0.5 border-b border-line">
        {TABS.map((t) => (
          <button key={t.key} role="tab" type="button" aria-selected={t.key === tab}
            onClick={() => navigate({ to: "/pead", search: { tab: t.key } })}
            className={cn("h-9 border-b-2 px-3 text-[12.5px] font-medium", t.key === tab ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink")}>
            {t.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={TABS.find((t) => t.key === tab)?.label}>
        {tab === "scanner" ? <Scanner /> : tab === "study" ? <EventStudy /> : tab === "events" ? <Events selected={search.event} /> : <Calendar />}
      </div>
    </div>
  );
}
