import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { ErrorState } from "@/components/States";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Preset } from "@/lib/types";
import { cn } from "@/lib/utils";

export function usePresets() {
  return useQuery({ queryKey: ["screener-presets"], queryFn: () => api<{ presets: Preset[] }>("/api/screener/presets"), staleTime: Infinity });
}

/** Built-in screens grouped by style. Each is plain query text that can be opened and edited. */
export function PresetsPanel({ activeId, onOpen }: { activeId: string | null; onOpen: (p: Preset) => void }) {
  const presets = usePresets();
  const groups = useMemo(() => {
    const map = new Map<string, Preset[]>();
    for (const p of presets.data?.presets ?? []) {
      const list = map.get(p.category) ?? [];
      list.push(p);
      map.set(p.category, list);
    }
    return [...map.entries()];
  }, [presets.data]);
  if (presets.isLoading) return <SkeletonRows rows={10} />;
  if (presets.error) return <ErrorState error={presets.error} retry={() => presets.refetch()} />;
  return (
    <div className="p-1.5">
      {groups.map(([category, list]) => (
        <div key={category} className="mb-2">
          <div className="px-2 pb-0.5 pt-1 text-[10.5px] font-semibold uppercase tracking-wider text-faint">{category}</div>
          {list.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => onOpen(p)}
              title={p.query}
              className={cn("block w-full rounded-md px-2 py-1.5 text-left", p.id === activeId ? "bg-accent-soft" : "hover:bg-surface-2")}
            >
              <div className={cn("text-[12.5px] font-medium", p.id === activeId ? "text-accent" : "text-ink")}>{p.name}</div>
              <div className="line-clamp-2 text-[11px] leading-snug text-faint">{p.description}</div>
            </button>
          ))}
        </div>
      ))}
      <div className="px-2 pb-2 pt-1 text-[11px] leading-snug text-faint">
        Multi-year conditions use 3-year look-backs so they work with the history loaded so far. Edit any preset and save it as your own.
      </div>
    </div>
  );
}
