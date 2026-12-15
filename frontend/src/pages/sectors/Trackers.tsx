import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { FileUp, Link2, Trash2 } from "lucide-react";
import { useState } from "react";
import { Change } from "@/components/Num";
import { Sparkline } from "@/components/Sparkline";
import { Card, EmptyState, ErrorState, PageHeader } from "@/components/States";
import { TimeChart } from "@/components/TimeChart";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Tip } from "@/components/ui/tooltip";
import { api, del, put, upload } from "@/lib/api";
import { getToken } from "@/lib/api";
import { DASH, fmtCrore, fmtDate, fmtNumber, isNum } from "@/lib/format";
import type { TrackerDetail, TrackerList, TrackerSeries } from "@/lib/types";
import { cn } from "@/lib/utils";

const CAT_LABEL: Record<string, string> = { macro: "Macro", commodity: "Commodities", production: "Production and demand" };

function valueText(s: { unit: string | null }, v: number | null | undefined): string {
  if (!isNum(v)) return DASH;
  return s.unit === "%" ? `${fmtNumber(v, 2)}%` : fmtNumber(v, Math.abs(v) >= 1000 ? 0 : 2);
}

interface Preview { columns: string[]; rows: number; date_column: string | null; value_columns: string[]; sample: Record<string, string>[]; note: string | null }

function ImportDialog({ open, onOpenChange, industries, onDone }: { open: boolean; onOpenChange: (v: boolean) => void; industries: string[]; onDone: (id: string) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [pre, setPre] = useState<Preview | null>(null);
  const [meta, setMeta] = useState({ name: "", category: "macro", unit: "", frequency: "monthly", date_column: "", value_column: "", description: "", symbols: "", industry: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const reset = () => { setFile(null); setPre(null); setError(null); };
  const choose = async (f: File | undefined) => {
    if (!f) return;
    setFile(f);
    setError(null);
    try {
      const p = await upload<Preview>("/api/trackers/import/preview", f);
      setPre(p);
      setMeta((m) => ({ ...m, name: m.name || f.name.replace(/\.[^.]+$/, ""), date_column: p.date_column ?? "", value_column: p.value_columns[0] ?? "" }));
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const commit = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append("file", file);
    form.append("meta", JSON.stringify({ ...meta, symbols: meta.symbols.split(/[,\s]+/).filter(Boolean), industries: meta.industry ? [meta.industry] : [] }));
    try {
      const res = await fetch("/api/trackers/import/commit", { method: "POST", body: form, headers: { "X-ML-Token": getToken() ?? "" } });
      const body = await res.json();
      if (!res.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Import failed.");
      onDone(body.series_id);
      reset();
      onOpenChange(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const field = "block space-y-1";
  return (
    <Dialog open={open} onOpenChange={(v) => { if (!v) reset(); onOpenChange(v); }}>
      <DialogContent wide title="Import a tracker series" description="A CSV or Excel file with a date column and a value column, for example CPI inflation, the repo rate, vehicle registrations or cement production. It stays on this Mac and is labelled as imported.">
        <div className="space-y-3 text-[12.5px]">
          <input type="file" accept=".csv,.xlsx,.xls,.txt" onChange={(e) => choose(e.target.files?.[0])} aria-label="File to import" />
          {pre ? (
            <>
              <div className="overflow-x-auto rounded-md border border-line">
                <table className="w-full text-[11.5px]">
                  <thead><tr>{pre.columns.map((c) => <th key={c} className="px-2 py-1 text-left font-semibold text-muted">{c}</th>)}</tr></thead>
                  <tbody>{pre.sample.map((r, i) => <tr key={i} className="border-t border-line/70">{pre.columns.map((c) => <td key={c} className="px-2 py-1">{r[c]}</td>)}</tr>)}</tbody>
                </table>
              </div>
              {pre.note ? <div className="text-warn">{pre.note}</div> : null}
              <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
                <label className={field}><span className="text-muted">Name</span><Input value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></label>
                <label className={field}><span className="text-muted">Kind</span>
                  <Select value={meta.category} onChange={(e) => setMeta({ ...meta, category: e.target.value })} className="w-full">
                    <option value="macro">Macro</option><option value="commodity">Commodity</option><option value="production">Production and demand</option>
                  </Select></label>
                <label className={field}><span className="text-muted">Unit</span><Input value={meta.unit} onChange={(e) => setMeta({ ...meta, unit: e.target.value })} placeholder="%, Rs crore, units…" /></label>
                <label className={field}><span className="text-muted">Date column</span>
                  <Select value={meta.date_column} onChange={(e) => setMeta({ ...meta, date_column: e.target.value })} className="w-full">
                    <option value="">Choose…</option>{pre.columns.map((c) => <option key={c}>{c}</option>)}
                  </Select></label>
                <label className={field}><span className="text-muted">Value column</span>
                  <Select value={meta.value_column} onChange={(e) => setMeta({ ...meta, value_column: e.target.value })} className="w-full">
                    <option value="">Choose…</option>{pre.columns.filter((c) => c !== meta.date_column).map((c) => <option key={c}>{c}</option>)}
                  </Select></label>
                <label className={field}><span className="text-muted">Frequency</span>
                  <Select value={meta.frequency} onChange={(e) => setMeta({ ...meta, frequency: e.target.value })} className="w-full">
                    <option value="monthly">Monthly (dated at month end)</option><option value="daily">Daily</option><option value="quarterly">Quarterly</option><option value="irregular">Irregular</option>
                  </Select></label>
                <label className={field}><span className="text-muted">Linked industry</span>
                  <Select value={meta.industry} onChange={(e) => setMeta({ ...meta, industry: e.target.value })} className="w-full">
                    <option value="">None</option>{industries.map((i) => <option key={i}>{i}</option>)}
                  </Select></label>
                <label className={cn(field, "col-span-2")}><span className="text-muted">Linked stocks (NSE symbols)</span>
                  <Input value={meta.symbols} onChange={(e) => setMeta({ ...meta, symbols: e.target.value })} placeholder="e.g. ULTRACEMCO, SHREECEM" /></label>
              </div>
              <div className="text-[11.5px] text-faint">{pre.rows} rows. Rows without a date or a number are skipped (never stored as zero). Importing the same series again logs every changed value.</div>
            </>
          ) : null}
          {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-down">{error}</div> : null}
          <div className="flex justify-end gap-2">
            <Button onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button variant="primary" disabled={!pre || !meta.name.trim() || !meta.date_column || !meta.value_column || busy} onClick={commit}>Import series</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function LinksEditor({ s, industries }: { s: TrackerDetail; industries: string[] }) {
  const qc = useQueryClient();
  const [symbols, setSymbols] = useState(s.links.symbols.join(", "));
  const [inds, setInds] = useState<string[]>(s.links.industries);
  const save = useMutation({
    mutationFn: () => put(`/api/trackers/${s.id}`, { symbols: symbols.split(/[,\s]+/).filter(Boolean), industries: inds }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tracker", s.id] }),
  });
  return (
    <div className="space-y-2 text-[12px]">
      <label className="block space-y-1"><span className="text-muted">Linked stocks (NSE symbols)</span><Input value={symbols} onChange={(e) => setSymbols(e.target.value)} /></label>
      <div className="flex flex-wrap gap-1">
        {industries.map((i) => (
          <button key={i} type="button" onClick={() => setInds(inds.includes(i) ? inds.filter((x) => x !== i) : [...inds, i])}
            className={cn("rounded border px-1.5 py-0.5 text-[11px]", inds.includes(i) ? "border-accent bg-accent-soft text-accent" : "border-line text-muted")}>{i}</button>
        ))}
      </div>
      <Button onClick={() => save.mutate()} disabled={save.isPending}><Link2 /> Save links</Button>
    </div>
  );
}

function SeriesDetail({ id, industries }: { id: string; industries: string[] }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editLinks, setEditLinks] = useState(false);
  const q = useQuery({ queryKey: ["tracker", id], queryFn: () => api<TrackerDetail>(`/api/trackers/${id}`) });
  const remove = useMutation({
    mutationFn: () => del(`/api/trackers/${id}`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["trackers"] }); navigate({ to: "/sectors", search: { view: "trackers" } }); },
  });
  if (q.isLoading) return <Card><SkeletonRows rows={10} className="p-0" /></Card>;
  if (q.isError) return <Card><ErrorState error={q.error} retry={() => q.refetch()} /></Card>;
  const s = q.data!;
  const rows = s.t.map((t, i) => ({ date: t, v: s.v[i] }));
  return (
    <div className="space-y-3">
      <Card title={s.name} right={<>
        <Badge tone={s.origin === "imported" ? "accent" : s.origin === "official" ? "info" : "neutral"}>{s.label}</Badge>
        {s.editable ? <Button variant="danger" onClick={() => remove.mutate()}><Trash2 /> Delete</Button> : null}
      </>}>
        <div className="mb-2 flex flex-wrap items-baseline gap-3">
          <span className="num text-[22px] font-semibold text-ink">{valueText(s, s.latest)}</span>
          <span className="text-[12px] text-muted">{s.unit !== "%" ? `${s.unit} · ` : ""}{fmtDate(s.latest_date)}</span>
          {isNum(s.change) ? <span className="text-[12px]"><Change v={s.change} /> <span className="text-faint">{s.change_label}</span></span> : null}
        </div>
        <TimeChart rows={rows} series={[{ key: "v", name: s.name }]} height={220} fmt={(v) => valueText(s, v)} ariaLabel={`${s.name} history`} />
        <div className="mt-2 text-[11.5px] text-faint">{s.description} Source: {s.source}. {s.points} points from {fmtDate(s.first_date)}.{s.revisions ? ` ${s.revisions} values revised by later imports (logged).` : ""}</div>
      </Card>
      <Card title="Linked stocks" bodyClassName="p-0" right={<Button variant="ghost" onClick={() => setEditLinks(!editLinks)}><Link2 /> {editLinks ? "Done" : "Edit links"}</Button>}>
        {editLinks ? <div className="border-b border-line p-3"><LinksEditor s={s} industries={industries} /></div> : null}
        {s.stocks.length ? (
          <table className="w-full text-[12px]">
            <thead>
              <tr className="text-[10.5px] uppercase tracking-wide text-faint">
                <th className="px-3 py-1.5 text-left font-semibold">Stock</th><th className="px-2 py-1.5 text-right font-semibold">Mkt cap</th>
                <th className="px-2 py-1.5 text-right font-semibold">1M</th><th className="px-2 py-1.5 text-right font-semibold">1Y</th>
                <th className="px-3 py-1.5 text-right font-semibold"><Tip content={s.correlation_note}><span tabIndex={0}>Correlation</span></Tip></th>
              </tr>
            </thead>
            <tbody>
              {s.stocks.map((r) => (
                <tr key={r.isin} className="border-t border-line/70">
                  <td className="max-w-0 px-3 py-1.5"><Link to="/company/$id" params={{ id: r.isin }} className="block truncate hover:underline">
                    <span className="font-semibold text-ink">{r.symbol}</span> <span className="text-faint">{r.linked_by}</span></Link></td>
                  <td className="num px-2 py-1.5 text-right">{fmtCrore(r.market_cap)}</td>
                  <td className="px-2 py-1.5 text-right"><Change v={r.return_1m} /></td>
                  <td className="px-2 py-1.5 text-right"><Change v={r.return_1y} /></td>
                  <td className="num px-3 py-1.5 text-right" title={r.correlation_months ? `${r.correlation_months} months` : "Fewer than 12 months in common"}>{isNum(r.correlation) ? fmtNumber(r.correlation, 2) : DASH}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <EmptyState className="py-6" title="No stocks linked">Edit links to connect this series to industries or stocks.</EmptyState>}
      </Card>
    </div>
  );
}

function SeriesRow({ s, active }: { s: TrackerSeries; active: boolean }) {
  return (
    <Link to="/sectors" search={{ view: "trackers", series: s.id }}
      className={cn("grid grid-cols-[1fr_auto] items-center gap-2 rounded-md px-2 py-1.5 text-[12px]", active ? "bg-accent-soft" : "hover:bg-surface-2")}>
      <span className="min-w-0">
        <span className="block truncate font-medium text-ink">{s.name}</span>
        <span className="block truncate text-[11px] text-faint">{valueText(s, s.latest)} {s.unit !== "%" ? s.unit : ""} · {fmtDate(s.latest_date)} · {s.label}</span>
      </span>
      <Sparkline values={s.spark.filter(isNum) as number[]} width={64} height={22} />
    </Link>
  );
}

export function Trackers({ series }: { series?: string }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [importing, setImporting] = useState(false);
  const q = useQuery({ queryKey: ["trackers"], queryFn: () => api<TrackerList>("/api/trackers") });
  const inds = useQuery({ queryKey: ["tracker-industries"], queryFn: () => api<{ industries: string[] }>("/api/trackers/industries"), staleTime: 600_000 });
  const industries = inds.data?.industries ?? [];
  const list = q.data?.series ?? [];
  const current = series ?? list[0]?.id;
  return (
    <div className="space-y-3 p-4">
      <PageHeader title="Trackers" subtitle="Macro, commodity and production series, linked to the stocks they affect. Associations, not causes."
        right={<>
          <Button asChild><Link to="/sectors">Sectors</Link></Button>
          <Button variant="primary" onClick={() => setImporting(true)}><FileUp /> Import a series</Button>
        </>} />
      {q.isLoading ? <SkeletonRows rows={10} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <div className="grid grid-cols-1 items-start gap-3 xl:grid-cols-[320px_minmax(0,1fr)]">
          <div className="space-y-3">
            {(q.data!.categories ?? []).map((c) => {
              const items = list.filter((s) => s.category === c);
              return (
                <Card key={c} title={CAT_LABEL[c] ?? c} bodyClassName="p-1.5">
                  {items.map((s) => <SeriesRow key={s.id} s={s} active={s.id === current} />)}
                  {!items.length ? <div className="px-2 py-2 text-[11.5px] text-muted">Nothing here yet. Import a series.</div> : null}
                  <div className="mt-1 space-y-1 border-t border-line/70 px-2 pt-1.5 text-[11px] text-faint">
                    {(q.data!.import_suggestions[c] ?? []).map((sug) => <div key={sug.name}><span className="text-muted">{sug.name}:</span> import only. {sug.why}</div>)}
                  </div>
                </Card>
              );
            })}
            {q.data!.unavailable.length ? (
              <Card title="Waiting for data">{q.data!.unavailable.map((u) => <div key={u.id} className="text-[11.5px] text-muted"><b className="text-ink">{u.name}</b>: {u.reason}</div>)}</Card>
            ) : null}
          </div>
          {current ? <SeriesDetail key={current} id={current} industries={industries} /> : <EmptyState title="No series yet">Import one to begin.</EmptyState>}
        </div>
      )}
      <ImportDialog open={importing} onOpenChange={setImporting} industries={industries}
        onDone={(id) => { qc.invalidateQueries({ queryKey: ["trackers"] }); navigate({ to: "/sectors", search: { view: "trackers", series: id } }); }} />
    </div>
  );
}
