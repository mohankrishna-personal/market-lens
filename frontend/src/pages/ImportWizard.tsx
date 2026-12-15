import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { CheckCircle2, FileSpreadsheet, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { api, post, qs, upload } from "@/lib/api";
import { DASH, fmtDate, fmtNumber, isNum } from "@/lib/format";
import type { Basis, ImportPreview, ImportResult, SearchResult } from "@/lib/types";
import { cn } from "@/lib/utils";

const UNIT_LABEL: Record<string, string> = {
  crore: "Rs crore", lakh: "Rs lakh", million: "Rs million", thousand: "Rs thousand", rupees: "Rupees",
};

/** Import statements from my own CSV/Excel files: preview, correct the mapping, then commit. */
export function ImportWizard({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const fileRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [isin, setIsin] = useState("");
  const [companyLabel, setCompanyLabel] = useState("");
  const [basis, setBasis] = useState<Basis>("C");
  const [unit, setUnit] = useState("crore");
  const [overrides, setOverrides] = useState<Record<string, Record<string, string | null>>>({});
  const [periodTypes, setPeriodTypes] = useState<Record<string, string>>({});
  const [search, setSearch] = useState("");
  const [dragging, setDragging] = useState(false);
  const [result, setResult] = useState<ImportResult | null>(null);

  const reset = () => {
    setPreview(null); setIsin(""); setCompanyLabel(""); setBasis("C"); setUnit("crore"); setOverrides({}); setPeriodTypes({});
    setSearch(""); setResult(null);
  };
  useEffect(() => {
    if (!open) reset();
  }, [open]);

  const previewMut = useMutation({
    mutationFn: (file: File) => upload<ImportPreview>("/api/import/preview", file),
    onSuccess: (p) => {
      setPreview(p);
      setBasis(p.basis_default);
      setUnit(p.unit_default);
      const best = p.matches[0];
      if (best && best.score >= 0.85) {
        setIsin(best.isin);
        setCompanyLabel(`${best.symbol} · ${best.name}`);
      }
    },
  });
  const commitMut = useMutation({
    mutationFn: () => post<ImportResult>("/api/import/commit", { token: preview!.token, isin, basis, unit, overrides, period_types: periodTypes }),
    onSuccess: (r) => {
      setResult(r);
      qc.invalidateQueries();
    },
  });
  const found = useQuery({
    queryKey: ["import-search", search],
    queryFn: () => api<SearchResult>(`/api/search${qs({ q: search })}`),
    enabled: search.trim().length > 1,
  });

  const pick = (file: File | undefined | null) => {
    if (file) previewMut.mutate(file);
  };
  const mapped = preview ? preview.sections.reduce((n, s) => n + s.rows.filter((r) => (overrides[String(s.index)]?.[r.label] ?? r.item)).length, 0) : 0;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide title="Import financial statements" description="From your own CSV or Excel files, including a company workbook exported from your own Screener.in account. The file is read on this Mac only.">
        {result ? (
          <div className="space-y-3">
            <div className="flex items-start gap-3 rounded-lg bg-up-soft p-3">
              <CheckCircle2 className="mt-0.5 size-5 text-up" />
              <div className="text-[13px]">
                <div className="font-semibold text-ink">Imported {result.company} ({result.basis === "C" ? "consolidated" : "standalone"})</div>
                <div className="mt-0.5 text-muted">
                  {result.new.toLocaleString("en-IN")} new figures, {result.changed.toLocaleString("en-IN")} revised (old values kept in the revision log),{" "}
                  {result.unchanged.toLocaleString("en-IN")} unchanged, across {result.periods} periods from {fmtDate(result.first_period)} to {fmtDate(result.last_period)}.
                </div>
                {result.quarantined ? <div className="mt-1 text-warn">{result.quarantined} cell(s) were not numbers and were placed in quarantine for review.</div> : null}
                {result.unmapped.length ? <div className="mt-1 text-faint">Rows left out (no line item chosen): {result.unmapped.join(", ")}.</div> : null}
              </div>
            </div>
            <div className="flex justify-end gap-2">
              <Button onClick={reset}>Import another file</Button>
              <Button variant="primary" onClick={() => { onOpenChange(false); navigate({ to: "/company/$id", params: { id: result.isin }, search: { tab: "financials" } }); }}>
                Open the company
              </Button>
            </div>
          </div>
        ) : !preview ? (
          <div className="space-y-3">
            <div
              onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files[0]); }}
              className={cn("flex flex-col items-center gap-2 rounded-xl border-2 border-dashed px-6 py-10 text-center", dragging ? "border-accent bg-accent-soft" : "border-line-strong bg-surface-2")}
            >
              <FileSpreadsheet className="size-8 text-faint" />
              <div className="text-[13px] font-semibold text-ink">Drop a .xlsx or .csv file here</div>
              <div className="max-w-[520px] text-[12px] text-muted">
                Understood layouts: the “Data Sheet” of a Screener.in company export, or any table with line items down the first column and
                periods (Mar 2024, FY24, Q1FY25, 2024-03-31…) across the top.
              </div>
              <input ref={fileRef} type="file" accept=".xlsx,.xlsm,.csv" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
              <Button variant="primary" size="md" onClick={() => fileRef.current?.click()} disabled={previewMut.isPending}>
                <Upload /> {previewMut.isPending ? "Reading…" : "Choose a file"}
              </Button>
            </div>
            {previewMut.isError ? <div className="rounded-lg bg-down-soft px-3 py-2 text-[12.5px] text-down">{(previewMut.error as Error).message}</div> : null}
          </div>
        ) : (
          <div className="space-y-3">
            <div className="grid grid-cols-1 gap-3 md:grid-cols-[1.4fr_auto_auto]">
              <div>
                <div className="mb-1 text-[11.5px] font-semibold text-muted">Company {preview.company_name ? <span className="font-normal text-faint">(file says: {preview.company_name})</span> : null}</div>
                {isin ? (
                  <div className="flex items-center gap-2 rounded-md border border-line-strong bg-surface-2 px-2.5 py-1.5 text-[12.5px]">
                    <span className="min-w-0 flex-1 truncate font-medium text-ink">{companyLabel}</span>
                    <span className="num text-faint">{isin}</span>
                    <Button size="sm" variant="ghost" onClick={() => { setIsin(""); setCompanyLabel(""); }}>Change</Button>
                  </div>
                ) : (
                  <div>
                    <Input autoFocus value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Type a company name or symbol" />
                    <div className="mt-1 max-h-40 overflow-auto rounded-md border border-line">
                      {(search.trim().length > 1 ? found.data?.securities ?? [] : preview.matches.map((m) => ({ isin: m.isin, symbol: m.symbol, name: m.name }))).map((s) => (
                        <button key={s.isin} type="button" className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px] hover:bg-surface-2"
                          onClick={() => { setIsin(s.isin); setCompanyLabel(`${s.symbol} · ${s.name}`); }}>
                          <span className="w-28 shrink-0 font-semibold text-ink">{s.symbol}</span>
                          <span className="truncate text-muted">{s.name}</span>
                        </button>
                      ))}
                      {search.trim().length <= 1 && !preview.matches.length ? <div className="px-2.5 py-2 text-[12px] text-muted">No automatic match. Search for the company above.</div> : null}
                    </div>
                  </div>
                )}
              </div>
              <div>
                <div className="mb-1 text-[11.5px] font-semibold text-muted">Figures are</div>
                <Segmented size="md" label="Basis" value={basis} onChange={setBasis} options={[{ value: "C", label: "Consolidated" }, { value: "S", label: "Standalone" }]} />
              </div>
              <div>
                <div className="mb-1 text-[11.5px] font-semibold text-muted">Amounts in</div>
                <Select value={unit} onChange={(e) => setUnit(e.target.value)}>
                  {preview.units.map((u) => <option key={u} value={u}>{UNIT_LABEL[u] ?? u}</option>)}
                </Select>
              </div>
            </div>
            {preview.warnings.map((w) => <div key={w} className="rounded-lg bg-warn-soft px-3 py-1.5 text-[12px] text-warn">{w}</div>)}

            <div className="max-h-[44vh] space-y-3 overflow-auto pr-1">
              {preview.sections.map((s) => {
                const key = String(s.index);
                const ptype = periodTypes[key] ?? s.period_type;
                return (
                  <div key={s.index} className="rounded-lg border border-line">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-3 py-1.5">
                      <div className="text-[12.5px] font-semibold text-ink">
                        {s.title} <span className="ml-1 font-normal text-faint">{s.periods.length} periods, {fmtDate(s.periods[0])} to {fmtDate(s.periods[s.periods.length - 1])}</span>
                      </div>
                      <Segmented label="Period type" value={ptype} onChange={(v) => setPeriodTypes({ ...periodTypes, [key]: v })}
                        options={[{ value: "A", label: "Annual" }, { value: "Q", label: "Quarterly" }]} />
                    </div>
                    <table className="w-full text-[12px]">
                      <thead>
                        <tr className="text-[10.5px] uppercase tracking-wide text-faint">
                          <th className="px-3 py-1 text-left font-semibold">Row in the file</th>
                          <th className="px-2 py-1 text-left font-semibold">Becomes</th>
                          <th className="px-3 py-1 text-right font-semibold">Latest values</th>
                        </tr>
                      </thead>
                      <tbody>
                        {s.rows.map((r) => {
                          const chosen = overrides[key]?.[r.label] !== undefined ? overrides[key][r.label] : r.item;
                          return (
                            <tr key={r.label} className="border-t border-line/70">
                              <td className="px-3 py-1 text-ink">
                                {r.label}
                                {r.non_numeric ? <Badge tone="warn" className="ml-1.5">{r.non_numeric} non-numeric</Badge> : null}
                              </td>
                              <td className="px-2 py-1">
                                <Select
                                  className={cn("h-6 w-56 text-[11.5px]", !chosen && "text-faint")}
                                  value={chosen ?? ""}
                                  onChange={(e) => setOverrides({ ...overrides, [key]: { ...(overrides[key] ?? {}), [r.label]: e.target.value || null } })}
                                >
                                  <option value="">Skip this row</option>
                                  {preview.line_items.map((li) => <option key={li.key} value={li.key}>{li.label}</option>)}
                                </Select>
                                {r.item && r.confidence < 1 && overrides[key]?.[r.label] === undefined ? <span className="ml-1.5 text-[10.5px] text-warn">best guess, please check</span> : null}
                              </td>
                              <td className="num px-3 py-1 text-right text-muted">{r.sample.map((v) => (isNum(v) ? fmtNumber(v, Math.abs(v) >= 100 ? 0 : 2) : DASH)).join("   ")}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                );
              })}
            </div>

            {commitMut.isError ? <div className="rounded-lg bg-down-soft px-3 py-2 text-[12.5px] text-down">{(commitMut.error as Error).message}</div> : null}
            <div className="flex items-center justify-between gap-3">
              <div className="text-[11.5px] text-muted">
                {mapped} rows will be imported and marked <Badge tone="accent">imported</Badge>. Existing figures from this source are never silently overwritten.
              </div>
              <div className="flex gap-2">
                <Button onClick={reset}>Choose another file</Button>
                <Button variant="primary" size="md" disabled={!isin || commitMut.isPending || mapped === 0} onClick={() => commitMut.mutate()}>
                  {commitMut.isPending ? "Importing…" : !isin ? "Choose the company first" : "Import"}
                </Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
