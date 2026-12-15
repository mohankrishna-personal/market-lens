import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Loader2, Play, Square, Upload, XCircle } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState, FreshnessChip, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, post } from "@/lib/api";
import { DASH, fmtDate, fmtDateTime } from "@/lib/format";
import type { DataOverview, JobsStatus, JobState, QualityCheck } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ImportWizard } from "./ImportWizard";

const JOB_HELP: Record<string, string> = {
  eod_update: "Fetches every trading day missed since the last load (NSE and BSE end-of-day files), refreshes the security master and rebuilds the screener.",
  backfill: "Extends price history backwards, newest first, at about one request a second. Ten years takes roughly three hours and can be stopped and resumed.",
  load_cached: "Loads files that are already downloaded on this Mac. No network.",
  security_master: "Refreshes the NSE equity list, index constituents and industry classification.",
  snapshot: "Recomputes every screener field from stored data. Takes a few seconds.",
  yahoo_series: "Sensex, USD/INR and Brent crude are not in the NSE files; this refreshes them from Yahoo Finance (shown as delayed).",
  yahoo_fundamentals: "Loads statements from Yahoo Finance as the labelled fallback for companies whose NSE filings are not loaded, and the finer industry used for peers. About 3 seconds a company.",
  nse_filings: "Reads each company's official filings from NSE: quarterly and yearly results (XBRL), shareholding patterns and promoter pledges. "
    + "It takes about 30 requests per company at one a second, so roughly 25 minutes for 50 companies and several hours for 500. "
    + "It can be stopped and resumed, and filings that are already loaded are never downloaded again.",
  announcements: "Fetches the announcements companies made to the exchange over the last few days, for the whole market, and the latest credit-rating "
    + "disclosures. One request per day of announcements. These feed the News & Filings page.",
};

/** Index lists the NSE filings job can work through, largest companies first, with the rough time at about 30 seconds a company. */
const FILING_UNIVERSES: { value: string; label: string }[] = [
  { value: "Nifty 50", label: "Nifty 50 (about 25 minutes)" },
  { value: "Nifty 100", label: "Nifty 100 (about 50 minutes)" },
  { value: "Nifty 200", label: "Nifty 200 (about 1 hour 40 minutes)" },
  { value: "Nifty 500", label: "Nifty 500 (about 4 hours)" },
  { value: "Nifty Total Market", label: "Nifty Total Market, 750 companies (about 6 hours)" },
];
const ANNOUNCEMENT_DAYS = ["1", "3", "7", "14", "30", "60"];

function StatusIcon({ status }: { status: JobState["status"] }) {
  if (status === "running") return <Loader2 className="size-4 animate-spin text-accent" />;
  if (status === "ok") return <CheckCircle2 className="size-4 text-up" />;
  if (status === "partial") return <AlertTriangle className="size-4 text-warn" />;
  if (status === "error") return <XCircle className="size-4 text-down" />;
  return <CircleDashed className="size-4 text-faint" />;
}

function statsLine(stats: Record<string, unknown>): string {
  const keys: [string, string][] = [
    ["days_loaded", "days loaded"], ["loaded", "companies loaded"], ["checked", "companies checked"], ["skipped_fresh", "already up to date"],
    ["files_loaded", "filings loaded"], ["days", "days fetched"], ["new", "new rows"], ["changed", "revised"], ["ratings_new", "new credit ratings"],
    ["filled", "filled"], ["quarantined", "quarantined"], ["errors", "errors"], ["snapshot_rows", "securities in screener"],
  ];
  const line = keys.filter(([k]) => typeof stats[k] === "number").map(([k, label]) => `${(stats[k] as number).toLocaleString("en-IN")} ${label}`).join(" · ");
  // The filings job stops, and says so, when the exchange refuses access.
  return typeof stats.blocked === "string" ? [stats.blocked, line].filter(Boolean).join(" · ") : line;
}

function JobsPanel() {
  const qc = useQueryClient();
  const [years, setYears] = useState("10");
  const [universe, setUniverse] = useState("Nifty 500");
  const [filingsUniverse, setFilingsUniverse] = useState("Nifty 50");
  const [announcementDays, setAnnouncementDays] = useState("7");
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<JobsStatus>("/api/data/jobs"),
    refetchInterval: (q) => (q.state.data?.current || q.state.data?.queued.length ? 1500 : 8000),
  });
  const start = useMutation({
    mutationFn: ({ name, params }: { name: string; params?: Record<string, unknown> }) => post(`/api/data/jobs/${name}`, { params: params ?? {} }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["jobs"] });
      qc.invalidateQueries({ queryKey: ["meta"] });
    },
  });
  const cancel = useMutation({ mutationFn: (name: string) => post(`/api/data/jobs/${name}/cancel`), onSuccess: () => qc.invalidateQueries({ queryKey: ["jobs"] }) });
  const cur = jobs.data?.current;
  const busyNames = new Set([cur?.name, ...(jobs.data?.queued ?? []).map((q) => q.name)].filter(Boolean) as string[]);
  const paramsFor = (name: string): Record<string, unknown> | undefined =>
    name === "backfill" || name === "load_cached" ? { years: Number(years) }
      : name === "yahoo_fundamentals" ? { universe }
        : name === "nse_filings" ? { universe: filingsUniverse }
          : name === "announcements" ? { days: Number(announcementDays) }
            : undefined;

  return (
    <Card title="Jobs" right={<span>One job runs at a time; each is resumable.</span>}>
      {jobs.isLoading ? <SkeletonRows rows={5} className="p-0" /> : jobs.isError ? <ErrorState error={jobs.error} retry={() => jobs.refetch()} /> : (
        <div className="space-y-3">
          {cur ? (
            <div className="rounded-lg border border-accent/40 bg-accent-soft p-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex min-w-0 items-center gap-2 text-[12.5px] font-semibold text-ink">
                  <Loader2 className="size-4 shrink-0 animate-spin text-accent" />
                  <span className="truncate">{cur.label}</span>
                  <span className="num font-normal text-muted">{cur.progress}</span>
                </div>
                <Button size="sm" variant="outline" onClick={() => cancel.mutate(cur.name)}><Square /> Stop</Button>
              </div>
              {cur.total > 0 ? (
                <div className="mt-2">
                  <div className="h-1.5 overflow-hidden rounded-full bg-surface">
                    <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${Math.min(100, (cur.done / cur.total) * 100)}%` }} />
                  </div>
                  <div className="num mt-1 text-[11px] text-muted">{cur.done.toLocaleString("en-IN")} of {cur.total.toLocaleString("en-IN")}</div>
                </div>
              ) : null}
            </div>
          ) : null}
          <div className="grid grid-cols-1 gap-2 lg:grid-cols-2">
            {(jobs.data?.available ?? []).map((j) => (
              <div key={j.name} className="flex items-start justify-between gap-3 rounded-lg border border-line p-2.5">
                <div className="min-w-0">
                  <div className="text-[12.5px] font-semibold text-ink">{j.label}</div>
                  <div className="mt-0.5 text-[11.5px] leading-snug text-muted">{JOB_HELP[j.name]}</div>
                  {j.name === "backfill" || j.name === "load_cached" ? (
                    <label className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
                      Years
                      <Select value={years} onChange={(e) => setYears(e.target.value)} className="h-6 text-[11.5px]">
                        {["1", "3", "5", "10", "15"].map((y) => <option key={y} value={y}>{y}</option>)}
                      </Select>
                    </label>
                  ) : null}
                  {j.name === "yahoo_fundamentals" ? (
                    <label className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
                      Companies
                      <Select value={universe} onChange={(e) => setUniverse(e.target.value)} className="h-6 text-[11.5px]">
                        <option value="Nifty 50">Nifty 50</option>
                        <option value="Nifty 500">Nifty 500</option>
                        <option value="Nifty Total Market">Nifty Total Market (750)</option>
                        <option value="all">All active NSE companies (slow)</option>
                      </Select>
                    </label>
                  ) : null}
                  {j.name === "nse_filings" ? (
                    <label className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
                      Companies
                      <Select value={filingsUniverse} onChange={(e) => setFilingsUniverse(e.target.value)} className="h-6 text-[11.5px]" aria-label="Companies to load filings for">
                        {FILING_UNIVERSES.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
                      </Select>
                    </label>
                  ) : null}
                  {j.name === "announcements" ? (
                    <label className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-muted">
                      Days back
                      <Select value={announcementDays} onChange={(e) => setAnnouncementDays(e.target.value)} className="h-6 text-[11.5px]" aria-label="Days of announcements to fetch">
                        {ANNOUNCEMENT_DAYS.map((d) => <option key={d} value={d}>{d}</option>)}
                      </Select>
                    </label>
                  ) : null}
                </div>
                <Button size="sm" variant={j.name === "eod_update" ? "primary" : "outline"} disabled={busyNames.has(j.name) || start.isPending}
                  aria-label={`${busyNames.has(j.name) ? "Queued" : "Run"}: ${j.label}`}
                  onClick={() => start.mutate({ name: j.name, params: paramsFor(j.name) })}>
                  <Play /> {busyNames.has(j.name) ? "Queued" : "Run"}
                </Button>
              </div>
            ))}
          </div>
          {start.isError ? <div className="text-[12px] text-down">{(start.error as Error).message}</div> : null}
          {jobs.data?.recent.length ? (
            <div>
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-faint">This session</div>
              <div className="divide-y divide-line rounded-lg border border-line">
                {jobs.data.recent.map((r, i) => (
                  <div key={`${r.name}-${i}`} className="flex items-start gap-2 px-2.5 py-1.5 text-[12px]">
                    <StatusIcon status={r.status} />
                    <div className="min-w-0 flex-1">
                      <span className="font-medium text-ink">{r.label}</span>
                      <span className="ml-2 text-faint">{fmtDateTime(r.finished_at)}</span>
                      <div className="text-muted">{r.message ?? (statsLine(r.stats) || r.status)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </Card>
  );
}

function SourcesPanel() {
  const q = useQuery({ queryKey: ["data-overview"], queryFn: () => api<DataOverview>("/api/data/overview"), refetchInterval: 20_000 });
  return (
    <Card title="Sources" bodyClassName="p-0" right={q.data ? <span>{q.data.schedule}</span> : null}>
      {q.isLoading ? <SkeletonRows rows={8} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : q.data ? (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-[12.5px]">
              <thead>
                <tr className="border-b border-line bg-surface-2 text-[10.5px] uppercase tracking-wide text-muted">
                  <th className="px-3 py-2 text-left font-semibold">Source</th>
                  <th className="px-2 py-2 text-left font-semibold">Kind</th>
                  <th className="px-2 py-2 text-right font-semibold">Rows</th>
                  <th className="px-2 py-2 text-left font-semibold">Coverage</th>
                  <th className="px-2 py-2 text-left font-semibold">From</th>
                  <th className="px-2 py-2 text-left font-semibold">To</th>
                  <th className="px-3 py-2 text-left font-semibold">Last retrieved</th>
                </tr>
              </thead>
              <tbody>
                {q.data.sources.map((s) => (
                  <tr key={s.key} className="border-b border-line/70 last:border-b-0">
                    <td className="px-3 py-1.5">
                      <div className="flex items-center gap-1.5 font-medium text-ink">
                        {s.status === "ok" ? <CheckCircle2 className="size-3.5 text-up" /> : s.status === "planned" || s.status === "off" ? <CircleDashed className="size-3.5 text-faint" /> : <AlertTriangle className="size-3.5 text-warn" />}
                        {s.name}
                        {s.status === "planned" ? <Badge tone="neutral">planned</Badge> : s.status === "off" ? <Badge tone="neutral">off</Badge> : s.status === "empty" ? <Badge tone="warn">empty</Badge> : null}
                      </div>
                      {s.note ? <div className="pl-5 text-[11.5px] text-faint">{s.note}</div> : null}
                    </td>
                    <td className="px-2 py-1.5"><Tip content={`${q.data.labels[s.label] ?? s.label}. Licence: ${s.licence}.`}><span><FreshnessChip label={s.label} /></span></Tip></td>
                    <td className="num px-2 py-1.5 text-right">{s.rows ? s.rows.toLocaleString("en-IN") : DASH}</td>
                    <td className="px-2 py-1.5 text-muted">{s.coverage || DASH}</td>
                    <td className="num px-2 py-1.5 text-muted">{fmtDate(s.first)}</td>
                    <td className="num px-2 py-1.5 text-muted">{fmtDate(s.last)}</td>
                    <td className="num px-3 py-1.5 text-muted">{s.retrieved_at ? fmtDateTime(s.retrieved_at) : DASH}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-1 border-t border-line px-3 py-2 text-[11.5px] text-muted">
            {Object.entries(q.data.labels).map(([k, v]) => (
              <span key={k} className="flex items-center gap-1.5"><FreshnessChip label={k} /> {v}</span>
            ))}
          </div>
          <div className="border-t border-line px-3 py-1.5 text-[11px] text-faint">Data folder: <span className="num">{q.data.data_dir}</span></div>
        </>
      ) : null}
    </Card>
  );
}

function QualityPanel() {
  const q = useQuery({ queryKey: ["data-quality"], queryFn: () => api<{ checks: QualityCheck[]; checked_at: string }>("/api/data/quality"), staleTime: 30_000 });
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Card title="Data quality" bodyClassName="p-0" right={q.data ? <span>checked {fmtDateTime(q.data.checked_at)}</span> : null}>
      {q.isLoading ? <SkeletonRows rows={8} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <div className="divide-y divide-line">
          {q.data?.checks.map((c) => {
            const expandable = c.sample.length > 0;
            const isOpen = open === c.key;
            return (
              <div key={c.key}>
                <button
                  type="button"
                  disabled={!expandable}
                  onClick={() => setOpen(isOpen ? null : c.key)}
                  className={cn("flex w-full items-start gap-2 px-3 py-2 text-left", expandable && "hover:bg-surface-2")}
                >
                  {c.severity === "ok" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-up" /> : c.severity === "warn" ? <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-down" />}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2 text-[12.5px] font-medium text-ink">
                      {c.title}
                      {c.count > 0 ? <span className="num rounded bg-surface-3 px-1.5 text-[11px] text-muted">{c.count.toLocaleString("en-IN")}</span> : null}
                      <span className="text-[11px] font-normal text-faint">{c.severity === "ok" ? "fine" : c.severity === "warn" ? "worth a look" : "needs attention"}</span>
                    </div>
                    <div className="text-[11.5px] leading-snug text-muted">{c.detail}</div>
                  </div>
                  {expandable ? (isOpen ? <ChevronDown className="mt-1 size-4 text-faint" /> : <ChevronRight className="mt-1 size-4 text-faint" />) : null}
                </button>
                {isOpen && expandable ? (
                  <div className="overflow-x-auto bg-surface-2 px-3 py-2">
                    <table className="text-[11.5px]">
                      <thead><tr>{Object.keys(c.sample[0]).map((k) => <th key={k} className="px-2 py-1 text-left font-semibold capitalize text-muted">{k.replace(/_/g, " ")}</th>)}</tr></thead>
                      <tbody>
                        {c.sample.map((row, i) => (
                          <tr key={i}>{Object.values(row).map((v, j) => <td key={j} className="num px-2 py-0.5 text-ink">{v === null ? DASH : typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}</td>)}</tr>
                        ))}
                      </tbody>
                    </table>
                    {c.count > c.sample.length ? <div className="mt-1 text-[11px] text-faint">Showing {c.sample.length} of {c.count.toLocaleString("en-IN")}.</div> : null}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

interface QRow { id: number; dataset: string; source: string; file: string; raw: string; reason: string; created_at: string }

function QuarantinePanel() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["quarantine"], queryFn: () => api<{ rows: QRow[]; summary: { dataset: string; reason: string; rows: number }[] }>("/api/data/quarantine") });
  const resolve = useMutation({ mutationFn: (id: number) => post(`/api/data/quarantine/${id}/resolve`), onSuccess: () => qc.invalidateQueries({ queryKey: ["quarantine"] }) });
  return (
    <Card title="Quarantine" bodyClassName="p-0" right={<span>Malformed rows are held here, never loaded and never silently dropped.</span>}>
      {q.isLoading ? <SkeletonRows rows={4} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.rows.length ? (
        <EmptyState className="py-8" icon={<CheckCircle2 className="size-5 text-up" />} title="Nothing in quarantine">Every row in the loaded files passed validation.</EmptyState>
      ) : (
        <>
          <div className="flex flex-wrap gap-1.5 border-b border-line px-3 py-2">
            {q.data.summary.map((s) => <Badge key={`${s.dataset}-${s.reason}`} tone="warn">{s.rows.toLocaleString("en-IN")} × {s.dataset}: {s.reason}</Badge>)}
          </div>
          <div className="max-h-[320px] overflow-auto">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 bg-surface-2">
                <tr className="text-[10.5px] uppercase tracking-wide text-muted">
                  <th className="px-3 py-1.5 text-left font-semibold">Dataset</th><th className="px-2 py-1.5 text-left font-semibold">Reason</th>
                  <th className="px-2 py-1.5 text-left font-semibold">File</th><th className="px-2 py-1.5 text-left font-semibold">Row</th><th className="px-3 py-1.5" />
                </tr>
              </thead>
              <tbody>
                {q.data.rows.map((r) => (
                  <tr key={r.id} className="border-t border-line/70 align-top">
                    <td className="px-3 py-1.5 text-muted">{r.dataset}</td>
                    <td className="px-2 py-1.5 text-ink">{r.reason}</td>
                    <td className="num px-2 py-1.5 text-muted">{r.file}</td>
                    <td className="num max-w-[420px] truncate px-2 py-1.5 text-faint" title={r.raw}>{r.raw}</td>
                    <td className="px-3 py-1 text-right"><Button size="sm" variant="ghost" onClick={() => resolve.mutate(r.id)} title="Mark as reviewed">Dismiss</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  );
}

interface RunRow { id: number; job: string; started_at: string; finished_at: string | null; status: string; rows_new: number; rows_changed: number; rows_quarantined: number; message: string | null }

function RunsPanel() {
  const q = useQuery({ queryKey: ["runs"], queryFn: () => api<{ runs: RunRow[] }>("/api/data/runs"), refetchInterval: 15_000 });
  return (
    <Card title="Run history" bodyClassName="p-0">
      {q.isLoading ? <SkeletonRows rows={4} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.runs.length ? (
        <EmptyState className="py-8" title="No runs yet" />
      ) : (
        <div className="max-h-[260px] overflow-auto">
          <table className="w-full text-[12px]">
            <thead className="sticky top-0 bg-surface-2">
              <tr className="text-[10.5px] uppercase tracking-wide text-muted">
                <th className="px-3 py-1.5 text-left font-semibold">Job</th><th className="px-2 py-1.5 text-left font-semibold">Finished</th>
                <th className="px-2 py-1.5 text-left font-semibold">Status</th><th className="px-2 py-1.5 text-right font-semibold">New</th>
                <th className="px-2 py-1.5 text-right font-semibold">Revised</th><th className="px-3 py-1.5 text-right font-semibold">Quarantined</th>
              </tr>
            </thead>
            <tbody>
              {q.data.runs.map((r) => (
                <tr key={r.id} className="border-t border-line/70" title={r.message ?? undefined}>
                  <td className="px-3 py-1.5 text-ink">{r.job}</td>
                  <td className="num px-2 py-1.5 text-muted">{r.finished_at ? fmtDateTime(r.finished_at) : "running"}</td>
                  <td className="px-2 py-1.5"><Badge tone={r.status === "ok" ? "up" : r.status === "error" ? "down" : r.status === "running" ? "accent" : "warn"}>{r.status}</Badge></td>
                  <td className="num px-2 py-1.5 text-right">{r.rows_new.toLocaleString("en-IN")}</td>
                  <td className="num px-2 py-1.5 text-right">{r.rows_changed.toLocaleString("en-IN")}</td>
                  <td className="num px-3 py-1.5 text-right">{r.rows_quarantined.toLocaleString("en-IN")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function DataManagement() {
  const [importing, setImporting] = useState(false);
  return (
    <div className="space-y-3 p-4">
      <PageHeader
        title="Data Management"
        subtitle="Where every number comes from, how fresh it is, and what needs attention. Everything stays on this Mac."
        right={<Button variant="primary" size="md" onClick={() => setImporting(true)}><Upload /> Import statements</Button>}
      />
      <JobsPanel />
      <SourcesPanel />
      <div className="grid grid-cols-1 gap-3 2xl:grid-cols-2">
        <QualityPanel />
        <div className="space-y-3">
          <QuarantinePanel />
          <RunsPanel />
        </div>
      </div>
      <ImportWizard open={importing} onOpenChange={setImporting} />
    </div>
  );
}
