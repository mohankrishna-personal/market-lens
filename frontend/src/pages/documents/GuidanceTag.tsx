import { cn } from "@/lib/utils";
import { CHANGES } from "./gridLogic";
import type { GridChange } from "./types";

export const MARK = Object.fromEntries(CHANGES.map((c) => [c.key, c])) as Record<GridChange, (typeof CHANGES)[number]>;
const TAG: Record<GridChange, string> = {
  raised: "bg-up-soft text-up", lowered: "bg-down-soft text-down", maintained: "bg-surface-3 text-muted", new: "bg-info-soft text-accent",
};

/** Raised, lowered, maintained or new: a mark and a word, so it never relies on colour alone. */
export function ChangeTag({ change }: { change: GridChange }) {
  return <span className={cn("inline-flex shrink-0 items-center gap-0.5 rounded px-1 py-px text-[9.5px] font-semibold uppercase tracking-wide", TAG[change])}>{MARK[change].mark} {MARK[change].label}</span>;
}
