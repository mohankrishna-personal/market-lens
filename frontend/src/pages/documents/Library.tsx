import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { CloudDownload, ExternalLink, FileUp, Loader2, Pencil, Trash2 } from "lucide-react";
import { useRef, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, patch, post, qs, upload } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import { native } from "@/lib/native";
import type { SecurityHit } from "@/lib/types";
import { cn } from "@/lib/utils";
import { CompanyPicker } from "@/pages/valuation/CompanyPicker";
import { DocTypeBadge, fmtBytes } from "./shared";
import type { CompanyDocuments, DocItem, DocListing, ExchangeDoc, FetchResult } from "./types";

type Upload = { name: string; state: "waiting" | "reading" | "done" | "failed"; message?: string; doc?: DocItem };

/** Drag PDFs in (or choose them). Each is stored on this Mac, its text read and indexed; the same file twice changes nothing. */
function DropZone({ onDone }: { onDone: () => void }) {
  const [over, setOver] = useState(false);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const busy = uploads.some((u) => u.state === "waiting" || u.state === "reading");

  const run = async (files: File[]) => {
    const pdfs = files.filter((f) => /\.pdf$/i.test(f.name) || f.type === "application/pdf");
    const refused = files.filter((f) => !pdfs.includes(f)).map((f): Upload => ({ name: f.name, state: "failed", message: "Not a PDF: the library takes PDF files." }));
    const queue: Upload[] = pdfs.map((f) => ({ name: f.name, state: "waiting" }));
    setUploads([...queue, ...refused]);
    for (let i = 0; i < pdfs.length; i++) {
      setUploads((u) => u.map((x, j) => (j === i ? { ...x, state: "reading" } : x)));
      try {
        const doc = await upload<DocItem>("/api/documents/upload", pdfs[i]);
        const message = doc.already ? "Already in the library: nothing changed." : doc.note ?? undefined;
        setUploads((u) => u.map((x, j) => (j === i ? { ...x, state: "done", doc, message } : x)));
      } catch (e) {
        setUploads((u) => u.map((x, j) => (j === i ? { ...x, state: "failed", message: (e as Error).message } : x)));
      }
    }
    onDone();
  };

  return (
    <div className="space-y-2">
      <div
        role="button"
        tabIndex={0}
        aria-label="Add PDF documents"
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!busy) void run(Array.from(e.dataTransfer.files));
        }}
        className={cn(
          "flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed px-4 py-6 text-center transition-colors",
          over ? "border-accent bg-accent-soft" : "border-line-strong bg-surface hover:bg-surface-2",
        )}
      >
        <FileUp className="size-5 text-faint" />
        <div className="text-[13px] font-medium text-ink">Drop annual reports, investor presentations or concall transcripts here</div>
        <div className="text-[12px] text-muted">
          PDF only, up to 120 MB each. The text is read on this Mac and indexed for search; the company, type and period are recognised from the
          file and can be corrected. A scanned PDF without selectable text is kept but cannot be searched.
        </div>
        <input ref={input} type="file" accept="application/pdf,.pdf" multiple className="hidden"
          onChange={(e) => {
            const files = Array.from(e.target.files ?? []);
            e.target.value = "";
            if (files.length) void run(files);
          }} />
      </div>
      {uploads.length ? (
        <ul className="space-y-1 text-[12px]">
          {uploads.map((u, i) => (
            <li key={`${u.name}-${i}`} className="flex flex-wrap items-center gap-2">
              {u.state === "reading" || u.state === "waiting" ? <Loader2 className="size-3.5 animate-spin text-faint" /> : null}
              <span className="font-medium text-ink">{u.name}</span>
              {u.state === "waiting" ? <span className="text-faint">waiting</span> : null}
              {u.state === "reading" ? <span className="text-muted">reading the text…</span> : null}
              {u.state === "done" && u.doc ? (
                <span className="text-muted">
                  → {u.doc.display_title} · {u.doc.pages} pages{u.doc.searchable ? "" : " · not searchable"}
                </span>
              ) : null}
              {u.message ? <span className={u.state === "failed" ? "text-down" : "text-warn"}>{u.message}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** Correct how a document is filed: company, type and period. The library shows what it matched automatically. */
export function EditFiling({ doc, open, onOpenChange }: { doc: DocItem; open: boolean; onOpenChange: (v: boolean) => void }) {
  const qc = useQueryClient();
  const [company, setCompany] = useState<{ isin: string; label: string } | null>(doc.isin ? { isin: doc.isin, label: doc.company ?? doc.isin } : null);
  const [type, setType] = useState(doc.doc_type);
  const [periodEnd, setPeriodEnd] = useState(doc.period_end ?? "");
  const [periodType, setPeriodType] = useState(doc.period_type ?? "Q");
  const [title, setTitle] = useState(doc.title ?? "");
  const save = useMutation({
    mutationFn: () => patch<DocItem>(`/api/documents/${doc.id}`, {
      isin: company?.isin ?? "", doc_type: type, period_end: periodEnd || null, period_type: periodEnd ? periodType : null, title,
    }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["documents"] });
      onOpenChange(false);
    },
  });
  const evidence = Object.entries(doc.filing_evidence ?? {});
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="How this document is filed" description={doc.filename ?? undefined}>
        <div className="space-y-3 text-[12.5px]">
          {evidence.length && doc.filed_by === "auto" ? (
            <div className="rounded-md bg-surface-2 p-2 text-muted">
              Recognised automatically from: {evidence.map(([k, v]) => `${k} ${v}`).join("; ")}.
            </div>
          ) : null}
          <div>
            <div className="mb-1 font-medium text-ink">Company</div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-ink">{company ? company.label : "Not linked to a company"}</span>
              {company ? <Button variant="ghost" onClick={() => setCompany(null)}>Unlink</Button> : null}
            </div>
            <CompanyPicker className="mt-1.5" label="Company to link this document to" placeholder="Search a company to link…"
              onPick={(h: SecurityHit) => setCompany({ isin: h.isin, label: `${h.name} (${h.symbol ?? h.isin})` })} />
          </div>
          <label className="block">
            <div className="mb-1 font-medium text-ink">Type</div>
            <Select value={type} onChange={(e) => setType(e.target.value)} className="w-64">
              <option value="concall_transcript">Concall transcript</option>
              <option value="annual_report">Annual report</option>
              <option value="presentation">Investor presentation</option>
              <option value="results">Results</option>
              <option value="other">Other</option>
            </Select>
          </label>
          <div>
            <div className="mb-1 font-medium text-ink">Period it covers</div>
            <div className="flex flex-wrap items-center gap-2">
              <Input type="date" value={periodEnd} onChange={(e) => setPeriodEnd(e.target.value)} className="w-44" aria-label="Period end date" />
              <Select value={periodType} onChange={(e) => setPeriodType(e.target.value)} className="w-36" aria-label="Quarter or year">
                <option value="Q">Quarter ending</option>
                <option value="A">Year ending</option>
              </Select>
              <span className="text-faint">For example 2026-09-30 for Q2 FY27, 2026-03-31 for FY26.</span>
            </div>
          </div>
          <label className="block">
            <div className="mb-1 font-medium text-ink">Title</div>
            <Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} />
          </label>
          {save.isError ? <div className="text-down">{(save.error as Error).message}</div> : null}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button variant="primary" onClick={() => save.mutate()} disabled={save.isPending}>Save</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function DocRow({ doc }: { doc: DocItem }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const remove = useMutation({
    mutationFn: () => del(`/api/documents/${doc.id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });
  const openPdf = useMutation({ mutationFn: () => post(`/api/documents/${doc.id}/open`) });
  return (
    <tr className="border-b border-line align-top last:border-0 hover:bg-surface-2/60">
      <td className="py-2 pl-3 pr-2">
        <button type="button" className="text-left font-medium text-ink hover:text-accent"
          onClick={() => navigate({ to: "/documents", search: { doc: doc.id } })}>
          {doc.display_title}
        </button>
        <div className="mt-0.5 text-[11.5px] text-faint">{doc.filename}</div>
        {doc.note ? <div className="mt-0.5 text-[11.5px] text-warn">{doc.note}</div> : null}
      </td>
      <td className="px-2 py-2">
        {doc.isin ? <Link to="/company/$id" params={{ id: doc.symbol ?? doc.isin }} className="text-ink hover:text-accent">{doc.symbol ?? doc.isin}</Link>
          : <span className="text-faint" title="Not linked to a company: edit the filing to link it">—</span>}
      </td>
      <td className="px-2 py-2"><DocTypeBadge type={doc.doc_type} label={doc.doc_type_label} /></td>
      <td className="px-2 py-2 text-ink">{doc.period_label ?? <span className="text-faint" title="Period not recognised: edit the filing to set it">—</span>}</td>
      <td className="num px-2 py-2 text-right">{fmtNumber(doc.pages, 0)}</td>
      <td className="px-2 py-2">
        {doc.searchable ? <Badge tone="up">Searchable</Badge> : <Badge tone="warn" title={doc.note ?? undefined}>No text</Badge>}
        {doc.summaries ? <Badge tone="accent" className="ml-1">Summary</Badge> : null}
      </td>
      <td className="px-2 py-2 text-[11.5px] text-muted">
        {doc.published_at ? <div title="When the exchange published it">{fmtDate(doc.published_at.slice(0, 10))}</div> : null}
        <div className="text-faint" title="When it was added to the library">added {fmtDate(doc.added_at.slice(0, 10))}</div>
      </td>
      <td className="whitespace-nowrap py-2 pl-2 pr-3 text-right">
        <Button variant="ghost" size="icon" title="Open in Preview" onClick={() => openPdf.mutate()}><ExternalLink /></Button>
        <Button variant="ghost" size="icon" title="Correct the company, type or period" onClick={() => setEditing(true)}><Pencil /></Button>
        {confirm ? (
          <span className="ml-1 inline-flex items-center gap-1 text-[11.5px]">
            Delete?
            <Button variant="danger" onClick={() => remove.mutate()} disabled={remove.isPending}>Delete</Button>
            <Button variant="ghost" onClick={() => setConfirm(false)}>Keep</Button>
          </span>
        ) : (
          <Button variant="ghost" size="icon" title="Remove from the library (the PDF and its search index)" onClick={() => setConfirm(true)}><Trash2 /></Button>
        )}
        {openPdf.isError ? <div className="text-[11px] text-down">{(openPdf.error as Error).message}</div> : null}
        {editing ? <EditFiling doc={doc} open={editing} onOpenChange={setEditing} /> : null}
      </td>
    </tr>
  );
}

/** Concall transcripts, presentations and annual reports the exchange has for one company: pick and fetch them. */
export function ExchangeFilings({ ident, compact = false }: { ident: string; compact?: boolean }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [showAll, setShowAll] = useState(false);
  const q = useQuery({
    queryKey: ["documents", "company", ident],
    queryFn: () => api<CompanyDocuments>(`/api/company/${encodeURIComponent(ident)}/documents`),
    staleTime: 60_000,
  });
  const fetchDocs = useMutation({
    mutationFn: (keys: string[]) => post<FetchResult>(`/api/company/${encodeURIComponent(ident)}/documents/fetch`, { keys }),
    onSuccess: () => {
      setChosen(new Set());
      void qc.invalidateQueries({ queryKey: ["documents"] });
    },
  });
  if (q.isLoading) return <SkeletonRows rows={4} />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} className="py-6" />;
  const ex = q.data!.exchange;
  const all: ExchangeDoc[] = [...ex.items, ...ex.annual_reports];
  const items = showAll || compact === false ? all : all.slice(0, 8);
  const toggle = (key: string) => setChosen((s) => {
    const n = new Set(s);
    if (n.has(key)) n.delete(key);
    else n.add(key);
    return n;
  });
  const res = fetchDocs.data;
  return (
    <div className="space-y-2 text-[12.5px]">
      {ex.note ? <div className="text-muted">{ex.note}</div> : null}
      {all.length ? (
        <table className="w-full text-[12px]">
          <thead className="text-left text-[11px] uppercase tracking-wide text-faint">
            <tr><th className="w-6 py-1" /><th className="py-1">Filing</th><th className="py-1">Published</th><th className="py-1">Source</th></tr>
          </thead>
          <tbody>
            {items.map((it) => (
              <tr key={it.key} className="border-t border-line align-top">
                <td className="py-1.5">
                  {it.doc_id ? null : (
                    <input type="checkbox" aria-label={`Fetch ${it.label} published ${it.published_at ?? ""}`} checked={chosen.has(it.key)}
                      onChange={() => toggle(it.key)} />
                  )}
                </td>
                <td className="py-1.5 pr-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <DocTypeBadge type={it.kind} label={it.label} />
                    {it.doc_id ? (
                      <button type="button" className="text-accent hover:underline" onClick={() => navigate({ to: "/documents", search: { doc: it.doc_id ?? undefined } })}>
                        In the library: open
                      </button>
                    ) : null}
                  </div>
                  {it.detail ? <div className="mt-0.5 line-clamp-2 text-[11.5px] text-muted">{it.detail}</div> : null}
                </td>
                <td className="whitespace-nowrap py-1.5 pr-2 text-muted">{it.published_at ? fmtDate(it.published_at.slice(0, 10)) : "—"}</td>
                <td className="py-1.5">
                  <button type="button" className="text-[11.5px] text-muted hover:text-accent" onClick={() => void native.openExternal(it.url)}>{it.source}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="text-muted">No transcripts, presentations or annual reports are listed for this company.</div>
      )}
      {compact && all.length > 8 ? (
        <Button variant="ghost" onClick={() => setShowAll((v) => !v)}>{showAll ? "Show fewer" : `Show all ${all.length}`}</Button>
      ) : null}
      {ex.annual_note ? <div className="text-[11.5px] text-warn">{ex.annual_note}</div> : null}
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={!chosen.size || fetchDocs.isPending} onClick={() => fetchDocs.mutate([...chosen])}>
          {fetchDocs.isPending ? <Loader2 className="animate-spin" /> : <CloudDownload />}
          {fetchDocs.isPending ? "Fetching from NSE…" : `Fetch ${chosen.size || ""} into the library`}
        </Button>
        <span className="text-[11.5px] text-faint">Downloaded politely from the exchange (one request a second, up to 6 at a time) and read on this Mac.</span>
      </div>
      {fetchDocs.isError ? <div className="text-down">{(fetchDocs.error as Error).message}</div> : null}
      {res ? (
        <div className="space-y-0.5 text-[12px]">
          {res.added.map((a) => <div key={a.key} className="text-up">Added: {a.title} ({a.pages} pages){a.note ? <span className="text-warn"> · {a.note}</span> : null}</div>)}
          {res.skipped.map((a) => <div key={a.key} className="text-muted">Skipped: {a.reason}</div>)}
          {res.errors.map((a) => <div key={a.key} className="text-down">Not fetched: {a.reason}</div>)}
          {res.note ? <div className="text-muted">{res.note}</div> : null}
        </div>
      ) : null}
    </div>
  );
}

export function Library() {
  const qc = useQueryClient();
  const [company, setCompany] = useState("");
  const [type, setType] = useState("");
  const [fetchFor, setFetchFor] = useState<SecurityHit | null>(null);
  const q = useQuery({
    queryKey: ["documents", "list", company, type],
    queryFn: () => api<DocListing>(`/api/documents${qs({ isin: company || undefined, doc_type: type || undefined })}`),
  });
  const data = q.data;
  return (
    <div className="space-y-3">
      <DropZone onDone={() => void qc.invalidateQueries({ queryKey: ["documents"] })} />

      <Card title="Get filings from the exchange" right={<span>Concall transcripts and presentations a company filed with NSE, and its annual reports</span>}>
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <CompanyPicker label="Choose a company to fetch filings for" placeholder="Choose a company…" onPick={(h) => setFetchFor(h)} />
            {fetchFor ? <span className="text-[12.5px] text-ink">{fetchFor.name} <span className="text-faint">{fetchFor.symbol}</span></span> : null}
          </div>
          {fetchFor ? <ExchangeFilings ident={fetchFor.isin} /> : null}
        </div>
      </Card>

      <Card
        title="Library"
        right={data ? (
          <span>
            {fmtNumber(data.totals.documents, 0)} documents · {fmtNumber(data.totals.pages, 0)} pages · {fmtBytes(data.totals.bytes)}
            {data.totals.not_searchable ? ` · ${data.totals.not_searchable} without text` : ""} · {data.search_engine.label}
          </span>
        ) : null}
        bodyClassName="p-0"
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-3.5 py-2">
          <Select value={company} onChange={(e) => setCompany(e.target.value)} className="w-64" aria-label="Filter by company">
            <option value="">All companies</option>
            {(data?.companies ?? []).map((c) => <option key={c.isin} value={c.isin}>{c.name ?? c.isin} ({c.documents})</option>)}
          </Select>
          <Select value={type} onChange={(e) => setType(e.target.value)} className="w-56" aria-label="Filter by type">
            <option value="">All types</option>
            {(data?.types ?? []).map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
          </Select>
        </div>
        {q.isLoading ? <SkeletonRows rows={5} className="p-3" /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !data?.documents.length ? (
          <EmptyState title={company || type ? "No document matches these filters" : "The library is empty"}>
            Drop PDFs above, or fetch a company's concall transcripts, presentations and annual reports from the exchange. Everything stays on this Mac.
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-[12.5px]">
              <thead className="border-b border-line text-left text-[11px] uppercase tracking-wide text-faint">
                <tr>
                  <th className="py-1.5 pl-3 pr-2 font-medium">Document</th>
                  <th className="px-2 py-1.5 font-medium">Company</th>
                  <th className="px-2 py-1.5 font-medium">Type</th>
                  <th className="px-2 py-1.5 font-medium">Period</th>
                  <th className="px-2 py-1.5 text-right font-medium">Pages</th>
                  <th className="px-2 py-1.5 font-medium">Status</th>
                  <th className="px-2 py-1.5 font-medium">Dates</th>
                  <th className="py-1.5 pl-2 pr-3" />
                </tr>
              </thead>
              <tbody>{data.documents.map((d) => <DocRow key={d.id} doc={d} />)}</tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
