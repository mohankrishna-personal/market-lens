import type { ReactNode } from "react";
import { unitLabel } from "@/components/QueryEditor";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import type { CustomRatio, Formula, ScreenerField } from "@/lib/types";

/** Header tooltip for a column: what the number means, its formula and its unit. */
export function FieldTip({ field, formulas }: { field: ScreenerField; formulas: Record<string, Formula> }) {
  const f = field.formula_id ? formulas[field.formula_id] : undefined;
  return (
    <div className="space-y-1">
      <div className="font-semibold">{field.name}</div>
      <div className="text-muted">{field.description}</div>
      {f ? (
        <div>
          <span className="text-faint">Formula: </span>
          {f.formula}
        </div>
      ) : null}
      {f?.notes ? <div className="text-faint">{f.notes}</div> : null}
      <div className="text-faint">Unit: {unitLabel(field.unit)} · click to sort</div>
    </div>
  );
}

export function RatioTip({ ratio }: { ratio: CustomRatio }) {
  return (
    <div className="space-y-1">
      <div className="font-semibold">{ratio.name}</div>
      {ratio.description ? <div className="text-muted">{ratio.description}</div> : null}
      <div>
        <span className="text-faint">My formula: </span>
        <span className="num">{ratio.expression}</span>
      </div>
    </div>
  );
}

/** Columns whose sign matters (shown with a + / − and coloured). */
export function isSignedField(field: ScreenerField): boolean {
  if (field.unit !== "pct") return false;
  return field.category === "Growth" || field.key.startsWith("return_") || field.key === "change_pct" || field.key === "from_52w_high";
}

export function groupByCategory(fields: ScreenerField[]): [string, ScreenerField[]][] {
  const map = new Map<string, ScreenerField[]>();
  for (const f of fields) {
    const list = map.get(f.category) ?? [];
    list.push(f);
    map.set(f.category, list);
  }
  return [...map.entries()];
}

export function ConfirmDialog({ open, onOpenChange, title, children, confirmLabel, onConfirm, busy }: {
  open: boolean; onOpenChange: (v: boolean) => void; title: string; children?: ReactNode; confirmLabel: string; onConfirm: () => void; busy?: boolean;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={title}>
        <div className="text-[12.5px] leading-relaxed text-muted">{children}</div>
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button variant="danger" onClick={onConfirm} disabled={busy} autoFocus>{confirmLabel}</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** A stated plan for a feature that belongs to a later phase: text only, never a control that pretends to work. */
export function LaterNote({ label, phase, children }: { label: string; phase: number; children: ReactNode }) {
  return (
    <div className="flex items-start gap-2 text-[11.5px] leading-snug">
      <span className="mt-px shrink-0 rounded bg-surface-3 px-1 text-[9.5px] font-semibold text-faint">P{phase}</span>
      <span className="text-muted">
        <span className="font-medium text-ink">{label}.</span> {children}
      </span>
    </div>
  );
}
