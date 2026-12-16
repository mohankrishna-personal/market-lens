import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input, Textarea } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { api, del, patch, post } from "@/lib/api";
import { fmtNumber, isNum } from "@/lib/format";
import type { JournalEntry } from "@/lib/types";
import { Field, SecurityPicker } from "@/pages/portfolio/TradeDialog";
import { Screenshot } from "./Screenshot";

type Draft = Record<string, string>;
const TEXT = ["setup", "thesis", "entry_date", "entry_price", "quantity", "stop", "target", "exit_date", "exit_price", "exit_reason", "fees", "review", "grade"] as const;

function toDraft(e?: JournalEntry | null): Draft {
  const d: Draft = { direction: e?.direction ?? "long", status: e?.status ?? "open", isin: e?.isin ?? "", symbol: e?.symbol ?? "", tags: (e?.tags ?? []).join(", ") };
  for (const k of TEXT) d[k] = (e?.[k] as string | null) ?? "";
  if (!e) d.entry_date = new Date().toISOString().slice(0, 10);
  return d;
}

/** Plan, open or close a trade: setup, thesis, entry, stop, target, exit and reason, a screenshot and a review. */
export function JournalDialog({ open, onOpenChange, editing, setups }: {
  open: boolean; onOpenChange: (v: boolean) => void; editing?: JournalEntry | null; setups: string[];
}) {
  const qc = useQueryClient();
  const [d, setD] = useState<Draft>(toDraft());
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<JournalEntry | null>(null);
  useEffect(() => { if (open) { setD(toDraft(editing)); setError(null); setSaved(editing ?? null); } }, [open, editing]);
  const set = (k: string, v: string) => setD((x) => ({ ...x, [k]: v }));
  const entry = saved ?? editing ?? null;
  const save = useMutation({
    mutationFn: () => {
      const body: Record<string, unknown> = { ...d, tags: d.tags };
      for (const k of Object.keys(body)) if (body[k] === "") body[k] = null;
      body.isin = d.isin || null;
      body.symbol = d.symbol || null;
      return entry ? patch<JournalEntry>(`/api/journal/${entry.id}`, body) : post<JournalEntry>("/api/journal", body);
    },
    onSuccess: (e) => { setSaved(e); void qc.invalidateQueries({ queryKey: ["journal"] }); onOpenChange(false); },
    onError: (e) => setError(e instanceof Error ? e.message : "Could not save."),
  });
  const shot = useMutation({
    mutationFn: async (file: File) => {
      let target = entry;
      if (!target) target = await post<JournalEntry>("/api/journal", { ...d, isin: d.isin || null, symbol: d.symbol || null });
      const form = new FormData();
      form.append("file", file);
      return api<JournalEntry>(`/api/journal/${target.id}/screenshot`, { method: "POST", body: form });
    },
    onSuccess: (e) => { setSaved(e); void qc.invalidateQueries({ queryKey: ["journal"] }); },
    onError: (e) => setError(e instanceof Error ? e.message : "The image could not be saved."),
  });
  const unshot = useMutation({
    mutationFn: () => del<JournalEntry>(`/api/journal/${entry!.id}/screenshot`),
    onSuccess: (e) => { setSaved(e); void qc.invalidateQueries({ queryKey: ["journal"] }); },
  });
  const n = (k: string) => (d[k] === "" ? null : Number(d[k]));
  const entryP = n("entry_price"), stop = n("stop"), target = n("target"), qty = n("quantity");
  const long = d.direction === "long";
  const risk = isNum(entryP) && isNum(stop) ? (long ? entryP - stop : stop - entryP) : null;
  const reward = isNum(entryP) && isNum(target) ? (long ? target - entryP : entryP - target) : null;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide title={editing ? `Journal: ${editing.symbol ?? "trade"}` : "New journal entry"} description="Private to this Mac. R-multiples need a stop on the right side of the entry.">
        <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
          <div className="space-y-3">
            <Field label="Security"><SecurityPicker value={d.isin} label={d.symbol} onChange={(i, l) => { set("isin", i); set("symbol", l.split(" · ")[0]); }} /></Field>
            <div className="flex flex-wrap items-center gap-3">
              <Segmented size="md" label="Direction" value={d.direction as "long" | "short"} onChange={(v) => set("direction", v)}
                options={[{ value: "long", label: "Long" }, { value: "short", label: "Short" }]} />
              <Segmented size="md" label="Status" value={d.status as "planned" | "open" | "closed"} onChange={(v) => set("status", v)}
                options={[{ value: "planned", label: "Planned" }, { value: "open", label: "Open" }, { value: "closed", label: "Closed" }]} />
            </div>
            <Field label="Setup" hint="Your name for the pattern, for example Breakout, PEAD, Pullback to 20 EMA.">
              <Input list="journal-setups" value={d.setup} maxLength={200} onChange={(e) => set("setup", e.target.value)} aria-label="Setup" />
              <datalist id="journal-setups">{setups.map((s) => <option key={s} value={s} />)}</datalist>
            </Field>
            <Field label="Thesis"><Textarea rows={4} value={d.thesis} onChange={(e) => set("thesis", e.target.value)} aria-label="Thesis" /></Field>
            <div className="grid grid-cols-3 gap-2">
              <Field label="Entry date"><Input type="date" value={d.entry_date} onChange={(e) => set("entry_date", e.target.value)} aria-label="Entry date" /></Field>
              <Field label="Entry price"><Input inputMode="decimal" value={d.entry_price} onChange={(e) => set("entry_price", e.target.value)} aria-label="Entry price" /></Field>
              <Field label="Quantity"><Input inputMode="decimal" value={d.quantity} onChange={(e) => set("quantity", e.target.value)} aria-label="Quantity" /></Field>
              <Field label="Stop"><Input inputMode="decimal" value={d.stop} onChange={(e) => set("stop", e.target.value)} aria-label="Stop" /></Field>
              <Field label="Target"><Input inputMode="decimal" value={d.target} onChange={(e) => set("target", e.target.value)} aria-label="Target" /></Field>
              <Field label="Fees (₹)"><Input inputMode="decimal" value={d.fees} onChange={(e) => set("fees", e.target.value)} aria-label="Fees" /></Field>
            </div>
            <div className="text-[12px] text-muted">
              Risk per share {isNum(risk) && risk > 0 ? fmtNumber(risk, 2) : "—"}
              {isNum(risk) && risk > 0 && isNum(qty) ? ` · risk ₹${fmtNumber(risk * qty, 0)}` : ""}
              {isNum(risk) && risk > 0 && isNum(reward) ? ` · reward : risk ${fmtNumber(reward / risk, 2)}` : ""}
              {isNum(risk) && risk <= 0 ? <span className="text-warn"> · the stop is on the wrong side of the entry</span> : null}
            </div>
          </div>
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <Field label="Exit date"><Input type="date" value={d.exit_date} onChange={(e) => set("exit_date", e.target.value)} aria-label="Exit date" /></Field>
              <Field label="Exit price"><Input inputMode="decimal" value={d.exit_price} onChange={(e) => set("exit_price", e.target.value)} aria-label="Exit price" /></Field>
            </div>
            <Field label="Exit reason"><Input value={d.exit_reason} maxLength={200} onChange={(e) => set("exit_reason", e.target.value)} aria-label="Exit reason" placeholder="Target hit, stop hit, thesis broken, time stop…" /></Field>
            <Field label="Review" hint="What went right or wrong, and what to repeat or avoid."><Textarea rows={4} value={d.review} onChange={(e) => set("review", e.target.value)} aria-label="Review" /></Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label="How well I followed the plan">
                <Select value={d.grade} onChange={(e) => set("grade", e.target.value)} aria-label="Grade" className="w-full">
                  <option value="">Not graded</option>{["A", "B", "C", "D", "F"].map((g) => <option key={g} value={g}>{g}</option>)}
                </Select>
              </Field>
              <Field label="Tags" hint="Comma-separated"><Input value={d.tags} onChange={(e) => set("tags", e.target.value)} aria-label="Tags" /></Field>
            </div>
            <Field label="Chart screenshot">
              <div className="space-y-1.5">
                {entry?.screenshot ? <Screenshot id={entry.id} version={entry.updated_at} className="max-h-40 rounded-md border border-line" /> : null}
                <div className="flex gap-2">
                  <label className="inline-flex h-7 cursor-pointer items-center gap-1.5 rounded-md border border-line-strong bg-surface px-2.5 text-[12px] text-ink hover:bg-surface-2">
                    <ImagePlus className="size-3.5" /> {entry?.screenshot ? "Replace" : "Add"} image
                    <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" className="sr-only" aria-label="Screenshot"
                      onChange={(e) => { const f = e.target.files?.[0]; if (f) shot.mutate(f); e.target.value = ""; }} />
                  </label>
                  {entry?.screenshot ? <Button type="button" variant="danger" onClick={() => unshot.mutate()}><Trash2 /> Remove</Button> : null}
                </div>
              </div>
            </Field>
          </div>
          {error ? <div className="rounded-md bg-down-soft px-2.5 py-1.5 text-[12px] text-down md:col-span-2" role="alert">{error}</div> : null}
          <div className="flex justify-end gap-2 md:col-span-2">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={save.isPending}>Save</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
