import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { AlertTriangle, FileText, History, Loader2, Send, ShieldCheck, SlidersHorizontal, Table2, Trash2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Card, EmptyState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { api, del, post } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";
import type { SecurityHit } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CompanyPicker } from "@/pages/valuation/CompanyPicker";
import { AiStatusCard, DISCLAIMER, Highlighted, SourceChip, useAiStatus, useJob } from "./shared";
import type { AiJob, AnswerResult, DocItem, HistoryRow, ScreenTranslation, Source, Statement } from "./types";

type Mode = "auto" | "company" | "documents" | "screen";

const EXAMPLES: { text: string; needs?: "company" }[] = [
  { text: "What did management say about margins and capex?", needs: "company" },
  { text: "Compare sales, operating margin and ROCE over the last five years.", needs: "company" },
  { text: "What risks did the company mention?", needs: "company" },
  { text: "Companies with improving ROCE and positive free cash flow" },
  { text: "Profitable small caps with low debt and rising sales" },
];

const SECTIONS: { key: NonNullable<Statement["section"]>; label: string; tone: string }[] = [
  { key: "strength", label: "Strengths", tone: "text-up" },
  { key: "weakness", label: "Weaknesses", tone: "text-down" },
  { key: "opportunity", label: "Opportunities", tone: "text-accent" },
  { key: "threat", label: "Threats", tone: "text-warn" },
];

/** A plain-English request turned into a screener query. Shown, never run here. */
export function ScreenProposal({ tr, onUse }: { tr: ScreenTranslation; onUse?: (q: string) => void }) {
  const navigate = useNavigate();
  if (!tr.ok) {
    return (
      <div className="space-y-1 text-[12.5px]">
        <div className="text-down">{tr.error}</div>
        {tr.last_error?.message ? <div className="text-muted">The screener said: {tr.last_error.message}</div> : null}
      </div>
    );
  }
  return (
    <div className="space-y-2 text-[12.5px]">
      <pre className="whitespace-pre-wrap rounded-md border border-line bg-surface-2 px-3 py-2 font-mono text-[12.5px] text-ink">{tr.query}</pre>
      {tr.explanation ? <div className="text-ink">{tr.explanation}</div> : null}
      {tr.assumptions?.length ? (
        <div className="text-warn">
          Thresholds the AI chose because you did not give a number: {tr.assumptions.map((a) => <code key={a} className="mx-0.5 rounded bg-warn-soft px-1">{a}</code>)}. Change them if they are not what you meant.
        </div>
      ) : null}
      {tr.not_possible?.length ? <div className="text-muted">Left out (no field for it): {tr.not_possible.join("; ")}.</div> : null}
      <div className="flex flex-wrap items-center gap-2">
        {onUse ? (
          <Button variant="primary" onClick={() => onUse(tr.query ?? "")}><SlidersHorizontal />Put it in the query box</Button>
        ) : (
          <Button variant="primary" onClick={() => navigate({ to: "/screener", search: { draft: tr.query } })}><SlidersHorizontal />Open in the Screener</Button>
        )}
        <span className="text-[11.5px] text-faint">{tr.note ?? "The AI only wrote the query; you check it and press Run."}{tr.engine ? ` ${tr.engine.model}${tr.engine.seconds ? `, ${fmtNumber(tr.engine.seconds, 0)} s` : ""}.` : ""}</span>
      </div>
    </div>
  );
}

function SourceList({ sources, active, onPick }: { sources: Source[]; active: string | null; onPick: (id: string | null) => void }) {
  const navigate = useNavigate();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = active ? ref.current?.querySelector(`[data-source="${active}"]`) : null;
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active]);
  return (
    <div ref={ref} className="space-y-1.5">
      {sources.map((s) => (
        <div key={s.id} data-source={s.id} className={cn("rounded-lg border px-2.5 py-2 text-[12px]", active === s.id ? "border-accent bg-accent-soft/40" : "border-line")}>
          <button type="button" className="flex w-full items-start gap-1.5 text-left" onClick={() => onPick(active === s.id ? null : s.id)}>
            <span className="num rounded bg-surface-3 px-1 text-[10.5px] font-semibold text-ink">{s.id}</span>
            {s.kind === "document" ? <FileText className="mt-0.5 size-3.5 shrink-0 text-faint" /> : <Table2 className="mt-0.5 size-3.5 shrink-0 text-faint" />}
            <span className="font-medium text-ink">{s.label}</span>
          </button>
          {active === s.id ? (
            <div className="mt-1.5 space-y-1.5">
              <div className="max-h-64 overflow-auto whitespace-pre-wrap rounded bg-surface-2 p-2 text-[11.5px] leading-relaxed text-muted">
                {s.kind === "document" && s.snippet ? <Highlighted text={s.text} /> : s.text}
              </div>
              {s.kind === "document" && s.doc_id ? (
                <button type="button" className="text-[11.5px] text-accent hover:underline" onClick={() => navigate({ to: "/documents", search: { doc: s.doc_id ?? undefined, page: s.page ?? undefined } })}>
                  Open page {s.page} to check it
                </button>
              ) : s.link ? (
                <Link to="/company/$id" params={{ id: s.link.path.split("/").pop() ?? "" }} search={{ tab: s.link.tab }} className="text-[11.5px] text-accent hover:underline">
                  Open these figures in the app
                </Link>
              ) : null}
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

function StatementLine({ st, active, onSource }: { st: Statement; active: string | null; onSource: (id: string) => void }) {
  return (
    <li className="text-[13px] leading-relaxed">
      {st.kind === "interpretation" ? <Badge tone="outline" className="mr-1.5 align-[1px]" title="The model's reading of the facts it cites: not a fact from a source">reading</Badge> : null}
      <span className={cn("text-ink", st.kind === "interpretation" && "italic text-muted")}>{st.text}</span>
      {st.sources.map((id) => <SourceChip key={id} id={id} active={active === id} added={st.added_sources.includes(id)} onClick={() => onSource(id)} />)}
      {st.status === "weak" ? (
        <span className="ml-1.5 inline-flex items-center gap-1 text-[11px] text-warn" title={st.reason ?? undefined}><AlertTriangle className="size-3" />check the source</span>
      ) : null}
    </li>
  );
}

/** One answer: statements tied to numbered sources, what was withheld and why, and what the sources do not contain. */
export function AnswerView({ result, onScreen }: { result: AnswerResult; onScreen?: (q: string) => void }) {
  const [active, setActive] = useState<string | null>(null);
  const [showUnsourced, setShowUnsourced] = useState(false);
  const [showWithheld, setShowWithheld] = useState(false);
  if (result.kind === "error") return <div className="text-[12.5px] text-down">{result.error}</div>;
  if (result.kind === "screen" && result.screen) {
    return (
      <Card title="As a screener query">
        <ScreenProposal tr={result.screen} onUse={onScreen} />
      </Card>
    );
  }
  const statements = result.statements ?? [];
  const sources = result.sources ?? [];
  const withheld = result.withheld ?? [];
  const unsourced = result.unsourced ?? [];
  const pick = (id: string) => setActive((a) => (a === id ? null : id));
  return (
    <div className="grid gap-3 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
      <div className="space-y-3">
        <Card
          title={result.kind === "swot" ? result.question : "Answer"}
          right={result.engine ? <span>{result.engine.model}{result.engine.seconds ? ` · ${fmtNumber(result.engine.seconds, 0)} s` : ""} · {result.engine.location || "on this Mac"}</span> : null}
        >
          {result.draft_note ? <div className="mb-2 text-[12px] text-muted">{result.draft_note}</div> : null}
          {result.companies?.length ? (
            <div className="mb-2 text-[12px] text-muted">Companies recognised in the question: {result.companies.map((c) => `${c.name} (${c.symbol})`).join(", ")}.</div>
          ) : null}
          {statements.length ? (
            result.kind === "swot" ? (
              <div className="grid gap-3 md:grid-cols-2">
                {SECTIONS.map((sec) => {
                  const rows = statements.filter((s) => s.section === sec.key);
                  return (
                    <div key={sec.key} className="rounded-lg border border-line p-2.5">
                      <div className={cn("mb-1.5 text-[12px] font-semibold uppercase tracking-wide", sec.tone)}>{sec.label}</div>
                      {rows.length ? <ul className="space-y-1.5">{rows.map((st, i) => <StatementLine key={i} st={st} active={active} onSource={pick} />)}</ul>
                        : <div className="text-[12px] text-faint">Nothing the sources support.</div>}
                    </div>
                  );
                })}
              </div>
            ) : (
              <ul className="space-y-2">{statements.map((st, i) => <StatementLine key={i} st={st} active={active} onSource={pick} />)}</ul>
            )
          ) : (
            <div className="text-[12.5px] text-muted">No statement could be tied to the sources.</div>
          )}
          {result.not_found?.length ? (
            <div className="mt-3 rounded-md bg-surface-2 px-2.5 py-2 text-[12.5px]">
              <div className="mb-0.5 font-medium text-ink">Not in your sources</div>
              <ul className="list-disc space-y-0.5 pl-4 text-muted">{result.not_found.map((n, i) => <li key={i}>{n}</li>)}</ul>
            </div>
          ) : null}
          {withheld.length ? (
            <div className="mt-2 text-[12px] text-muted">
              <ShieldCheck className="mr-1 inline size-3.5 text-up" />
              {withheld.length} statement{withheld.length === 1 ? " was" : "s were"} withheld: {withheld.length === 1 ? "it" : "they"} contained a figure that is in none of the sources.{" "}
              <button type="button" className="text-accent hover:underline" onClick={() => setShowWithheld((x) => !x)}>{showWithheld ? "Hide" : "Which figures"}</button>
              {showWithheld ? <ul className="mt-1 list-disc pl-5">{withheld.map((w, i) => <li key={i}>{w.reason}</li>)}</ul> : null}
            </div>
          ) : null}
          {unsourced.length ? (
            <div className="mt-2 text-[12px] text-muted">
              {unsourced.length} statement{unsourced.length === 1 ? "" : "s"} named no source and {unsourced.length === 1 ? "is" : "are"} not shown as part of the answer.{" "}
              <button type="button" className="text-accent hover:underline" onClick={() => setShowUnsourced((x) => !x)}>{showUnsourced ? "Hide" : "Show, marked as unsourced"}</button>
              {showUnsourced ? (
                <ul className="mt-1 space-y-1 border-l-2 border-warn pl-2.5">
                  {unsourced.map((u, i) => <li key={i} className="italic"><Badge tone="warn" className="mr-1 not-italic">no source</Badge>{u.text}</li>)}
                </ul>
              ) : null}
            </div>
          ) : null}
          {result.notes?.length ? <ul className="mt-2 list-disc pl-4 text-[12px] text-warn">{result.notes.map((n, i) => <li key={i}>{n}</li>)}</ul> : null}
          <div className="mt-3 border-t border-line pt-2 text-[11.5px] text-faint">
            Every figure shown was found in the cited source by a check in code, not by the model. Facts and the model's readings are marked apart. {result.disclaimer || DISCLAIMER}
          </div>
        </Card>
      </div>
      <Card title={`Sources (${sources.length})`} right={<span>Click a chip or a source to read it</span>}>
        {sources.length ? <SourceList sources={sources} active={active} onPick={setActive} /> : <div className="text-[12.5px] text-muted">No source was found for this question.</div>}
      </Card>
    </div>
  );
}

export function Assistant({ company: initialCompany, doc: docId, ask }: { company?: string; doc?: string; ask?: string }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const status = useAiStatus();
  const [question, setQuestion] = useState(ask ?? "");
  const [company, setCompany] = useState<{ ident: string; label: string } | null>(initialCompany ? { ident: initialCompany, label: initialCompany } : null);
  const [mode, setMode] = useState<Mode>("auto");
  const [jobId, setJobId] = useState<string | null>(null);
  const [shown, setShown] = useState<AnswerResult | null>(null);
  const [showHistory, setShowHistory] = useState(false);
  const doc = useQuery({ queryKey: ["documents", "one", docId], queryFn: () => api<DocItem>(`/api/documents/${docId}`), enabled: Boolean(docId) });
  useEffect(() => {
    if (initialCompany) setCompany({ ident: initialCompany, label: initialCompany });
  }, [initialCompany]);
  const job = useJob<AnswerResult>(jobId);
  const j = job.data;
  useEffect(() => {
    if (j?.status === "done" && j.result) {
      setShown(j.result);
      setJobId(null);
      void qc.invalidateQueries({ queryKey: ["ai", "history"] });
    }
  }, [j, qc]);
  const askMut = useMutation({
    mutationFn: (text: string) => post<AiJob>("/api/ai/ask", { question: text, isin: company?.ident ?? null, doc_id: docId ?? null, mode }),
    onSuccess: (jj) => {
      setShown(null);
      setJobId(jj.id);
    },
  });
  const swotMut = useMutation({
    mutationFn: () => post<AiJob>("/api/ai/swot", { isin: company?.ident }),
    onSuccess: (jj) => {
      setShown(null);
      setJobId(jj.id);
    },
  });
  const history = useQuery({ queryKey: ["ai", "history"], queryFn: () => api<{ items: HistoryRow[] }>("/api/ai/history"), enabled: showHistory });
  const openHistory = useMutation({ mutationFn: (id: number) => api<AnswerResult>(`/api/ai/history/${id}`), onSuccess: (r) => {
    setJobId(null);
    setShown(r);
  } });
  const clear = useMutation({ mutationFn: () => del("/api/ai/history"), onSuccess: () => qc.invalidateQueries({ queryKey: ["ai", "history"] }) });
  const [confirmClear, setConfirmClear] = useState(false);

  const running = Boolean(jobId) && (!j || j.status === "running");
  const submit = () => {
    const text = question.trim();
    if (text && !running) askMut.mutate(text);
  };
  const ready = status.data?.ready;
  const failed = j && (j.status === "error" || j.status === "unavailable") ? j.error : null;
  const partialSources = running ? j?.partial?.sources : undefined;

  return (
    <div className="space-y-3">
      {!ready ? (
        <Card title="Local AI engine"><AiStatusCard /></Card>
      ) : null}
      <Card
        title="Ask about your companies and documents"
        right={<Button variant="ghost" onClick={() => setShowHistory((x) => !x)}><History />Earlier answers</Button>}
      >
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
            <span className="text-muted">About</span>
            {company ? (
              <span className="inline-flex items-center gap-1 rounded-md bg-accent-soft px-2 py-1 text-accent">
                {company.label}
                <button type="button" aria-label="Remove the company" onClick={() => setCompany(null)}><X className="size-3.5" /></button>
              </span>
            ) : (
              <CompanyPicker className="w-[260px]" label="Company the question is about" placeholder="a company (optional)…" onPick={(h: SecurityHit) => setCompany({ ident: h.isin, label: `${h.name} (${h.symbol ?? h.isin})` })} />
            )}
            {docId ? (
              <span className="inline-flex items-center gap-1 rounded-md bg-surface-3 px-2 py-1 text-ink">
                <FileText className="size-3.5" />{doc.data?.display_title ?? "this document"}
                <button type="button" aria-label="Ask about all documents instead" onClick={() => navigate({ to: "/documents", search: { tab: "assistant", company: initialCompany } })}><X className="size-3.5" /></button>
              </span>
            ) : null}
            <Segmented<Mode> label="What to use" value={mode} onChange={setMode} options={[
              { value: "auto", label: "Decide for me" },
              { value: "company", label: "Company figures", title: "Answer from the reported figures, scores and flags in the app" },
              { value: "documents", label: "Documents", title: "Answer from passages of your documents" },
              { value: "screen", label: "Write a screen", title: "Turn the request into a screener query (shown, never run)" },
            ]} />
          </div>
          <Textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                submit();
              }
            }}
            rows={3}
            maxLength={800}
            placeholder="For example: What did management say about capex this year? Or: companies with improving ROCE and positive free cash flow"
            aria-label="Your question"
            className="text-[13px]"
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" size="md" onClick={submit} disabled={!question.trim() || running || askMut.isPending || status.data?.state === "not_installed"}>
              {running ? <Loader2 className="animate-spin" /> : <Send />}Ask <kbd className="num rounded bg-white/20 px-1 text-[10.5px]">⌘↵</kbd>
            </Button>
            <Button size="md" onClick={() => swotMut.mutate()} disabled={!company || running || swotMut.isPending || status.data?.state === "not_installed"}
              title={company ? "Draft strengths, weaknesses, opportunities and threats, each tied to a source" : "Choose a company first"}>
              Draft a SWOT
            </Button>
            <div className="flex flex-wrap gap-1">
              {EXAMPLES.filter((e) => !e.needs || company).slice(0, 4).map((e) => (
                <button key={e.text} type="button" onClick={() => setQuestion(e.text)} className="rounded-full border border-line px-2 py-0.5 text-[11.5px] text-muted hover:border-accent hover:text-accent">
                  {e.text}
                </button>
              ))}
            </div>
          </div>
          <p className="text-[11.5px] text-faint">
            The model reads only the sources the app finds (your documents and the company's reported figures), must cite one for every statement, and a check in
            code withholds any statement with a figure that is not in its source. It runs on this Mac; nothing is sent anywhere. {DISCLAIMER}
          </p>
          {askMut.isError || swotMut.isError ? <div className="text-[12.5px] text-down">{((askMut.error ?? swotMut.error) as Error).message}</div> : null}
        </div>
      </Card>

      {showHistory ? (
        <Card title="Earlier answers (kept on this Mac, the last 200)" right={
          confirmClear ? (
            <span className="flex items-center gap-1">Delete all?<Button variant="danger" onClick={() => {
              clear.mutate();
              setConfirmClear(false);
            }}>Delete</Button><Button variant="ghost" onClick={() => setConfirmClear(false)}>Keep</Button></span>
          ) : <Button variant="ghost" onClick={() => setConfirmClear(true)} disabled={!history.data?.items.length}><Trash2 />Clear</Button>
        }>
          {history.data?.items.length ? (
            <ul className="divide-y divide-line text-[12.5px]">
              {history.data.items.map((h) => (
                <li key={h.id}>
                  <button type="button" className="flex w-full items-baseline gap-2 py-1.5 text-left hover:text-accent" onClick={() => openHistory.mutate(h.id)}>
                    <Badge tone={h.kind === "swot" ? "accent" : "neutral"}>{h.kind === "swot" ? "SWOT" : "Answer"}</Badge>
                    <span className="min-w-0 flex-1 truncate text-ink">{h.question}</span>
                    <span className="shrink-0 text-[11.5px] text-faint">{fmtDateTime(h.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : <div className="text-[12.5px] text-muted">{history.isLoading ? "Loading…" : "No earlier answers."}</div>}
        </Card>
      ) : null}

      {running ? (
        <Card>
          <div className="flex items-start gap-2 text-[12.5px]">
            <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-accent" />
            <div>
              <div className="text-ink">{j?.progress ?? "Starting…"}</div>
              <div className="num text-[11.5px] text-muted">{j ? `${fmtNumber(j.elapsed, 0)} s` : ""} · The first answer after a pause takes longer while the model loads.</div>
              {partialSources?.length ? <div className="mt-1 text-[11.5px] text-muted">Reading {partialSources.length} sources: {partialSources.slice(0, 4).map((s) => s.label).join("; ")}{partialSources.length > 4 ? "…" : ""}</div> : null}
            </div>
          </div>
        </Card>
      ) : null}
      {failed ? <Card><div className="text-[12.5px] text-down">{failed}</div></Card> : null}
      {shown ? <AnswerView result={shown} /> : !running && !failed ? (
        <EmptyState title="Ask a question, draft a SWOT, or describe a screen">
          Questions about a company use its reported figures, scores and red flags plus your documents about it. Questions about management's words need
          the transcripts or reports in your Library. A request for companies is turned into a screener query for you to check and run.
        </EmptyState>
      ) : null}
    </div>
  );
}
