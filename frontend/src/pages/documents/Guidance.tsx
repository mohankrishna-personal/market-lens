import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import { ArrowLeft, Loader2, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, post } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import type { GuidanceSearch } from "@/router";
import { GuidanceGrid } from "./GuidanceGrid";
import { AiBadge, markWords, useJob } from "./shared";
import type { AiJob, GuidanceCell, GuidanceChange, GuidanceRow, GuidanceStatement, GuidanceTable } from "./types";

const WORDS: Record<GuidanceChange, string> = { raised: "▲ Raised", lowered: "▼ Lowered", maintained: "= Maintained", later: "▼ Later", earlier: "▲ Earlier" };
/** Higher is not better for these: raised capex, debt or tax is stated without a colour. */
const NEUTRAL = new Set(["capex", "debt", "tax_rate"]);

function ChangeBadge({ cell, measure }: { cell: GuidanceCell; measure: string }) {
  if (!cell.against && !cell.said) return null;
  if (!cell.change) {
    return cell.why ? (
      <Tip content={<div className="max-w-[300px]">Not compared with {cell.against}: {cell.why.charAt(0).toLowerCase() + cell.why.slice(1)}.</div>}>
        <span tabIndex={0} className="cursor-help text-[11px] text-faint underline decoration-dotted underline-offset-2">not comparable</span>
      </Tip>
    ) : null;
  }
  const tone = cell.change === "maintained" || NEUTRAL.has(measure) ? "neutral" : cell.change === "raised" || cell.change === "earlier" ? "up" : cell.change === "later" ? "warn" : "down";
  return (
    <Tip content={cell.said ? (
      <div className="max-w-[340px]"><div className="mb-1 text-faint">The figures are for different periods, but management said so (p. {cell.said.page}):</div>“{cell.said.sentence}”</div>
    ) : <div className="max-w-[300px]">{cell.against}: {cell.from ?? "no figure"}<br />This call: {cell.to ?? "no figure"}</div>}>
      <span tabIndex={0} className="cursor-help"><Badge tone={tone}>{WORDS[cell.change]}{cell.said ? ", they said" : ` vs ${cell.against}`}</Badge></span>
    </Tip>
  );
}

/** One quotation, under each figure it gives (a sentence can state this year's figure and next year's). */
function Statement({ group, docId, company }: { group: GuidanceStatement[]; docId: string; company: string }) {
  const s = group[0];
  return (
    <div className="space-y-0.5">
      {group.filter((g) => g.value).map((g) => (
        <div key={`${g.value}-${g.period_said}`} className="text-[12.5px] font-semibold text-ink">
          {g.value}
          {g.period_said && !g.value.toLowerCase().includes(g.period_said.toLowerCase()) ? <span className="ml-1 font-normal text-muted">{g.period_said}</span> : null}
        </div>
      ))}
      {group.some((g) => g.not_committed) ? <div className="text-[11px] text-warn">not a commitment</div> : null}
      <div className="text-[11.5px] leading-snug text-muted">
        <span className="line-clamp-5" title={`${s.speaker ?? "Management"}: “${s.sentence}${s.after ? ` ${s.after}` : ""}”`}>“{s.sentence}{s.after ? <span className="text-faint"> {s.after}</span> : null}”</span>{" "}
        <Link to="/documents" search={{ doc: docId, page: s.page, q: markWords(s.sentence) || undefined, from: "guidance", company }}
          className="num whitespace-nowrap text-[11.5px] text-accent hover:underline" title={`${s.speaker ?? "Management"}: open this page of the transcript`}>p. {s.page}</Link>
        {s.also.length ? <span className="num text-faint" title="The same figure was given again on these pages"> also p. {s.also.join(", ")}</span> : null}
      </div>
    </div>
  );
}

function bySentence(items: GuidanceStatement[]): GuidanceStatement[][] {
  const groups = new Map<string, GuidanceStatement[]>();
  for (const i of items) groups.set(i.sentence, [...(groups.get(i.sentence) ?? []), i]);
  return [...groups.values()];
}

function Grid({ t, rows }: { t: GuidanceTable; rows: GuidanceRow[] }) {
  const order = t.columns.map((_, i) => i).reverse();        // newest call first: it is the one that counts
  return (
    <div className="overflow-x-auto">
      <table className="w-full table-fixed border-collapse text-left" aria-label={`Guidance by quarter: ${t.company}`} style={{ minWidth: 130 + t.columns.length * 185 }}>
        <thead className="border-b border-line bg-surface-2 text-[11px] font-semibold uppercase tracking-wide text-muted">
          <tr>
            <th className="sticky left-0 z-10 w-[130px] bg-surface-2 px-3 py-2">About</th>
            {order.map((i) => t.columns[i]).map((c) => (
              <th key={c.period_end} className="px-3 py-2 align-bottom">
                <Link to="/documents" search={{ doc: c.doc_id, from: "guidance", company: t.symbol ?? t.isin }} className="text-ink hover:text-accent" title="Open this transcript">{c.period} call</Link>
                <div className="num text-[10.5px] font-normal normal-case text-faint">
                  {!c.readable ? "no readable text" : !c.read ? "not read yet" : `filed ${fmtDate(c.published_at)}`}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.measure}-${r.about}`} className="border-b border-line align-top last:border-0">
              <th scope="row" className="sticky left-0 z-10 bg-surface px-3 py-2 text-[12.5px] font-semibold text-ink">
                {r.label}
                <div className="text-[11.5px] font-normal text-muted">{r.about}</div>
              </th>
              {order.map((i) => [r.cells[i], i] as const).map(([cell, i]) => (
                <td key={t.columns[i].period_end} className="space-y-1.5 px-3 py-2">
                  {cell.items.length ? (
                    <>
                      <ChangeBadge cell={cell} measure={r.measure} />
                      {bySentence(cell.items).map((g) => <Statement key={g[0].sentence} group={g} docId={t.columns[i].doc_id} company={t.symbol ?? t.isin} />)}
                    </>
                  ) : (
                    <span className="dash" title={t.columns[i].read ? "No statement about this was found in this call" : "This transcript has not been read yet"}>—</span>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CompanyGuidance({ id }: { id: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["guidance", id], queryFn: () => api<GuidanceTable>(`/api/guidance/${encodeURIComponent(id)}`) });
  const [jobId, setJobId] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [show, setShow] = useState<"repeated" | "all">("repeated");
  useEffect(() => { if (q.data?.job?.status === "running") setJobId(q.data.job.id); }, [q.data?.job]);
  const job = useJob<GuidanceTable>(jobId);
  const j = job.data;
  useEffect(() => {
    if (j?.status !== "done") return;
    setNotes(j.result?.notes ?? []);
    setJobId(null);
    void qc.invalidateQueries({ queryKey: ["guidance"] });
    void qc.invalidateQueries({ queryKey: ["documents"] });
  }, [j, qc]);
  const start = useMutation({ mutationFn: () => post<AiJob<GuidanceTable>>(`/api/guidance/${encodeURIComponent(id)}`), onMutate: () => setNotes([]), onSuccess: (x) => setJobId(x.id) });

  if (q.isLoading) return <Card><SkeletonRows rows={6} /></Card>;
  if (q.error) return <Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const t = q.data!;
  const failed = j && (j.status === "error" || j.status === "unavailable");
  const running = Boolean(jobId) && !failed && j?.status !== "done";
  const repeated = t.rows.filter((r) => r.comparable && r.cells.filter((c) => c.items.length).length > 1);
  const rows = show === "all" || !repeated.length ? t.rows : repeated;
  const read = t.columns.filter((c) => c.read);
  return (
    <div className="space-y-3">
      <Card bodyClassName="flex flex-wrap items-center gap-x-3 gap-y-2 px-3.5 py-2.5">
        <div className="min-w-0">
          <div className="text-[13.5px] font-semibold text-ink">{t.company}</div>
          <div className="text-[11.5px] text-muted">
            {read.length ? `${read.length} call${read.length > 1 ? "s" : ""} read, ${read[0].period} to ${read[read.length - 1].period}` : "No call read for guidance yet"}
            {t.pending ? ` · ${t.pending} in your library not read yet` : ""}
          </div>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {t.rows.length ? (
            <Segmented label="Which statements" value={show} onChange={setShow}
              options={[{ value: "repeated", label: `In two or more calls (${repeated.length})` }, { value: "all", label: `Everything (${t.rows.length})` }]} />
          ) : null}
          <Button variant={t.rows.length ? "outline" : "primary"} onClick={() => start.mutate()} disabled={running || start.isPending}>
            {running ? <Loader2 className="animate-spin" /> : <Sparkles />}{running ? "Reading" : t.rows.length ? "Check for a new call" : "Read the last five calls"}
          </Button>
        </div>
        {running ? (
          <div role="status" className="w-full text-[12px] text-muted">
            {j?.progress ?? "Starting"}{j ? <span className="num text-faint"> · {fmtNumber(j.elapsed / 60, 0)} min so far</span> : null}. The AI on this Mac needs a few minutes a
            call. You can leave this page; finished calls are kept.
          </div>
        ) : null}
        {failed ? <div role="alert" className="w-full text-[12px] text-down">{j.error}</div> : null}
        {start.isError ? <div role="alert" className="w-full text-[12px] text-down">{(start.error as Error).message}</div> : null}
        {notes.map((n) => <div key={n} className="w-full text-[12px] text-warn">{n}</div>)}
      </Card>
      {t.rows.length ? (
        <>
          <Card bodyClassName="p-0"><Grid t={t} rows={rows} /></Card>
          <p className="px-1 text-[11.5px] text-muted">{t.note}</p>
        </>
      ) : running ? null : (
        <Card>
          <EmptyState title={read.length ? "No guidance found in these calls" : "Not read yet"}>
            {read.length ? "Management gave no forward-looking statement that passed the checks."
              : "Press the button to fetch the company's latest call transcripts from NSE and line up what management said about the future, quarter by quarter."}
          </EmptyState>
        </Card>
      )}
    </div>
  );
}

/** Concall Guidance: the grid of companies, or everything one company's management said, topic by topic. */
export function ConcallGuidance() {
  const { company } = useSearch({ strict: false }) as GuidanceSearch;
  return (
    <div className="space-y-2.5 p-4">
      <PageHeader title="Concall Guidance" subtitle="What managements said about the future on their earnings calls, quarter by quarter, and what changed." right={<AiBadge />} />
      {company ? (
        <>
          <Link to="/guidance" className="inline-flex items-center gap-1 text-[12.5px] text-accent hover:underline"><ArrowLeft className="size-3.5" />All companies</Link>
          <CompanyGuidance key={company} id={company} />
        </>
      ) : <GuidanceGrid />}
    </div>
  );
}
