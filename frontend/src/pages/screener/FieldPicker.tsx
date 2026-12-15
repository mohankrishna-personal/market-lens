import { ChevronDown } from "lucide-react";
import { useMemo, useState } from "react";
import { unitLabel } from "@/components/QueryEditor";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { CustomRatio, ScreenerField } from "@/lib/types";
import { cn } from "@/lib/utils";
import { groupByCategory } from "./shared";

/** Searchable field dropdown used by the visual builder. `value` is a field name or a custom-ratio name. */
export function FieldPicker({ fields, customRatios, value, onChange, numericOnly, placeholder = "Choose a field", className }: {
  fields: ScreenerField[];
  customRatios: CustomRatio[];
  value: string;
  onChange: (name: string) => void;
  numericOnly?: boolean;
  placeholder?: string;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const groups = useMemo(() => {
    const f = filter.trim().toLowerCase();
    const usable = fields.filter((x) => x.available && (!numericOnly || x.kind === "number"));
    return groupByCategory(f ? usable.filter((x) => `${x.name} ${x.aliases.join(" ")}`.toLowerCase().includes(f)) : usable);
  }, [fields, filter, numericOnly]);
  const mine = customRatios.filter((c) => !filter || c.name.toLowerCase().includes(filter.trim().toLowerCase()));
  const pick = (name: string) => {
    onChange(name);
    setOpen(false);
    setFilter("");
  };
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className={cn(
            "flex h-7 min-w-[150px] items-center justify-between gap-1.5 rounded-md border border-line-strong bg-surface px-2 text-left text-[12.5px] hover:border-accent",
            value ? "text-ink" : "text-faint", className,
          )}
        >
          <span className="truncate">{value || placeholder}</span>
          <ChevronDown className="size-3.5 shrink-0 text-faint" />
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-[300px] p-0">
        <div className="border-b border-line p-2">
          <Input autoFocus value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a field…" className="h-7" />
        </div>
        <div className="max-h-[300px] overflow-auto p-1.5">
          {mine.length ? (
            <div className="mb-1.5">
              <div className="px-1.5 pb-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-faint">My ratios</div>
              {mine.map((c) => (
                <button key={c.id} type="button" onClick={() => pick(c.name)} className="flex w-full items-center rounded px-1.5 py-1 text-left text-[12.5px] text-ink hover:bg-surface-2">
                  {c.name}
                </button>
              ))}
            </div>
          ) : null}
          {groups.map(([category, list]) => (
            <div key={category} className="mb-1.5">
              <div className="px-1.5 pb-0.5 text-[10.5px] font-semibold uppercase tracking-wide text-faint">{category}</div>
              {list.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  title={f.description}
                  onClick={() => pick(f.name)}
                  className={cn("flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-[12.5px] hover:bg-surface-2", f.name === value ? "bg-accent-soft text-accent" : "text-ink")}
                >
                  <span className="truncate">{f.name}</span>
                  <span className="ml-auto shrink-0 text-[10.5px] text-faint">{unitLabel(f.unit)}</span>
                </button>
              ))}
            </div>
          ))}
          {!groups.length && !mine.length ? <div className="py-5 text-center text-[12px] text-muted">No field matches.</div> : null}
        </div>
      </PopoverContent>
    </Popover>
  );
}
