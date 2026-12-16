/**
 * Settings → Excel templates: my own workbook, refilled with any company's figures (spec 6.14, Phase 6).
 *
 * A new workbook is previewed first (nothing is stored): which sheet is the data sheet, its blocks of periods,
 * and what every labelled row will receive. Corrections are re-previewed by the backend, so what is shown is
 * always what the export will do. Saved templates can be corrected the same way, made the default, downloaded
 * as uploaded, or deleted (after a confirmation).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, FileSpreadsheet, Loader2, Pencil, Star, Trash2, Upload } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Card, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tip } from "@/components/ui/tooltip";
import { api, del, download, post, put } from "@/lib/api";
import { DASH, fmtDate, fmtNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "@/pages/screener/shared";
import type {
  RowStatus, TemplateAnalysis, TemplateDetail, TemplateList, TemplateOverrides, TemplatePreview, TemplateRow, TemplateSummary, TemplateTarget,
} from "./templateTypes";

const LIST_KEY = ["templates"] as const;

const FOUND_BY: Record<string, string> = {
  name: "found by its name",
  chosen: "chosen by you",
  guess: "the sheet that looks most like a data sheet (no sheet is named “Data Sheet” or “Data”)",
  none: "no data sheet found",
};
const LAYOUT: Record<string, string> = {
  marketlens: "Market Lens standard export layout",
  screener: "Screener.in export layout",
  custom: "your own layout",
};
const KIND_WORD: Record<string, string> = { A: "Annual", Q: "Quarterly" };
const KIND_SOURCE: Record<string, string> = { title: "from its title", dates: "from its dates", chosen: "chosen by you" };
const STATUS: Record<RowStatus, { word: string; tone: "up" | "neutral" | "warn" | "info"; tip: string }> = {
  fill: { word: "Filled", tone: "up", tip: "Filled with the company's figures on every export. A figure Market Lens does not have is left blank, never 0." },
  leave: { word: "Left as is", tone: "neutral", tip: "Not recognised or left alone by you: the template's own cells stay exactly as they are, for every company." },
  clear: { word: "Cleared", tone: "warn", tip: "Emptied on every export, so an old company's figures never remain." },
  kept: { word: "Formulas kept", tone: "info", tip: "Every period cell of this row holds a formula, so it is kept as it is (formulas are never overwritten)." },
};

/** A form post with the file and its optional fields (the token goes in the header, as for every request). */
function postForm<T>(path: string, fields: Record<string, string | Blob | null | undefined>): Promise<T> {
  const form = new FormData();
  for (const [k, v] of Object.entries(fields)) if (v !== null && v !== undefined && v !== "") form.append(k, v);
  return api<T>(path, { method: "POST", body: form });
}

function fileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${fmtNumber(bytes / (1024 * 1024), 1, "international")} MB`;
  return `${fmtNumber(Math.max(1, Math.round(bytes / 1024)), 0, "international")} KB`;
}

const errorText = (e: unknown, fallback: string) => (e instanceof Error && e.message ? e.message : fallback);

// ----------------------------------------------------------------------------- the mapping view (preview and saved)

/** What the row's picker shows: "auto" (the automatic match), "leave" (null), or a target key. */
function rowChoice(r: TemplateRow): string {
  if (!r.corrected) return "auto";
  return r.target ?? "leave";
}

function TargetSelect({ r, targets, disabled, onChange }: {
  r: TemplateRow; targets: TemplateTarget[]; disabled?: boolean; onChange: (value: string | null) => void;
}) {
  const groups = useMemo(() => {
    const out = new Map<string, TemplateTarget[]>();
    for (const t of targets) {
      if (t.key === "clear") continue;
      const isMeta = t.group.startsWith("Company details");
      if ((r.section === null) !== isMeta) continue;      // a row outside a block of periods can only take a company detail
      out.set(t.group, [...(out.get(t.group) ?? []), t]);
    }
    return [...out.entries()];
  }, [targets, r.section]);
  const suggested = r.suggested ? targets.find((t) => t.key === r.suggested)?.label ?? r.suggested : null;
  return (
    <Select aria-label={`What row ${r.row} (${r.label}) receives`} value={rowChoice(r)} disabled={disabled} className="h-7 w-full max-w-[300px] text-[12px]"
      onChange={(e) => onChange(e.target.value === "leave" ? null : e.target.value)}>
      <option value="auto">{suggested ? `Automatic: ${suggested}` : "Automatic: not recognised"}</option>
      <option value="leave">Leave this row alone</option>
      {r.section !== null ? <option value="clear">Clear this row on every export</option> : null}
      {groups.map(([group, items]) => (
        <optgroup key={group} label={group}>
          {items.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </optgroup>
      ))}
    </Select>
  );
}

function Match({ r }: { r: TemplateRow }) {
  if (r.corrected) return <span className="text-[11.5px] text-accent">Your choice</span>;
  if (!r.suggested) return <span className="text-[11.5px] text-faint" title="No line item has a name like this label">{DASH}</span>;
  const exact = r.confidence >= 1;
  return (
    <Tip content={exact ? "The label matches the line item's name." : `The label is similar to the line item's name (${fmtNumber(r.confidence * 100, 0)}% alike). Check it.`}>
      <span className={cn("cursor-help text-[11.5px]", exact ? "text-muted" : "font-medium text-warn")}>
        {exact ? "Exact name" : `Similar, ${fmtNumber(r.confidence * 100, 0)}%`}
      </span>
    </Tip>
  );
}

function needsLook(r: TemplateRow): boolean {
  return r.corrected || (r.has_figures && !r.target && r.kind === "item") || (Boolean(r.target) && r.confidence < 1);
}

export function MappingView({ a, busy, onRow, onKind, onSheet }: {
  a: TemplateAnalysis; busy?: boolean;
  onRow: (row: number, value: string | null) => void;
  onKind: (headerRow: number, value: "A" | "Q" | "auto") => void;
  onSheet: (sheet: string) => void;
}) {
  const [onlyCheck, setOnlyCheck] = useState(false);
  const sectionTitle = (i: number | null) => (i === null ? "Company details" : a.sections[i]?.title || `Block ${i + 1}`);
  const rows = onlyCheck ? a.rows.filter(needsLook) : a.rows;
  const toCheck = a.rows.filter(needsLook).length;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[12.5px]">
        <label className="flex items-center gap-2">
          <span className="text-muted">Data sheet</span>
          <Select aria-label="Data sheet" value={a.sheet ?? ""} disabled={busy} className="h-7 w-[220px] text-[12px]" onChange={(e) => onSheet(e.target.value)}>
            {a.sheet === null ? <option value="">Choose a sheet</option> : null}
            {a.sheets.map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </label>
        <span className="text-muted">{FOUND_BY[a.sheet_found_by] ?? a.sheet_found_by}</span>
        {a.sheet ? <span className="text-muted">Layout: {LAYOUT[a.layout] ?? a.layout}</span> : null}
        {busy ? <span className="flex items-center gap-1 text-faint"><Loader2 className="size-3.5 animate-spin" /> Checking…</span> : null}
      </div>

      {a.warnings.length ? (
        <ul className="space-y-1 rounded-lg bg-warn-soft px-3 py-2 text-[12px] leading-snug text-warn" role="status">
          {a.warnings.map((w) => <li key={w} className="flex gap-2"><AlertTriangle className="mt-px size-3.5 shrink-0" /><span>{w}</span></li>)}
        </ul>
      ) : null}

      {a.sections.length ? (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-faint">Blocks of periods</div>
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full text-[12px]">
              <thead className="bg-surface-2 text-left text-[11px] text-muted">
                <tr><th className="px-2 py-1.5 font-medium">Block</th><th className="px-2 py-1.5 font-medium">Dates in</th><th className="px-2 py-1.5 font-medium">Periods</th>
                  <th className="px-2 py-1.5 text-right font-medium">Columns</th><th className="px-2 py-1.5 text-right font-medium">Rows recognised</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {a.sections.map((s) => (
                  <tr key={s.header_row}>
                    <td className="px-2 py-1.5 font-medium text-ink">{s.title || `Block ${s.index + 1}`}</td>
                    <td className="num px-2 py-1.5 text-muted">Row {s.header_row}, {s.first_cell} to {s.last_cell}</td>
                    <td className="px-2 py-1.5">
                      <span className="flex items-center gap-2">
                        <Select aria-label={`Periods of the block in row ${s.header_row}`} value={s.kind_source === "chosen" && s.kind ? s.kind : "auto"} disabled={busy}
                          className="h-7 w-[170px] text-[12px]" onChange={(e) => onKind(s.header_row, e.target.value as "A" | "Q" | "auto")}>
                          <option value="auto">Automatic: {s.kind ? KIND_WORD[s.kind] : "not known"}</option>
                          <option value="A">Annual</option>
                          <option value="Q">Quarterly</option>
                        </Select>
                        <span className="text-[11px] text-faint">{s.kind ? (KIND_SOURCE[s.kind_source] ?? "") : ""}</span>
                      </span>
                    </td>
                    <td className="num px-2 py-1.5 text-right">{s.columns}</td>
                    <td className="num px-2 py-1.5 text-right">{s.recognised}{s.dates_kept ? <span className="ml-1 text-faint" title="Dates that are formulas are kept as they are">({s.dates_kept} dates kept)</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-1 text-[11.5px] text-faint">Each block receives the company's latest periods, as many as it has columns, oldest to newest.</p>
        </div>
      ) : null}

      {a.rows.length ? (
        <div>
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">
              Rows: {a.recognised} recognised, {a.unrecognised} not recognised
            </div>
            <label className="flex items-center gap-2 text-[12px] text-muted">
              <Switch checked={onlyCheck} onCheckedChange={setOnlyCheck} label="Only rows to check" />
              Only rows to check ({toCheck})
            </label>
          </div>
          <div className="max-h-[360px] overflow-auto rounded-lg border border-line">
            <table className="w-full text-[12px]">
              <thead className="sticky top-0 z-[1] bg-surface-2 text-left text-[11px] text-muted">
                <tr><th className="px-2 py-1.5 text-right font-medium">Row</th><th className="px-2 py-1.5 font-medium">Label in the workbook</th>
                  <th className="px-2 py-1.5 font-medium">Block</th><th className="px-2 py-1.5 font-medium">Receives</th><th className="px-2 py-1.5 font-medium">Match</th>
                  <th className="px-2 py-1.5 font-medium">On export</th></tr>
              </thead>
              <tbody className="divide-y divide-line">
                {rows.map((r) => {
                  const st = STATUS[r.status] ?? STATUS.leave;
                  return (
                    <tr key={r.row} className={cn(needsLook(r) && !r.corrected && "bg-warn-soft/40")}>
                      <td className="num px-2 py-1 text-right text-faint">{r.row}</td>
                      <td className="max-w-[220px] truncate px-2 py-1 text-ink" title={r.label}>{r.label}</td>
                      <td className="max-w-[160px] truncate px-2 py-1 text-muted">{sectionTitle(r.section)}</td>
                      <td className="px-2 py-1"><TargetSelect r={r} targets={a.targets} disabled={busy} onChange={(v) => onRow(r.row, v)} /></td>
                      <td className="px-2 py-1"><Match r={r} /></td>
                      <td className="px-2 py-1">
                        <Tip content={st.tip}><span className="cursor-help"><Badge tone={st.tone}>{st.word}</Badge></span></Tip>
                        {r.cells_kept && r.status !== "kept" ? <span className="ml-1 text-[11px] text-faint" title="Cells holding a formula are never written to">{r.cells_kept} formula{r.cells_kept === 1 ? "" : "s"} kept</span> : null}
                      </td>
                    </tr>
                  );
                })}
                {!rows.length ? <tr><td colSpan={6} className="px-2 py-3 text-center text-muted">Nothing to check: every row is matched by its exact name.</td></tr> : null}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </div>
  );
}

// ----------------------------------------------------------------------------- a new workbook: preview, correct, save

/** Mounted afresh for each chosen file (see the `key` where it is used), so nothing carries over from the last one. */
function NewTemplateDialog({ file, onClose, first }: { file: File; onClose: () => void; first: boolean }) {
  const qc = useQueryClient();
  const [sheet, setSheet] = useState<string | null>(null);
  const [overrides, setOverrides] = useState<TemplateOverrides>({ rows: {}, kinds: {} });
  const [name, setName] = useState(() => file.name.replace(/\.(xlsx|xlsm)$/i, ""));
  const [makeDefault, setMakeDefault] = useState(false);
  const [preview, setPreview] = useState<TemplatePreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  const check = useMutation({
    mutationFn: (v: { sheet: string | null; overrides: TemplateOverrides }) => postForm<TemplatePreview>("/api/templates/preview", {
      file, sheet: v.sheet, overrides: JSON.stringify(v.overrides),
    }),
    onSuccess: (p) => { setPreview(p); setError(null); },
    onError: (e) => setError(errorText(e, "This workbook could not be read.")),
  });
  useEffect(() => {
    check.mutate({ sheet, overrides });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sheet, overrides]);

  const save = useMutation({
    mutationFn: () => postForm<TemplateDetail>("/api/templates", {
      file, name: name.trim() || null, sheet, overrides: JSON.stringify(overrides), make_default: makeDefault ? "true" : "false",
    }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: LIST_KEY }); onClose(); },
    onError: (e) => setError(errorText(e, "The template could not be saved.")),
  });

  const onRow = (row: number, value: string | null) => {
    const rows = { ...overrides.rows };
    if (value === "auto") delete rows[String(row)];
    else rows[String(row)] = value;
    setOverrides({ ...overrides, rows });
  };
  const onKind = (headerRow: number, value: "A" | "Q" | "auto") => {
    const kinds = { ...overrides.kinds };
    if (value === "auto") delete kinds[String(headerRow)];
    else kinds[String(headerRow)] = value;
    setOverrides({ ...overrides, kinds });
  };
  const onSheet = (s: string) => {
    setSheet(s || null);
    setOverrides({ rows: {}, kinds: {} });          // row numbers belong to the sheet they were set on
  };

  return (
    <Dialog open onOpenChange={(v) => { if (!v) onClose(); }}>
      <DialogContent wide title="Add an Excel template" description={`${file.name} · ${fileSize(file.size)} · nothing is stored until you press Save`}>
        {!preview && check.isPending ? <SkeletonRows rows={6} /> : null}
        {error ? <div className="mb-3 rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
        {preview ? <MappingView a={preview} busy={check.isPending} onRow={onRow} onKind={onKind} onSheet={onSheet} /> : null}
        <div className="mt-4 flex flex-wrap items-end justify-between gap-3 border-t border-line pt-3">
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-2 text-[12.5px]">
              <span className="text-muted">Name</span>
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} className="h-7 w-[240px]" aria-label="Template name" />
            </label>
            {first ? (
              <span className="text-[12px] text-muted">Your first template becomes the default in the Export menu.</span>
            ) : (
              <label className="flex items-center gap-2 text-[12.5px] text-muted">
                <Switch checked={makeDefault} onCheckedChange={setMakeDefault} label="Make this the default template" />
                Make it the default
              </label>
            )}
          </div>
          <div className="flex gap-2">
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" disabled={!preview?.usable || check.isPending || save.isPending}
              title={preview && !preview.usable ? "Nothing on this sheet can be filled yet: choose the data sheet or correct the rows" : undefined}
              onClick={() => save.mutate()}>
              {save.isPending ? <Loader2 className="animate-spin" /> : null} Save template
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// ----------------------------------------------------------------------------- a saved template: correct, rename

function EditTemplateDialog({ id, onClose }: { id: number | null; onClose: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["template", id], enabled: id !== null, queryFn: () => api<TemplateDetail>(`/api/templates/${id}`) });
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (q.data) setName(q.data.name);
  }, [q.data]);
  useEffect(() => setError(null), [id]);

  const change = useMutation({
    mutationFn: (body: { name?: string; sheet?: string; rows?: Record<string, string | null>; kinds?: Record<string, string> }) =>
      put<TemplateDetail>(`/api/templates/${id}`, body),
    onSuccess: (d) => {
      qc.setQueryData(["template", id], d);
      setError(null);
      void qc.invalidateQueries({ queryKey: LIST_KEY });
    },
    onError: (e) => setError(errorText(e, "That change could not be saved.")),
  });
  const d = q.data;
  return (
    <Dialog open={id !== null} onOpenChange={(v) => { if (!v) onClose(); }}>
      <DialogContent wide title={d ? `Template: ${d.name}` : "Template"} description={d ? `${d.filename} · ${fileSize(d.size)}${d.macros ? " · macros kept, never run" : ""}` : undefined}>
        {q.isLoading ? <SkeletonRows rows={6} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : d ? (
          <>
            <form className="mb-3 flex items-center gap-2 text-[12.5px]" onSubmit={(e) => { e.preventDefault(); if (name.trim() && name.trim() !== d.name) change.mutate({ name: name.trim() }); }}>
              <span className="text-muted">Name</span>
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} className="h-7 w-[260px]" aria-label="Template name" />
              <Button type="submit" disabled={!name.trim() || name.trim() === d.name || change.isPending}>Rename</Button>
            </form>
            {error ? <div className="mb-3 rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
            <MappingView a={d} busy={change.isPending}
              onRow={(row, value) => change.mutate({ rows: { [String(row)]: value } })}
              onKind={(row, value) => change.mutate({ kinds: { [String(row)]: value } })}
              onSheet={(s) => { if (s && s !== d.sheet) change.mutate({ sheet: s }); }} />
            <p className="mt-3 text-[11.5px] text-faint">Each change is saved straight away and applies to the next export.</p>
          </>
        ) : null}
        <div className="mt-3 flex justify-end"><Button onClick={onClose}>Done</Button></div>
      </DialogContent>
    </Dialog>
  );
}

// ----------------------------------------------------------------------------- the card

function TemplateRowItem({ t, onEdit, onDelete, onDefault, busy }: {
  t: TemplateSummary; onEdit: () => void; onDelete: () => void; onDefault: () => void; busy: boolean;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  const ext = t.macros ? ".xlsm" : ".xlsx";
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-1.5 text-[13px] font-medium text-ink">
          <FileSpreadsheet className="size-3.5 text-muted" />
          {t.name}
          {t.is_default ? <Badge tone="accent">Default</Badge> : null}
          {t.macros ? <Tip content="This workbook contains macros. They are kept in every export and never run by Market Lens."><span><Badge tone="outline">Macros</Badge></span></Tip> : null}
          {t.file_missing ? <Badge tone="down">File missing</Badge> : null}
        </div>
        <div className="mt-0.5 text-[11.5px] text-muted">
          {t.filename} · data sheet “{t.sheet}” · {fileSize(t.size)} · updated {fmtDate(t.updated_at)}
        </div>
        {t.file_missing ? <div className="mt-0.5 text-[11.5px] text-down">The workbook is missing from the app's documents folder. Delete this template and add the file again.</div> : null}
        {failed ? <div className="mt-0.5 text-[11.5px] text-down">{failed}</div> : null}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <Button onClick={onEdit} disabled={t.file_missing} title="Check and correct what each row receives"><Pencil /> Rows</Button>
        {t.is_default ? null : <Button onClick={onDefault} disabled={busy} title="Use this template first in the company page's Export menu"><Star /> Make default</Button>}
        <Button size="icon" title="Download the workbook as you uploaded it" aria-label={`Download ${t.name} as uploaded`} disabled={t.file_missing}
          onClick={async () => {
            setFailed(null);
            try {
              await download(`/api/templates/${t.id}/file`, t.filename || `${t.name}${ext}`);
            } catch (e) {
              setFailed(errorText(e, "The file could not be downloaded."));
            }
          }}>
          <Download />
        </Button>
        <Button size="icon" variant="ghost" title="Delete this template" aria-label={`Delete ${t.name}`} onClick={onDelete}><Trash2 /></Button>
      </div>
    </li>
  );
}

export function ExcelTemplatesCard() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: LIST_KEY, queryFn: () => api<TemplateList>("/api/templates") });
  const [file, setFile] = useState<File | null>(null);
  const [picked, setPicked] = useState(0);
  const [editing, setEditing] = useState<number | null>(null);
  const [doomed, setDoomed] = useState<TemplateSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const templates = list.data?.templates ?? [];
  const full = list.data ? templates.length >= list.data.max_templates : false;

  const setDefault = useMutation({
    mutationFn: (id: number) => post<{ templates: TemplateSummary[] }>(`/api/templates/${id}/default`, { default: true }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: LIST_KEY }),
    onError: (e) => setError(errorText(e, "That change could not be saved.")),
  });
  const remove = useMutation({
    mutationFn: (id: number) => del<{ deleted: boolean }>(`/api/templates/${id}`),
    onSuccess: () => { setDoomed(null); void qc.invalidateQueries({ queryKey: LIST_KEY }); },
    onError: (e) => { setDoomed(null); setError(errorText(e, "The template could not be deleted.")); },
  });

  // Arriving from the company page's "Manage templates…" (/settings#templates): bring the card into view.
  useEffect(() => {
    if (window.location.hash === "#templates") document.getElementById("templates")?.scrollIntoView({ block: "start" });
  }, [list.isSuccess]);

  return (
    <div id="templates" className="scroll-mt-4">
      <Card title="Excel templates" right={<span>Your own workbook, refilled with any company's figures</span>}>
        <p className="text-[12.5px] leading-relaxed text-muted">
          A template is your own Excel workbook (.xlsx or .xlsm) with one data sheet: rows of figures under a row of period dates, which
          your other sheets point at with formulas. On a company page, <span className="font-medium text-ink">Export → Fill …</span> copies
          the workbook and fills only the data sheet with that company's reported figures. Formulas, formatting, charts and macros are kept;
          a figure Market Lens does not have is left blank, never 0; macros are never run. Every export adds a sheet saying where each figure
          came from. You check what each row will receive before anything is saved.
        </p>
        {error ? <div className="mt-2 rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down" role="alert">{error}</div> : null}
        <div className="mt-3">
          {list.isLoading ? <SkeletonRows rows={2} className="p-0" /> : list.error ? <ErrorState className="py-6" error={list.error} retry={() => list.refetch()} /> : (
            templates.length ? (
              <ul className="divide-y divide-line border-y border-line">
                {templates.map((t) => (
                  <TemplateRowItem key={t.id} t={t} busy={setDefault.isPending} onEdit={() => setEditing(t.id)} onDelete={() => setDoomed(t)}
                    onDefault={() => { setError(null); setDefault.mutate(t.id); }} />
                ))}
              </ul>
            ) : (
              <div className="rounded-lg border border-dashed border-line-strong px-3 py-4 text-[12.5px] text-muted">
                No template yet. A good start: on any company page choose <span className="font-medium text-ink">Export → Standard workbook</span>,
                build your own sheets on its “Data” sheet, then add that workbook here.
              </div>
            )
          )}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <label className={cn("inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border border-line-strong px-2.5 text-[12px] font-medium text-ink hover:bg-surface-2",
            full && "pointer-events-none opacity-50")}>
            <Upload className="size-3.5" /> Add a template…
            <input type="file" accept=".xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel.sheet.macroEnabled.12"
              className="sr-only" aria-label="Excel workbook to add as a template" disabled={full}
              onChange={(e) => { const f = e.target.files?.[0] ?? null; setError(null); setFile(f); setPicked((n) => n + 1); e.target.value = ""; }} />
          </label>
          <span className="text-[11.5px] text-faint">
            {list.data ? `Up to ${list.data.max_templates} templates, ${list.data.max_upload_mb} MB each. Kept on this Mac and included in backups.` : null}
            {full ? " You have reached the limit: delete one first." : ""}
          </span>
        </div>
      </Card>
      {file ? <NewTemplateDialog key={picked} file={file} first={!templates.length} onClose={() => setFile(null)} /> : null}
      <EditTemplateDialog id={editing} onClose={() => setEditing(null)} />
      <ConfirmDialog open={doomed !== null} onOpenChange={(v) => { if (!v) setDoomed(null); }} title={`Delete “${doomed?.name ?? ""}”?`}
        confirmLabel="Delete template" busy={remove.isPending} onConfirm={() => doomed && remove.mutate(doomed.id)}>
        The template and its stored copy of {doomed?.filename ?? "the workbook"} are removed from Market Lens. Workbooks you already exported are not
        touched, and a backup made before today still holds it.
      </ConfirmDialog>
    </div>
  );
}
