import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { ArrowLeft, ChevronLeft, ChevronRight, ExternalLink, ImageIcon, Loader2, MessageSquareText, Pencil, Sparkles } from "lucide-react";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { BasisBadge } from "@/components/Num";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, post } from "@/lib/api";
import { DASH, fmtDate, fmtDateTime, fmtNumber, fmtPct, fmtUnit, isNum } from "@/lib/format";
import { native } from "@/lib/native";
import { cn } from "@/lib/utils";
import { EditFiling } from "./Library";
import { AuthImage, DocTypeBadge, fmtBytes, Highlighted, useJob } from "./shared";
import type { AiJob, ConcallView, DocPage, GuidanceItem, ReportedTable, ToneResult } from "./types";

/** Character ranges of the searched words in a page, so they can be marked. */
export function termMarks(text: string, query: string | undefined): [number, number][] {
  if (!query) return [];
  const terms = [...query.matchAll(/"([^"]+)"|(\S+)/g)].map((m) => (m[1] ?? m[2]).toLowerCase().replace(/[^a-z0-9%&\- ]/g, "")).filter((t) => t.length > 1);
  const low = text.toLowerCase();
  const marks: [number, number][] = [];
  for (const t of terms) {
    const stem = t.length > 4 && !t.includes(" ") ? t.replace(/(ings?|ed|es|s)$/, "") : t;
    let at = low.indexOf(stem);
    while (at >= 0 && marks.length < 400) {
      const before = at === 0 ? " " : low[at - 1];
      if (!/[a-z0-9]/.test(before)) {
        let end = at + stem.length;
        while (end < low.length && /[a-z]/.test(low[end]) && end - at < stem.length + 4) end++;
        marks.push([at, end]);
      }
      at = low.indexOf(stem, at + stem.length);
    }
  }
  marks.sort((a, b) => a[0] - b[0]);
  return marks.filter((m, i) => i === 0 || m[0] >= marks[i - 1][1]);
}

const TOPIC_ACTUALS: Record<string, string[]> = { revenue: ["revenue", "interest_earned", "nii"], margin: ["opm"], profit: ["pat", "operating_profit", "eps"] };

function PageLink({ page, onPage, label }: { page: number; onPage: (p: number) => void; label?: string }) {
  return (
    <button type="button" onClick={() => onPage(page)} className="num whitespace-nowrap text-[11.5px] text-accent hover:underline" title="Open this page">
      {label ?? `p. ${page}`}
    </button>
  );
}

function Quote({ text }: { text: string }) {
  return (
    <Tip content={<div className="max-w-[360px]"><div className="mb-1 text-faint">The words this rests on, as found on the page:</div>“{text}”</div>}>
      <span tabIndex={0} className="cursor-help text-[11px] text-faint underline decoration-dotted underline-offset-2">quote</span>
    </Tip>
  );
}

function ToneCard({ tone }: { tone: ToneResult }) {
  const score = isNum(tone.score) ? tone.score : null;
  return (
    <Card title="Tone of the call" right={<span>{tone.scope}</span>}>
      <div className="space-y-2 text-[12.5px]">
        <div className="flex flex-wrap items-baseline gap-3">
          <Tip content={<div className="max-w-[340px] space-y-1"><div className="font-semibold">Concall tone score</div><div>{tone.method}</div><div className="text-faint">Formula id: {tone.formula_id}. Range −1 (all negative words) to +1 (all positive).</div></div>}>
            <span tabIndex={0} className="num cursor-help text-[22px] font-semibold text-ink">{score === null ? DASH : `${score > 0 ? "+" : score < 0 ? "−" : ""}${fmtNumber(Math.abs(score), 2, "international")}`}</span>
          </Tip>
          <span className="text-muted">{score === null ? tone.reason ?? "Not enough words to score." : tone.label}</span>
        </div>
        <div className="num text-[12px] text-muted">
          {fmtNumber(tone.positive, 0)} positive · {fmtNumber(tone.negative, 0)} negative · {fmtNumber(tone.uncertain, 0)} uncertain words, out of {fmtNumber(tone.words, 0)}
          {tone.negated_positive ? ` · ${tone.negated_positive} negated positives counted as negative` : ""}
        </div>
        {tone.top_positive.length || tone.top_negative.length ? (
          <div className="grid grid-cols-2 gap-3 text-[11.5px]">
            <div><div className="mb-0.5 text-faint">Most used positive words</div>{tone.top_positive.map(([w, n]) => <span key={w} className="mr-2 inline-block text-up">{w} <span className="num text-faint">{n}</span></span>)}</div>
            <div><div className="mb-0.5 text-faint">Most used negative words</div>{tone.top_negative.map(([w, n]) => <span key={w} className="mr-2 inline-block text-down">{w} <span className="num text-faint">{n}</span></span>)}</div>
          </div>
        ) : null}
        {tone.analysts && isNum(tone.analysts.score) ? (
          <div className="text-[12px] text-muted">Analysts' questions: {tone.analysts.score > 0 ? "+" : tone.analysts.score < 0 ? "−" : ""}{fmtNumber(Math.abs(tone.analysts.score), 2, "international")} ({fmtNumber(tone.analysts.words, 0)} words).</div>
        ) : null}
        <div className="text-[11.5px] text-faint">A word count, kept apart from every figure: it describes the wording, not the results.</div>
      </div>
    </Card>
  );
}

function ReportedCard({ rep }: { rep: ReportedTable }) {
  return (
    <Card title="Reported results for this quarter" right={<span className="flex items-center gap-1.5"><BasisBadge basis={rep.basis} />from the filed results, not from the AI</span>} bodyClassName="p-0">
      <table className="w-full text-[12px]">
        <thead className="border-b border-line text-left text-[11px] text-faint">
          <tr>
            <th className="py-1.5 pl-3.5 font-medium">Filed figure</th>
            {rep.columns.map((c) => <th key={c.period_end} className="px-2 py-1.5 text-right font-medium" title={c.label}>{c.period}</th>)}
            <th className="py-1.5 pl-2 pr-3.5 text-right font-medium">YoY</th>
          </tr>
        </thead>
        <tbody>
          {rep.rows.map((r) => (
            <tr key={r.key} className="border-b border-line last:border-0">
              <td className="py-1.5 pl-3.5 text-muted">{r.label}</td>
              {r.values.map((v, i) => <td key={i} className="num px-2 py-1.5 text-right text-ink">{isNum(v) ? fmtUnit(v, r.unit) : <span className="dash" title="Not in the filed results for this quarter">{DASH}</span>}</td>)}
              <td className="num py-1.5 pl-2 pr-3.5 text-right">{isNum(r.yoy_pct) ? fmtPct(r.yoy_pct, 1, true) : <span className="dash" title="No year-earlier figure to compare (or a ratio row)">{DASH}</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="px-3.5 py-2 text-[11.5px] text-faint">
        Source: {rep.source}, {rep.status}{rep.filed_at ? `, filed ${fmtDateTime(rep.filed_at)}` : ""}.{" "}
        <Link to="/company/$id" params={{ id: rep.link.path.split("/").pop() ?? "" }} search={{ tab: rep.link.tab }} className="text-accent hover:underline">All quarters</Link>
      </div>
    </Card>
  );
}

function actualsFor(rep: ReportedTable | null, topic: string): ReactNode {
  if (!rep) return null;
  const keys = TOPIC_ACTUALS[topic] ?? [];
  const rows = rep.rows.filter((r) => keys.includes(r.key));
  if (!rows.length) return null;
  return (
    <span className="num text-[11.5px] text-muted">
      Reported {rep.columns[0]?.period}: {rows.map((r) => `${r.label} ${isNum(r.values[0]) ? fmtUnit(r.values[0], r.unit) : DASH}${isNum(r.yoy_pct) ? ` (${fmtPct(r.yoy_pct, 1, true)} YoY)` : ""}`).join(" · ")}
    </span>
  );
}

function GuidanceList({ items, onPage, rep }: { items: GuidanceItem[]; onPage?: (p: number) => void; rep: ReportedTable | null }) {
  return (
    <ul className="space-y-2">
      {items.map((g, i) => (
        <li key={i} className="text-[12.5px]">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <Badge tone="neutral" className="capitalize">{g.topic}</Badge>
            <span className="text-ink">{g.statement}</span>
            {onPage ? <PageLink page={g.page} onPage={onPage} /> : <span className="num text-[11.5px] text-faint">p. {g.page}</span>}
            <Quote text={g.quote} />
          </div>
          <div className="mt-0.5 pl-1">{actualsFor(rep, g.topic)}</div>
        </li>
      ))}
    </ul>
  );
}

function SummaryPanel({ docId, onPage }: { docId: string; onPage: (p: number) => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const view = useQuery({ queryKey: ["documents", "summary", docId], queryFn: () => api<ConcallView>(`/api/documents/${docId}/summary`) });
  const [jobId, setJobId] = useState<string | null>(null);
  useEffect(() => {
    if (view.data?.job && view.data.job.status === "running") setJobId(view.data.job.id);
  }, [view.data?.job]);
  const job = useJob<ConcallView>(jobId);
  const start = useMutation({
    mutationFn: () => post<AiJob<ConcallView>>(`/api/documents/${docId}/summary`),
    onSuccess: (j) => setJobId(j.id),
  });
  const j = job.data;
  useEffect(() => {
    if (j && j.status === "done") {
      void qc.invalidateQueries({ queryKey: ["documents"] });
      setJobId(null);
    }
  }, [j, qc]);
  const [showDropped, setShowDropped] = useState(false);
  if (view.isLoading) return <SkeletonRows rows={6} />;
  if (view.error) return <ErrorState error={view.error} retry={() => view.refetch()} />;
  const v = view.data!;
  const s = v.summary;
  const running = Boolean(jobId) && j?.status !== "done" && j?.status !== "error" && j?.status !== "unavailable";
  return (
    <div className="space-y-3">
      {v.tone ? <ToneCard tone={v.tone} /> : null}
      {v.reported ? <ReportedCard rep={v.reported} /> : null}
      <Card
        title="Summary by the local AI"
        right={s ? <span>{s.engine.model} · {fmtDateTime(s.created_at)}</span> : null}
      >
        {!v.can_summarise ? (
          <div className="text-[12.5px] text-muted">{v.why_not}</div>
        ) : running ? (
          <div className="flex items-start gap-2 text-[12.5px] text-muted">
            <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin" />
            <div>
              <div className="text-ink">{j?.progress ?? "Starting…"}</div>
              <div className="num text-[11.5px]">{j ? `${fmtNumber(j.elapsed, 0)} s so far.` : ""} The model reads a few pages at a time, so a long call takes several minutes. You can leave this page; the summary is saved when it finishes.</div>
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            {!s ? (
              <p className="text-[12.5px] text-muted">
                Extracts the operating metrics, management's guidance, the main points and the risks raised. Every item must quote the page it comes from;
                code then checks the quotation is on that page and every figure in the item is too, and drops anything that fails.
              </p>
            ) : null}
            <Button variant={s ? "outline" : "primary"} onClick={() => start.mutate()} disabled={start.isPending}>
              <Sparkles />{s ? "Summarise again" : "Summarise with the local AI"}
            </Button>
            {j?.status === "unavailable" || j?.status === "error" ? <div className="text-[12.5px] text-down">{j.error}</div> : null}
            {start.isError ? <div className="text-[12.5px] text-down">{(start.error as Error).message}</div> : null}
          </div>
        )}
      </Card>
      {v.previous_guidance ? (
        <Card title={`Last quarter's guidance (${v.previous_guidance.period} call) against this quarter's results`}>
          {v.previous_guidance.available && v.previous_guidance.items?.length ? (
            <div className="space-y-1.5">
              <GuidanceList items={v.previous_guidance.items} rep={v.reported} />
              {v.previous_guidance.doc_id ? (
                <button type="button" className="text-[11.5px] text-accent hover:underline" onClick={() => navigate({ to: "/documents", search: { doc: v.previous_guidance?.doc_id ?? undefined } })}>Open the {v.previous_guidance.period} transcript</button>
              ) : null}
              <div className="text-[11.5px] text-faint">The reported figures come from the filed results. Whether guidance was met is for you to judge: the app does not score it.</div>
            </div>
          ) : (
            <div className="text-[12.5px] text-muted">
              {v.previous_guidance.available ? "Last quarter's summary has no guidance items." : v.previous_guidance.reason}
              {v.previous_guidance.doc_id && !v.previous_guidance.available ? (
                <button type="button" className="ml-1 text-accent hover:underline" onClick={() => navigate({ to: "/documents", search: { doc: v.previous_guidance?.doc_id ?? undefined } })}>Open it to summarise it</button>
              ) : null}
            </div>
          )}
        </Card>
      ) : null}
      {s ? (
        <>
          <Card title="Operating and financial metrics stated on the call" right={<span>{s.metrics.length} items</span>} bodyClassName="p-0">
            {s.metrics.length ? (
              <table className="w-full text-[12px]">
                <thead className="border-b border-line text-left text-[11px] text-faint">
                  <tr><th className="py-1.5 pl-3.5 font-medium">Metric</th><th className="px-2 py-1.5 font-medium">As stated</th><th className="px-2 py-1.5 font-medium">Period</th><th className="py-1.5 pl-2 pr-3.5" /></tr>
                </thead>
                <tbody>
                  {s.metrics.map((m, i) => (
                    <tr key={i} className="border-b border-line last:border-0">
                      <td className="py-1.5 pl-3.5 text-ink">{m.metric}</td>
                      <td className="num px-2 py-1.5 text-ink">{m.value}</td>
                      <td className="px-2 py-1.5 text-muted">{m.period || <span className="text-faint" title="The call did not say which period">not stated</span>}</td>
                      <td className="whitespace-nowrap py-1.5 pl-2 pr-3.5 text-right"><PageLink page={m.page} onPage={onPage} /> <Quote text={m.quote} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <div className="p-3.5 text-[12.5px] text-muted">No metric passed the checks.</div>}
          </Card>
          <Card title="Guidance: what management said about the future">
            {s.guidance.length ? <GuidanceList items={s.guidance} onPage={onPage} rep={v.reported} /> : <div className="text-[12.5px] text-muted">No forward-looking statement passed the checks.</div>}
          </Card>
          <div className="grid gap-3 lg:grid-cols-2">
            <Card title="Main points">
              {s.highlights.length ? (
                <ul className="space-y-1.5 text-[12.5px]">{s.highlights.map((h, i) => <li key={i} className="text-ink">{h.text} <PageLink page={h.page} onPage={onPage} /> <Quote text={h.quote} /></li>)}</ul>
              ) : <div className="text-[12.5px] text-muted">None passed the checks.</div>}
            </Card>
            <Card title="Risks and concerns raised">
              {s.risks.length ? (
                <ul className="space-y-1.5 text-[12.5px]">{s.risks.map((h, i) => <li key={i} className="text-ink">{h.text} <PageLink page={h.page} onPage={onPage} /> <Quote text={h.quote} /></li>)}</ul>
              ) : <div className="text-[12.5px] text-muted">None passed the checks.</div>}
            </Card>
          </div>
          <div className="rounded-lg bg-surface-2 px-3 py-2 text-[11.5px] text-muted">
            {s.checks} {s.dropped_count ? (
              <>
                {s.dropped_count} item{s.dropped_count === 1 ? " was" : "s were"} left out.{" "}
                <button type="button" className="text-accent hover:underline" onClick={() => setShowDropped((x) => !x)}>{showDropped ? "Hide" : "Show"} why</button>
              </>
            ) : "Nothing was left out."} Read {s.parts} part{s.parts === 1 ? "" : "s"} of {s.pages} pages in {fmtNumber(s.seconds, 0)} s with {s.engine.model}, on this Mac.
            {s.unread_pages?.length ? (
              <div className="mt-1 text-warn">
                The model's reply for page{s.unread_pages.length === 1 && !s.unread_pages[0].includes("-") ? "" : "s"} {s.unread_pages.join(", ")} could not be read,
                even after reading {s.unread_pages.length === 1 ? "it" : "them"} in smaller parts, so nothing from {s.unread_pages.length === 1 ? "that page" : "those pages"} is
                included. Summarise again to retry, or read {s.unread_pages.length === 1 ? "it" : "them"} yourself.
              </div>
            ) : null}
            {showDropped ? (
              <ul className="mt-1.5 list-disc space-y-0.5 pl-4">{s.dropped.map((d, i) => <li key={i}><span className="capitalize">{d.kind}</span>: “{d.text}”: {d.reason}.</li>)}</ul>
            ) : null}
          </div>
        </>
      ) : null}
    </div>
  );
}

/** `guidance` is set when the page was opened from Concall Guidance, so the back link returns there. */
export function DocumentView({ docId, page: initialPage, query, guidance }: { docId: string; page?: number; query?: string; guidance?: { company?: string } }) {
  const navigate = useNavigate();
  const [page, setPage] = useState(initialPage ?? 1);
  const [image, setImage] = useState(false);
  const [editing, setEditing] = useState(false);
  const [jump, setJump] = useState("");
  useEffect(() => setPage(initialPage ?? 1), [docId, initialPage]);
  const q = useQuery({ queryKey: ["documents", "page", docId, page], queryFn: () => api<DocPage>(`/api/documents/${docId}/pages/${page}`), placeholderData: (p) => p });
  const openPdf = useMutation({ mutationFn: () => post(`/api/documents/${docId}/open`) });
  const doc = q.data?.document;
  const marks = useMemo(() => (q.data ? termMarks(q.data.text, query) : []), [q.data, query]);
  const go = (p: number) => {
    if (!doc) return;
    const next = Math.min(doc.pages, Math.max(1, p));
    setPage(next);
    navigate({ to: "/documents", search: { doc: docId, page: next, q: query, ...(guidance ? { from: "guidance", company: guidance.company } : {}) }, replace: true });
  };
  if (q.isLoading) return <SkeletonRows rows={10} />;
  if (q.error && !doc) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!doc) return <EmptyState title="That document is not in the library" />;
  const summarisable = doc.doc_type === "concall_transcript" || doc.doc_type === "presentation";
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <button type="button" className="mb-1 inline-flex items-center gap-1 text-[12px] text-muted hover:text-ink" onClick={() => (guidance ? navigate({ to: "/guidance", search: guidance }) : navigate({ to: "/documents", search: query ? { tab: "search", q: query } : {} }))}>
            <ArrowLeft className="size-3.5" />{guidance ? "Back to Concall Guidance" : query ? "Back to the search" : "Library"}
          </button>
          <h2 className="text-[16px] font-semibold text-ink">{doc.display_title}</h2>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">
            <DocTypeBadge type={doc.doc_type} label={doc.doc_type_label} />
            {doc.isin ? <Link to="/company/$id" params={{ id: doc.symbol ?? doc.isin }} className="hover:text-accent">{doc.company}</Link> : <span className="text-warn">Not linked to a company</span>}
            <span>{doc.period_label ?? "period not set"}</span>
            <span className="num">{fmtNumber(doc.pages, 0)} pages · {fmtBytes(doc.bytes)}</span>
            {doc.published_at ? <span>published {fmtDate(doc.published_at.slice(0, 10))}</span> : null}
            {doc.source_url ? <button type="button" className="hover:text-accent" onClick={() => void native.openExternal(doc.source_url ?? "")}>exchange filing ↗</button> : null}
            {doc.filed_by === "auto" ? <span className="text-faint" title={Object.entries(doc.filing_evidence).map(([k, v]) => `${k}: ${v}`).join("; ")}>filed automatically</span> : <span className="text-faint">filed by you</span>}
          </div>
          {doc.note ? <div className="mt-1 text-[12px] text-warn">{doc.note}</div> : null}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => navigate({ to: "/documents", search: { tab: "assistant", doc: docId } })}><MessageSquareText />Ask about this document</Button>
          <Button onClick={() => setEditing(true)}><Pencil />Correct filing</Button>
          <Button onClick={() => openPdf.mutate()}><ExternalLink />Open in Preview</Button>
        </div>
        {editing ? <EditFiling doc={doc} open={editing} onOpenChange={setEditing} /> : null}
      </div>
      <div className={cn("grid gap-3", summarisable && "xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]")}>
        <Card
          title={
            <span className="flex items-center gap-1.5">
              <Button variant="ghost" size="icon" aria-label="Previous page" disabled={page <= 1} onClick={() => go(page - 1)}><ChevronLeft /></Button>
              <span className="num">Page {page} of {doc.pages}</span>
              <Button variant="ghost" size="icon" aria-label="Next page" disabled={page >= doc.pages} onClick={() => go(page + 1)}><ChevronRight /></Button>
              <form onSubmit={(e) => {
                e.preventDefault();
                const n = Number(jump);
                if (Number.isFinite(n) && n >= 1) go(n);
                setJump("");
              }}>
                <Input value={jump} onChange={(e) => setJump(e.target.value)} placeholder="Go to" className="h-6 w-16 text-[11.5px]" aria-label="Go to page" />
              </form>
            </span>
          }
          right={<Button variant={image ? "soft" : "ghost"} onClick={() => setImage((x) => !x)} title="Show the page as it looks in the PDF, to check a citation"><ImageIcon />{image ? "Text" : "Page image"}</Button>}
        >
          {image ? (
            <AuthImage path={`/api/documents/${docId}/pages/${page}/image`} alt={`Page ${page} of ${doc.display_title}`} className="mx-auto max-w-full rounded border border-line" />
          ) : q.data?.text ? (
            <div className="max-h-[70vh] overflow-auto whitespace-pre-wrap text-[12.5px] leading-relaxed text-ink">
              <Highlighted text={q.data.text} marks={marks} />
            </div>
          ) : (
            <div className="text-[12.5px] text-muted">This page has no selectable text (it may be a picture or a scan). Use Page image to see it.</div>
          )}
          {openPdf.isError ? <div className="mt-2 text-[12px] text-down">{(openPdf.error as Error).message}</div> : null}
        </Card>
        {summarisable ? <SummaryPanel docId={docId} onPage={go} /> : null}
      </div>
    </div>
  );
}
