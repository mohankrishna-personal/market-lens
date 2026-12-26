import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, post } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { JobsStatus, JobState, MetaStatus } from "@/lib/types";
import { cn } from "@/lib/utils";

const JOB = "eod_update";
type Outcome = { tone: "ok" | "warn"; text: string };

/** What a finished update achieved, in plain words. Never claims newer prices than NSE's own latest session. */
export function refreshOutcome(job: JobState | undefined, before: string | null | undefined, after: MetaStatus): Outcome {
  const have = after.nse_as_of;
  const day = have ? fmtDate(have) : null;
  const kept = day ? ` You have prices up to ${day}.` : "";
  if (!job || job.status === "error") return { tone: "warn", text: `The refresh did not finish${job?.message ? `: ${job.message}` : ""}.${kept}` };
  if (job.status === "cancelled") return { tone: "warn", text: `The refresh was stopped.${kept}` };
  const newer = Boolean(have && (!before || have > before));
  if (job.status === "partial" && !newer) {
    return { tone: "warn", text: `Some exchange files could not be fetched${job.message ? ` (${job.message})` : ""}.${kept} Try again in a few minutes.` };
  }
  const side = job.status === "partial" || Object.keys(job.stats ?? {}).some((k) => k.endsWith("_error"))
    ? " Some other feeds could not be updated; Data Management has the details." : "";
  if (newer) return { tone: side ? "warn" : "ok", text: `Updated: prices now run to ${day}.${side}` };
  if (!day) return { tone: "warn", text: `The exchanges returned no prices.${side}` };
  if (have! < after.expected_latest) {
    return { tone: "warn", text: `The exchanges returned nothing newer than ${day}, though ${fmtDate(after.expected_latest)} was expected. Try again later.${side}` };
  }
  return { tone: side ? "warn" : "ok", text: `Already up to date: ${day} is the latest published session. Each day's prices come out in the evening.${side}` };
}

/** Fetches the latest end-of-day files now, follows the job, says what it found and redraws the open page.
 *  It also redraws the page when an automatic update brings new data. */
export function RefreshButton({ meta, pollMs = 1500 }: { meta: MetaStatus | undefined; pollMs?: number }) {
  const qc = useQueryClient();
  const alive = useRef(true);
  const [step, setStep] = useState<string | null>(null);
  const [note, setNote] = useState<Outcome | null>(null);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const redraw = useCallback(() => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "meta" && q.queryKey[0] !== "jobs" }), [qc]);
  const stamp = meta ? `${meta.as_of}|${meta.snapshot?.built_at}` : null;
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (!stamp) return;
    if (seen.current && seen.current !== stamp) void redraw();
    seen.current = stamp;
  }, [stamp, redraw]);

  const run = useMutation({
    mutationFn: async () => {
      const before = meta?.nse_as_of;
      await post(`/api/data/jobs/${JOB}`, { params: {} });
      void qc.invalidateQueries({ queryKey: ["meta"] });
      let status = await api<JobsStatus>("/api/data/jobs");
      while (alive.current && (status.current?.name === JOB || status.queued.some((j) => j.name === JOB))) {
        qc.setQueryData(["jobs"], status);
        setStep(status.current?.name === JOB ? status.current.progress || "starting" : `waiting for “${status.current?.label ?? "another job"}” to finish`);
        await new Promise((r) => setTimeout(r, pollMs));
        status = await api<JobsStatus>("/api/data/jobs");
      }
      const after = await api<MetaStatus>("/api/meta/status");
      qc.setQueryData(["meta"], after);
      qc.setQueryData(["jobs"], status);
      return refreshOutcome(status.recent.find((j) => j.name === JOB), before, after);
    },
    onMutate: () => setNote({ tone: "ok", text: "Fetching the latest NSE and BSE end-of-day files. You can keep working; this page updates by itself." }),
    onSuccess: (o) => { setNote(o); void redraw(); },
    onError: (e: Error) => setNote({ tone: "warn", text: `The refresh could not be followed: ${e.message}` }),
    onSettled: () => setStep(null),
  });
  useEffect(() => {
    if (!note) return;
    const t = setTimeout(() => setNote(null), run.isPending ? 8000 : 20000);
    return () => clearTimeout(t);
  }, [note, run.isPending]);

  const elsewhere = meta?.jobs?.name === JOB;               // the evening update, or one started in Data Management
  const busy = run.isPending || elsewhere;
  return (
    <div className="relative shrink-0">
      <Button size="sm" onClick={() => run.mutate()} disabled={busy} aria-label={busy ? "Refreshing data" : "Refresh data"} className="px-2"
        title={busy ? `Refreshing: ${step ?? meta?.jobs?.progress ?? "starting"}` : "Fetch the latest NSE and BSE end-of-day data now"}>
        <RefreshCw className={cn(busy && "animate-spin")} />
        <span className="hidden sm:inline">{busy ? "Refreshing" : "Refresh"}</span>
      </Button>
      {note ? (
        <div role="status" className="fade-in absolute right-0 top-full z-50 mt-1.5 flex w-[min(330px,80vw)] items-start gap-2 rounded-lg border border-line-strong bg-surface px-3 py-2 text-[12px] leading-relaxed shadow-pop">
          <span className={cn("min-w-0 flex-1", note.tone === "warn" ? "text-warn" : "text-ink")}>{note.text}</span>
          <button type="button" aria-label="Dismiss" onClick={() => setNote(null)} className="rounded p-0.5 text-faint hover:text-ink"><X className="size-3" /></button>
        </div>
      ) : null}
    </div>
  );
}
