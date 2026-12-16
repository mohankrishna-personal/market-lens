import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { Search as SearchIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, qs } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { DocTypeBadge, Highlighted } from "./shared";
import type { DocListing, SearchResult } from "./types";

/** Full-text search across every document in the library. Each hit names its document and page so it can be checked. */
export function Search({ initial, initialCompany }: { initial?: string; initialCompany?: string }) {
  const navigate = useNavigate();
  const [text, setText] = useState(initial ?? "");
  const [query, setQuery] = useState(initial ?? "");
  const [company, setCompany] = useState(initialCompany ?? "");
  const [type, setType] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQuery(text.trim()), 250);
    return () => clearTimeout(t);
  }, [text]);
  useEffect(() => {
    if (query !== (initial ?? "") || company !== (initialCompany ?? "")) {
      navigate({ to: "/documents", search: { tab: "search", q: query || undefined, company: company || undefined }, replace: true });
    }
  }, [query, initial, company, initialCompany, navigate]);
  const listing = useQuery({ queryKey: ["documents", "list", "", ""], queryFn: () => api<DocListing>("/api/documents") });
  const q = useQuery({
    queryKey: ["documents", "search", query, company, type],
    queryFn: () => api<SearchResult>(`/api/documents/search${qs({ q: query, isin: company || undefined, doc_type: type || undefined, limit: 60 })}`),
    enabled: query.length > 1,
    placeholderData: (prev) => prev,
  });
  const empty = (listing.data?.totals.documents ?? 0) === 0;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-[440px] max-w-full">
          <SearchIcon className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input autoFocus value={text} onChange={(e) => setText(e.target.value)} className="h-9 pl-8 text-[13px]"
            placeholder='Search all documents, e.g. capex guidance, "order book", ARPU' aria-label="Search documents" />
        </div>
        <Select value={company} onChange={(e) => setCompany(e.target.value)} className="w-60" aria-label="Limit to a company">
          <option value="">All companies</option>
          {(listing.data?.companies ?? []).map((c) => <option key={c.isin} value={c.isin}>{c.name ?? c.isin}</option>)}
        </Select>
        <Select value={type} onChange={(e) => setType(e.target.value)} className="w-52" aria-label="Limit to a type">
          <option value="">All types</option>
          {(listing.data?.types ?? []).map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </Select>
      </div>
      <div className="text-[11.5px] text-faint">
        Words are matched with their endings (margin, margins); put a phrase in double quotes to match it exactly.
        {q.data ? ` ${q.data.engine.label}.` : ""}
      </div>
      {empty && !listing.isLoading ? (
        <EmptyState title="Nothing to search yet">Add documents in the Library tab first: drop PDFs or fetch a company's filings from the exchange.</EmptyState>
      ) : query.length < 2 ? (
        <EmptyState title="Type at least two letters">Search runs across the text of every annual report, presentation and transcript in your library.</EmptyState>
      ) : q.isLoading ? <SkeletonRows rows={6} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.hits.length ? (
        <EmptyState title="No passage matches">Try fewer or different words, or remove a filter.</EmptyState>
      ) : (
        <Card title={`${fmtNumber(q.data.total, 0)} passage${q.data.total === 1 ? "" : "s"}, best match first`} bodyClassName="divide-y divide-line p-0">
          {q.data.hits.map((h) => (
            <article key={h.chunk_id} className="px-3.5 py-2.5">
              <div className="flex flex-wrap items-center gap-2 text-[12px]">
                <button type="button" className="font-medium text-ink hover:text-accent"
                  onClick={() => navigate({ to: "/documents", search: { doc: h.doc_id, page: h.page, q: query } })}>
                  {h.display_title}
                </button>
                <span className="num text-muted">page {h.page}</span>
                <DocTypeBadge type={h.doc_type} label={h.doc_type_label} />
                {h.speaker ? <span className="text-muted">{h.speaker}{h.role ? ` (${h.role})` : ""}</span> : null}
                {h.isin ? <Link to="/company/$id" params={{ id: h.symbol ?? h.isin }} className="text-[11.5px] text-faint hover:text-accent">{h.symbol}</Link> : null}
              </div>
              <p className="mt-1 text-[12.5px] leading-relaxed text-muted"><Highlighted text={h.snippet} marks={h.highlights} /></p>
            </article>
          ))}
        </Card>
      )}
    </div>
  );
}
