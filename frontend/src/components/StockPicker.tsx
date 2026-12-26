import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, qs } from "@/lib/api";
import { fmtCrore } from "@/lib/format";
import type { SearchResult, SecurityHit } from "@/lib/types";
import { cn } from "@/lib/utils";

/** Type a name, symbol or ISIN; ↑ ↓ and Enter open that stock. */
export function StockPicker({ onPick, autoFocus }: { onPick: (hit: SecurityHit) => void; autoFocus?: boolean }) {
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
  const { data, isError } = useQuery({
    queryKey: ["search", query],
    queryFn: () => api<SearchResult>(`/api/search${qs({ q: query })}`),
    enabled: query.length > 0,
    placeholderData: (prev) => prev,
  });
  const hits = query ? (data?.securities ?? []).slice(0, 8) : [];
  useEffect(() => setActive(0), [query]);
  const pick = (hit: SecurityHit | undefined) => {
    if (!hit) return;
    onPick(hit);
    setText("");
    setQuery("");
    setOpen(false);
  };
  return (
    <div ref={box} className="relative w-[300px] max-w-full">
      <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-faint" />
      <input
        value={text}
        autoFocus={autoFocus}
        onChange={(e) => { setText(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setOpen(true); setActive((i) => Math.min(hits.length - 1, i + 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(0, i - 1)); }
          else if (e.key === "Enter") { e.preventDefault(); pick(hits[active]); }
          else if (e.key === "Escape") setOpen(false);
        }}
        role="combobox"
        aria-expanded={open && hits.length > 0}
        aria-controls="stock-picker-results"
        aria-label="Choose a stock"
        placeholder="Stock name, symbol or ISIN"
        className="h-8 w-full rounded-md border border-line-strong bg-surface pl-7 pr-2 text-[12.5px] text-ink placeholder:text-faint focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/25"
      />
      {open && query ? (
        <div id="stock-picker-results" role="listbox" className="fade-in absolute right-0 top-full z-40 mt-1 w-[min(420px,90vw)] overflow-hidden rounded-lg border border-line-strong bg-surface shadow-pop">
          {hits.length === 0 ? (
            <div className="px-3 py-3 text-[12px] text-muted">{isError ? "Search is not available right now." : "No company matches."}</div>
          ) : hits.map((h, i) => (
            <button key={h.isin} type="button" role="option" aria-selected={i === active} onMouseEnter={() => setActive(i)} onClick={() => pick(h)}
              className={cn("flex w-full items-center justify-between gap-3 px-3 py-1.5 text-left text-[12.5px]", i === active ? "bg-accent-soft" : "hover:bg-surface-2")}>
              <span className="min-w-0">
                <span className="font-semibold text-ink">{h.symbol}</span>
                <span className="ml-2 truncate text-muted">{h.name}</span>
              </span>
              <span className="num shrink-0 text-[11.5px] text-faint">{h.market_cap ? fmtCrore(h.market_cap) : h.exchange}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
