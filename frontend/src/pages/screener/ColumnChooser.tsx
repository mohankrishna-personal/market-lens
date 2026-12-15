import { Columns3, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import { unitLabel } from "@/components/QueryEditor";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { CustomRatio, ScreenerField } from "@/lib/types";
import { cn } from "@/lib/utils";
import { groupByCategory } from "./shared";

/** Pick which columns a table shows, grouped by category, with a filter box. */
export function ColumnChooser({ fields, selected, onChange, defaults, customRatios, selectedCustom, onCustomChange, label = "Columns" }: {
  fields: ScreenerField[];
  selected: string[];
  onChange: (keys: string[]) => void;
  defaults: string[];
  customRatios?: CustomRatio[];
  selectedCustom?: string[];
  onCustomChange?: (names: string[]) => void;
  label?: string;
}) {
  const [filter, setFilter] = useState("");
  const groups = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const usable = fields.filter((x) => x.key !== "symbol" && x.key !== "name");
    return groupByCategory(f ? usable.filter((x) => `${x.name} ${x.aliases.join(" ")} ${x.category}`.toLowerCase().includes(f)) : usable);
  }, [fields, filter]);
  const chosen = new Set(selected);
  const toggle = (key: string) => onChange(chosen.has(key) ? selected.filter((k) => k !== key) : [...selected, key]);
  const customChosen = new Set(selectedCustom ?? []);
  const count = selected.length + (selectedCustom?.length ?? 0);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button title="Choose the columns shown">
          <Columns3 /> {label} <span className="num text-faint">{count}</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[360px] p-0">
        <div className="flex items-center gap-2 border-b border-line p-2">
          <Input autoFocus value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a column…" className="h-7" />
          <Button variant="ghost" size="icon" title="Back to the default columns" aria-label="Reset columns"
            onClick={() => {
              onChange(defaults);
              onCustomChange?.([]);
            }}>
            <RotateCcw />
          </Button>
        </div>
        <div className="max-h-[380px] overflow-auto p-2">
          {customRatios?.length && onCustomChange ? (
            <div className="mb-2">
              <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint">My ratios</div>
              {customRatios.filter((c) => !filter || c.name.toLowerCase().includes(filter.trim().toLowerCase())).map((c) => (
                <label key={c.id} className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-[12.5px] hover:bg-surface-2">
                  <input
                    type="checkbox"
                    className="accent-[var(--accent)]"
                    checked={customChosen.has(c.name)}
                    onChange={() => onCustomChange(customChosen.has(c.name) ? (selectedCustom ?? []).filter((n) => n !== c.name) : [...(selectedCustom ?? []), c.name])}
                  />
                  <span className="text-ink">{c.name}</span>
                  <span className="num ml-auto max-w-[150px] truncate text-[11px] text-faint">{c.expression}</span>
                </label>
              ))}
            </div>
          ) : null}
          {groups.map(([category, list]) => (
            <div key={category} className="mb-2">
              <div className="mb-1 text-[10.5px] font-semibold uppercase tracking-wide text-faint">{category}</div>
              {list.map((f) => (
                <label
                  key={f.key}
                  title={f.available ? f.description : f.note}
                  className={cn("flex items-center gap-2 rounded px-1.5 py-1 text-[12.5px]", f.available ? "cursor-pointer hover:bg-surface-2" : "cursor-not-allowed opacity-50")}
                >
                  <input type="checkbox" className="accent-[var(--accent)]" disabled={!f.available} checked={chosen.has(f.key)} onChange={() => toggle(f.key)} />
                  <span className="text-ink">{f.name}</span>
                  <span className="ml-auto text-[10.5px] text-faint">{f.available ? unitLabel(f.unit) : "later"}</span>
                </label>
              ))}
            </div>
          ))}
          {!groups.length ? <div className="py-6 text-center text-[12px] text-muted">No column matches “{filter}”.</div> : null}
        </div>
        <div className="border-t border-line bg-surface-2 px-2.5 py-1.5 text-[11px] text-faint">
          Symbol and name are always shown. Columns appear in the order you tick them.
        </div>
      </PopoverContent>
    </Popover>
  );
}
