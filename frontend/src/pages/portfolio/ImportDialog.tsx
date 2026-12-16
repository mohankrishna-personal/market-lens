import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { api, post } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import type { TradeImportPreview as ImportPreview } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Field } from "./TradeDialog";
import { KIND_LABELS } from "./shared";

type Kind = "file" | "contract_note" | "cas";

const HELP: Record<Kind, string> = {
  file: "A Zerodha, Groww or Upstox tradebook, or any CSV/Excel file with a row of column names (date, security, buy/sell, quantity, price). The layout is recognised by its column names; you can correct the mapping.",
  contract_note: "A contract note PDF in the common SEBI layout. Trades are read line by line and the levies (STT, stamp duty, exchange and SEBI charges, GST) are spread over the trades by value.",
  cas: "A CAS PDF from CAMS or KFintech (mutual-fund transactions) or from NSDL or CDSL (demat holdings). Read on this Mac with the open-source casparser library. A demat CAS has holdings but no purchase prices.",
};

export function ImportDialog({ open, onOpenChange, portfolioId }: { open: boolean; onOpenChange: (v: boolean) => void; portfolioId: number }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<Kind>("file");
  const [file, setFile] = useState<File | null>(null);
  const [password, setPassword] = useState("");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ added: number; duplicates: number; rejected: number } | null>(null);
  useEffect(() => {
    if (open) return;
    setFile(null);
    setPassword("");
    setPreview(null);
    setError(null);
    setDone(null);
  }, [open]);
  const read = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      form.append("file", file as File);
      if (kind !== "file") form.append("kind", kind);
      if (password) form.append("password", password);
      return api<ImportPreview>("/api/portfolio-import/preview", { method: "POST", body: form });
    },
    onSuccess: (p) => {
      setPassword("");               // used once; not kept in the page either
      setPreview(p);
      setMapping(p.mapping ?? {});
      setError(null);
    },
    onError: (e) => setError(e instanceof Error ? e.message : "The file could not be read."),
  });
  const remap = useMutation({
    mutationFn: (m: Record<string, string>) => post<ImportPreview>("/api/portfolio-import/remap", { token: preview?.token, mapping: m }),
    onSuccess: (p) => { setPreview(p); setError(null); },
    onError: (e) => setError(e instanceof Error ? e.message : "That mapping could not be applied."),
  });
  const commit = useMutation({
    mutationFn: () => post<{ added: number; duplicates: number; rejected: number }>("/api/portfolio-import/commit", { token: preview?.token, portfolio_id: portfolioId }),
    onSuccess: (r) => {
      setDone(r);
      void qc.invalidateQueries({ queryKey: ["portfolio"] });
      void qc.invalidateQueries({ queryKey: ["portfolios"] });
    },
    onError: (e) => setError(e instanceof Error ? e.message : "The import could not be saved."),
  });
  const pdf = kind !== "file";
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide title="Import trades or holdings" description="Nothing is saved until you press Import. Importing the same file again adds nothing twice.">
        {done ? (
          <div className="space-y-3 text-[13px]">
            <p className="text-ink">Imported {done.added} {done.added === 1 ? "row" : "rows"}.{done.duplicates ? ` ${done.duplicates} were already there and were skipped.` : ""}
              {done.rejected ? ` ${done.rejected} refused (kept with the reason on the Imports tab).` : ""}</p>
            <div className="flex justify-end"><Button variant="primary" onClick={() => onOpenChange(false)}>Done</Button></div>
          </div>
        ) : !preview ? (
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (file) read.mutate(); }}>
            <Segmented size="md" label="What to import" value={kind} onChange={(v) => { setKind(v); setFile(null); }}
              options={[{ value: "file", label: "Tradebook / CSV / Excel" }, { value: "contract_note", label: "Contract note (PDF)" }, { value: "cas", label: "CAS statement (PDF)" }]} />
            <p className="text-[12px] leading-relaxed text-muted">{HELP[kind]}</p>
            <Field label="File">
              <input type="file" aria-label="File" accept={pdf ? ".pdf,application/pdf" : ".csv,.xlsx,.xlsm,.txt"} onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="block w-full text-[12.5px] file:mr-3 file:rounded-md file:border file:border-line-strong file:bg-surface-2 file:px-2.5 file:py-1 file:text-[12px] file:text-ink" />
            </Field>
            {pdf ? (
              <Field label="PDF password" hint={kind === "cas" ? "A CAS is usually locked with your PAN in capitals. It is used once to open the file and is not stored." : "Contract notes are often locked with your PAN. Used once and not stored."}>
                <Input type="password" autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} aria-label="PDF password" className="max-w-[260px]" />
              </Field>
            ) : null}
            {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
            <div className="flex justify-end gap-2">
              <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
              <Button type="submit" variant="primary" disabled={!file || read.isPending}><FileUp /> {read.isPending ? "Reading…" : "Read file"}</Button>
            </div>
          </form>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
              <Badge tone="accent">{preview.kind_label}</Badge>
              <span className="text-muted">{preview.filename}{preview.sheet && preview.sheet !== "CSV" ? ` · sheet ${preview.sheet}` : ""}{preview.header_row ? ` · column names on row ${preview.header_row}` : ""}</span>
              <span className="text-ink">{preview.rows_total} to import</span>
              {Object.entries(preview.by_kind).map(([k, n]) => <Badge key={k} tone="neutral">{KIND_LABELS[k] ?? k}: {n}</Badge>)}
              {preview.first_date ? <span className="text-muted">{fmtDate(preview.first_date)} – {fmtDate(preview.last_date)}</span> : null}
              {preview.rejects_total ? <Badge tone="warn">{preview.rejects_total} refused</Badge> : null}
              {preview.name_matches ? <Badge tone="warn">{preview.name_matches} matched by name: check them</Badge> : null}
            </div>
            {preview.cas?.note ? <p className="rounded-md bg-info-soft px-2.5 py-1.5 text-[12px] text-ink">{preview.cas.note}</p> : null}
            {preview.levies ? (
              <p className="text-[12px] text-muted">Levies found on the note: {Object.entries(preview.levies).filter(([, v]) => Number(v) > 0).map(([k, v]) => `${k} ₹${v}`).join(", ") || "none"}.</p>
            ) : null}
            {preview.columns && preview.fields ? (
              <details className="rounded-md border border-line px-3 py-2" open={preview.rows_total === 0}>
                <summary className="cursor-pointer text-[12.5px] font-medium text-ink">Column mapping</summary>
                <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5 md:grid-cols-3">
                  {preview.fields.map((f) => (
                    <label key={f.key} className="flex items-center justify-between gap-2 text-[12px]">
                      <span className="text-muted">{f.label}</span>
                      <Select value={mapping[f.key] ?? ""} aria-label={f.label} className="h-7 max-w-[170px]"
                        onChange={(e) => { const m = { ...mapping }; if (e.target.value) m[f.key] = e.target.value; else delete m[f.key]; setMapping(m); }}>
                        <option value="">(not in file)</option>
                        {preview.columns!.map((c) => <option key={c} value={c}>{c}</option>)}
                      </Select>
                    </label>
                  ))}
                </div>
                <div className="mt-2 flex justify-end"><Button onClick={() => remap.mutate(mapping)} disabled={remap.isPending}>Apply mapping</Button></div>
              </details>
            ) : null}
            <div className="max-h-[300px] overflow-auto rounded-md border border-line">
              <table className="w-full text-[12px]">
                <thead className="sticky top-0 bg-surface-2 text-left text-[11px] uppercase tracking-wide text-muted">
                  <tr><th className="px-2 py-1">Date</th><th className="px-2 py-1">Kind</th><th className="px-2 py-1">Security</th><th className="px-2 py-1 text-right">Qty</th>
                    <th className="px-2 py-1 text-right">Price</th><th className="px-2 py-1 text-right">Charges</th><th className="px-2 py-1">Found by</th></tr>
                </thead>
                <tbody>
                  {preview.rows.map((r, i) => (
                    <tr key={i} className={cn("border-t border-line/70", r.confidence === "name" && "bg-warn-soft")}>
                      <td className="num px-2 py-0.5">{fmtDate(r.trade_date)}</td>
                      <td className="px-2 py-0.5">{KIND_LABELS[r.kind] ?? r.kind}</td>
                      <td className="max-w-[260px] truncate px-2 py-0.5" title={r.name}><span className="font-medium">{r.symbol}</span> <span className="text-muted">{r.name}</span></td>
                      <td className="num px-2 py-0.5 text-right">{r.quantity}</td>
                      <td className="num px-2 py-0.5 text-right">{r.price ?? "—"}</td>
                      <td className="num px-2 py-0.5 text-right">{r.charges}</td>
                      <td className="px-2 py-0.5 text-muted">{r.matched_by}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {preview.rows_total > preview.rows.length ? <div className="px-2 py-1 text-[11.5px] text-faint">First {preview.rows.length} of {preview.rows_total} shown.</div> : null}
            </div>
            {preview.rejects.length ? (
              <details className="rounded-md border border-warn/40 px-3 py-2">
                <summary className="cursor-pointer text-[12.5px] font-medium text-ink">{preview.rejects_total} rows will not be imported</summary>
                <ul className="mt-1 max-h-40 space-y-0.5 overflow-auto text-[12px] text-muted">
                  {preview.rejects.map((r, i) => <li key={i}>{r.row ? `Row ${r.row}: ` : ""}{r.reason}</li>)}
                </ul>
              </details>
            ) : null}
            {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
            <div className="flex justify-end gap-2">
              <Button onClick={() => setPreview(null)}>Choose another file</Button>
              <Button variant="primary" disabled={!preview.rows_total || commit.isPending} onClick={() => commit.mutate()}>Import {preview.rows_total} rows</Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
