import { FolderPlus, Plus, Trash2 } from "lucide-react";
import { useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import type { CustomRatio, ScreenerField } from "@/lib/types";
import { cn } from "@/lib/utils";
import { FieldPicker } from "./FieldPicker";

export interface Rule {
  kind: "rule";
  id: string;
  field: string;                 // display name of a field or custom ratio
  op: string;
  rhs: "value" | "field";
  value: string;
  rhsField: string;
}
export interface Group {
  kind: "group";
  id: string;
  join: "AND" | "OR";
  not: boolean;
  items: (Rule | Group)[];
}

let counter = 0;
const uid = () => `n${Date.now().toString(36)}${(counter++).toString(36)}`;
export const newRule = (): Rule => ({ kind: "rule", id: uid(), field: "", op: ">", rhs: "value", value: "", rhsField: "" });
export const newGroup = (join: "AND" | "OR" = "AND"): Group => ({ kind: "group", id: uid(), join, not: false, items: [newRule()] });

/** Slider range for each kind of number. The number box accepts anything; the slider is a convenience. */
const RANGES: Record<string, { min: number; max: number; step: number }> = {
  pct: { min: -50, max: 100, step: 1 },
  x: { min: 0, max: 50, step: 0.1 },
  INR_CR: { min: 0, max: 100000, step: 100 },
  INR: { min: 0, max: 10000, step: 10 },
  days: { min: 0, max: 365, step: 1 },
  score: { min: 0, max: 100, step: 1 },
  count: { min: 0, max: 10000000, step: 10000 },
  flag: { min: 0, max: 1, step: 1 },
};

function ruleText(rule: Rule, byName: Record<string, ScreenerField>): string | null {
  if (!rule.field) return null;
  const field = byName[rule.field.toLowerCase()];
  if (rule.rhs === "field") return rule.rhsField ? `${rule.field} ${rule.op} ${rule.rhsField}` : null;
  const v = rule.value.trim();
  if (!v) return null;
  if (field?.kind === "text") return `${rule.field} ${rule.op === "!=" ? "!=" : "="} '${v.replace(/'/g, "")}'`;
  if (!Number.isFinite(Number(v))) return null;
  return `${rule.field} ${rule.op} ${v}`;
}

/** Builder tree -> query text. Incomplete conditions are left out. */
export function toQuery(group: Group, fields: ScreenerField[], top = true): string {
  const byName = Object.fromEntries(fields.map((f) => [f.name.toLowerCase(), f]));
  const parts: string[] = [];
  for (const item of group.items) {
    const text = item.kind === "rule" ? ruleText(item, byName) : toQuery(item, fields, false);
    if (text) parts.push(text);
  }
  if (!parts.length) return "";
  const joined = parts.join(` ${group.join} `);
  if (group.not) return `NOT (${joined})`;
  return top || parts.length === 1 ? joined : `(${joined})`;
}

function update(group: Group, id: string, fn: (node: Rule | Group) => Rule | Group | null): Group {
  const items: (Rule | Group)[] = [];
  for (const item of group.items) {
    if (item.id === id) {
      const next = fn(item);
      if (next) items.push(next);
    } else items.push(item.kind === "group" ? update(item, id, fn) : item);
  }
  return { ...group, items };
}

function RuleRow({ rule, fields, customRatios, onChange, onRemove }: {
  rule: Rule; fields: ScreenerField[]; customRatios: CustomRatio[]; onChange: (r: Rule) => void; onRemove: () => void;
}) {
  const field = fields.find((f) => f.name === rule.field);
  const isText = field?.kind === "text";
  const range = RANGES[field?.unit ?? "x"] ?? RANGES.x;
  const numeric = Number(rule.value);
  const ops = isText ? ["=", "!="] : [">", ">=", "<", "<=", "=", "!="];
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <FieldPicker
        fields={fields}
        customRatios={customRatios}
        value={rule.field}
        onChange={(name) => {
          const next = fields.find((f) => f.name === name);
          onChange({ ...rule, field: name, op: next?.kind === "text" ? "=" : rule.op === "!=" || rule.op === "=" ? rule.op : rule.op, rhs: next?.kind === "text" ? "value" : rule.rhs });
        }}
        className="w-[200px]"
      />
      <Select aria-label="Comparison" value={ops.includes(rule.op) ? rule.op : ops[0]} onChange={(e) => onChange({ ...rule, op: e.target.value })} className="num h-7 w-[58px] px-1.5">
        {ops.map((o) => <option key={o} value={o}>{o}</option>)}
      </Select>
      {isText ? null : (
        <Segmented
          label="Compare with"
          value={rule.rhs}
          onChange={(v) => onChange({ ...rule, rhs: v })}
          options={[{ value: "value", label: "Number" }, { value: "field", label: "Field", title: "Compare with another field" }]}
        />
      )}
      {rule.rhs === "field" && !isText ? (
        <FieldPicker fields={fields} customRatios={customRatios} numericOnly value={rule.rhsField} onChange={(name) => onChange({ ...rule, rhsField: name })} className="w-[200px]" placeholder="Other field" />
      ) : (
        <>
          <Input
            aria-label="Value"
            value={rule.value}
            onChange={(e) => onChange({ ...rule, value: e.target.value })}
            inputMode={isText ? "text" : "decimal"}
            placeholder={isText ? "text, e.g. Energy" : "value"}
            className={cn("num h-7", isText ? "w-[200px]" : "w-[96px] text-right")}
          />
          {isText ? null : (
            <input
              type="range"
              aria-label="Value slider"
              min={range.min}
              max={range.max}
              step={range.step}
              value={Number.isFinite(numeric) && rule.value !== "" ? Math.min(range.max, Math.max(range.min, numeric)) : range.min}
              onChange={(e) => onChange({ ...rule, value: e.target.value })}
              className="h-1 w-[130px] cursor-pointer accent-[var(--accent)]"
            />
          )}
          {field && !isText ? <span className="text-[10.5px] text-faint">{field.unit === "pct" ? "%" : field.unit === "INR_CR" ? "Rs cr" : field.unit === "INR" ? "Rs" : field.unit === "days" ? "days" : ""}</span> : null}
        </>
      )}
      <Button variant="ghost" size="icon" onClick={onRemove} aria-label="Remove condition" title="Remove condition"><Trash2 /></Button>
    </div>
  );
}

function GroupBox({ group, root, fields, customRatios, onRoot, isRoot }: {
  group: Group; root: Group; fields: ScreenerField[]; customRatios: CustomRatio[]; onRoot: (g: Group) => void; isRoot: boolean;
}) {
  const patch = (next: Group) => onRoot(isRoot ? next : update(root, group.id, () => next));
  return (
    <div className={cn("rounded-lg border border-line p-2", isRoot ? "bg-surface" : "bg-surface-2")}>
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <Segmented
          label="Join conditions with"
          value={group.join}
          onChange={(v) => patch({ ...group, join: v })}
          options={[{ value: "AND", label: "ALL of (AND)" }, { value: "OR", label: "ANY of (OR)" }]}
        />
        <label className="flex items-center gap-1.5 text-[11.5px] text-muted" title="Match companies for which this group is NOT true">
          <Switch checked={group.not} onCheckedChange={(v) => patch({ ...group, not: v })} label="Negate this group" /> NOT
        </label>
        <div className="ml-auto flex items-center gap-1">
          <Button variant="ghost" onClick={() => patch({ ...group, items: [...group.items, newRule()] })}><Plus /> Condition</Button>
          <Button variant="ghost" onClick={() => patch({ ...group, items: [...group.items, newGroup(group.join === "AND" ? "OR" : "AND")] })}><FolderPlus /> Group</Button>
          {isRoot ? null : (
            <Button variant="ghost" size="icon" aria-label="Remove group" title="Remove group" onClick={() => onRoot(update(root, group.id, () => null))}><Trash2 /></Button>
          )}
        </div>
      </div>
      <div className="space-y-1.5 border-l-2 border-line-strong pl-2.5">
        {group.items.map((item) =>
          item.kind === "rule" ? (
            <RuleRow
              key={item.id}
              rule={item}
              fields={fields}
              customRatios={customRatios}
              onChange={(r) => onRoot(update(root, item.id, () => r))}
              onRemove={() => onRoot(update(root, item.id, () => null))}
            />
          ) : (
            <GroupBox key={item.id} group={item} root={root} fields={fields} customRatios={customRatios} onRoot={onRoot} isRoot={false} />
          ),
        )}
        {!group.items.length ? <div className="py-1 text-[12px] text-faint">Empty group. Add a condition.</div> : null}
      </div>
    </div>
  );
}

/** Build a screen without typing: nested AND / OR groups that write the query text for you. */
export function VisualBuilder({ tree, onChange, fields, customRatios }: {
  tree: Group; onChange: (g: Group) => void; fields: ScreenerField[]; customRatios: CustomRatio[];
}) {
  const usable = useMemo(() => fields.filter((f) => f.available), [fields]);
  const text = toQuery(tree, fields);
  return (
    <div className="space-y-2">
      <GroupBox group={tree} root={tree} fields={usable} customRatios={customRatios} onRoot={onChange} isRoot />
      <div className="rounded-md border border-dashed border-line-strong bg-surface-2 px-2.5 py-1.5">
        <div className="text-[10.5px] font-semibold uppercase tracking-wide text-faint">Query this builds</div>
        <div className="num mt-0.5 whitespace-pre-wrap break-words text-[12.5px] text-ink">
          {text || <span className="text-faint">Pick a field and a value to start. Unfinished conditions are left out.</span>}
        </div>
      </div>
    </div>
  );
}
