import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import { QueryEditor } from "@/components/QueryEditor";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ApiError, del, post } from "@/lib/api";
import type { CustomRatio, QueryErrorDetail, ScreenerField } from "@/lib/types";

function asQueryError(error: unknown): { detail: QueryErrorDetail | null; message: string | null } {
  if (error instanceof ApiError) {
    const d = error.detail;
    if (d && typeof d === "object" && "message" in d) return { detail: d as QueryErrorDetail, message: null };
    return { detail: null, message: error.message };
  }
  return { detail: null, message: error instanceof Error ? error.message : null };
}

/** My own reusable formulas (for example "Market Cap / Sales"), usable in queries and as columns. */
export function CustomRatiosDialog({ open, onOpenChange, fields, customRatios }: {
  open: boolean; onOpenChange: (v: boolean) => void; fields: ScreenerField[]; customRatios: CustomRatio[];
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [expression, setExpression] = useState("");
  const [description, setDescription] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["screener-fields"] });
  const save = useMutation({
    mutationFn: () => post("/api/custom-ratios", { name: name.trim(), expression: expression.trim(), description: description.trim() || null }),
    onSuccess: () => {
      setName("");
      setExpression("");
      setDescription("");
      refresh();
    },
  });
  const remove = useMutation({ mutationFn: (id: number) => del(`/api/custom-ratios/${id}`), onSuccess: refresh });
  const failure = save.error ? asQueryError(save.error) : null;
  const nameOk = /^[A-Za-z][A-Za-z0-9 _%/&.\-]*$/.test(name.trim()) && name.trim().length >= 2;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        wide
        title="My ratios"
        description="Save a formula once and use it by name in any screen, or show it as a column. Formulas use the same fields and + − * / as the query box."
      >
        <div className="grid gap-4 md:grid-cols-[1fr_1.1fr]">
          <div>
            <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-faint">Saved ({customRatios.length})</div>
            {customRatios.length === 0 ? (
              <div className="rounded-lg border border-dashed border-line-strong px-3 py-6 text-center text-[12.5px] text-muted">
                No ratios of your own yet. Try <span className="num text-ink">Market Cap / Sales</span> or <span className="num text-ink">CFO - Profit after tax</span>.
              </div>
            ) : (
              <ul className="space-y-1.5">
                {customRatios.map((c) => (
                  <li key={c.id} className="flex items-start gap-2 rounded-lg border border-line px-2.5 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="text-[12.5px] font-semibold text-ink">{c.name}</div>
                      <div className="num break-words text-[12px] text-muted">{c.expression}</div>
                      {c.description ? <div className="mt-0.5 text-[11.5px] text-faint">{c.description}</div> : null}
                    </div>
                    <Button variant="ghost" size="icon" aria-label={`Delete ${c.name}`} title="Delete this ratio" onClick={() => remove.mutate(c.id)} disabled={remove.isPending}>
                      <Trash2 />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <form
            className="space-y-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (nameOk && expression.trim()) save.mutate();
            }}
          >
            <div className="text-[11px] font-semibold uppercase tracking-wide text-faint">New ratio</div>
            <label className="block text-[12px] text-muted">
              Name
              <Input value={name} onChange={(e) => { setName(e.target.value); save.reset(); }} placeholder="e.g. Mcap to sales" className="mt-1" maxLength={60} />
            </label>
            {name && !nameOk ? <div className="text-[11.5px] text-warn">Start with a letter; use letters, digits, spaces and % / &amp; . - only.</div> : null}
            <div className="text-[12px] text-muted">
              Formula
              <div className="mt-1">
                <QueryEditor
                  value={expression}
                  onChange={(v) => { setExpression(v); save.reset(); }}
                  fields={fields}
                  customRatios={customRatios}
                  validate={false}
                  rows={2}
                  error={failure?.detail ?? null}
                  placeholder="Market Cap / Sales"
                  ariaLabel="Ratio formula"
                />
              </div>
            </div>
            <label className="block text-[12px] text-muted">
              What it means (optional)
              <Input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="One sentence for the tooltip" className="mt-1" maxLength={200} />
            </label>
            {failure?.message ? <div className="rounded bg-down-soft px-2 py-1.5 text-[12px] text-down">{failure.message}</div> : null}
            <div className="flex items-center justify-between pt-1">
              <span className="text-[11.5px] text-faint">The formula must give a number (no &gt; or &lt;).</span>
              <Button type="submit" variant="primary" disabled={!nameOk || !expression.trim() || save.isPending}>{save.isPending ? "Checking…" : "Save ratio"}</Button>
            </div>
          </form>
        </div>
      </DialogContent>
    </Dialog>
  );
}
