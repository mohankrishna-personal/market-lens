import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { api, qs } from "@/lib/api";
import { fmtCrore } from "@/lib/format";
import type { SearchResult, SecurityHit } from "@/lib/types";
import { cn } from "@/lib/utils";

/**
 * Search box that adds a company to the comparison: type a name, symbol or ISIN, then ↑ ↓ and
 * Enter (or click). Companies already in the comparison are listed but cannot be added twice.
 */
export function AddCompany({ onPick, taken, disabled, autoFocus, placeholder, className }: {
  onPick: (hit: SecurityHit) => void; taken: ReadonlySet<string>; disabled?: boolean; autoFocus?: boolean; placeholder?: string; className?: string;
}) {
  const listId = useId();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const t = setTimeout(() => setQuery(text.trim()), 140);
    return () => clearTimeout(t);
  }, [text]);
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);
  const { data, isFetching, isError } = useQuery({
    queryKey: ["search", query],
    queryFn: () => api<SearchResult>(`/api/search${qs({ q: query })}`),
    enabled: query.length > 0,
    placeholderData: (prev) => prev,
  });
  const hits = query ? (data?.securities ?? []).slice(0, 8) : [];
  useEffect(() => setActive(0), [query]);
  const pick = (hit: SecurityHit | undefined) => {
    if (!hit || taken.has(hit.isin)) return;
    onPick(hit);
    setText("");
    setQuery("");
    setOpen(false);
  };
  const showList = open && query.length > 0;
  return (
    <div ref={box} className={cn("relative w-[380px] max-w-full", className)}>
      <Plus className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-faint" aria-hidden />
      <input
        value={text}
        autoFocus={autoFocus}
        disabled={disabled}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((i) => Math.min(hits.length - 1, i + 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((i) => Math.max(0, i - 1));
          } else if (e.key === "Enter") {
            e.preventDefault();
            pick(hits[active]);
          } else if (e.key === "Escape") {
            setOpen(false);
          }
        }}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={showList && hits.length > 0}
        aria-controls={listId}
        aria-activedescendant={showList && hits[active] ? `${listId}-${active}` : undefined}
        aria-label="Add a company to the comparison"
        placeholder={placeholder ?? "Add a company: name, symbol or ISIN"}
        className="h-8 w-full rounded-md border border-line-strong bg-surface pl-7 pr-2 text-[12.5px] text-ink placeholder:text-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25 disabled:opacity-50"
      />
      {showList ? (
        <div id={listId} role="listbox" aria-label="Matching companies" className="fade-in absolute inset-x-0 top-full z-40 mt-1 overflow-hidden rounded-lg border border-line-strong bg-surface shadow-pop">
          {hits.length === 0 ? (
            <div className="px-3 py-3 text-[12px] text-muted">
              {isFetching ? "Searching…" : isError ? "The search did not answer. Try again in a moment." : `Nothing matches “${query}”. Try a symbol such as RELIANCE.`}
            </div>
          ) : (
            hits.map((h, i) => {
              const already = taken.has(h.isin);
              return (
                <button
                  key={h.isin}
                  id={`${listId}-${i}`}
                  type="button"
                  role="option"
                  aria-selected={i === active}
                  aria-disabled={already || undefined}
                  tabIndex={-1}
                  onMouseEnter={() => setActive(i)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    pick(h);
                  }}
                  className={cn("flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-[12.5px]", i === active && "bg-accent-soft", already && "cursor-not-allowed")}
                >
                  <span className={cn("w-24 shrink-0 truncate font-semibold", already ? "text-faint" : "text-ink")}>{h.symbol}</span>
                  <span className={cn("min-w-0 flex-1 truncate", already ? "text-faint" : "text-muted")}>{h.name}</span>
                  <span className={cn("shrink-0 text-[11.5px] text-faint", !already && "num")}>
                    {already ? "already compared" : h.market_cap ? fmtCrore(h.market_cap) : h.exchange}
                  </span>
                </button>
              );
            })
          )}
        </div>
      ) : null}
    </div>
  );
}
