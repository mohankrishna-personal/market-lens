import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { Command } from "cmdk";
import { Building2, CornerDownLeft, FileText, Moon, Search, SlidersHorizontal, Sun } from "lucide-react";
import { useEffect, useState } from "react";
import { api, qs } from "@/lib/api";
import { fmtCrore } from "@/lib/format";
import { NAV } from "@/lib/nav";
import { useSettings } from "@/lib/settings";
import { useTabs } from "@/lib/tabs";
import type { SearchResult } from "@/lib/types";

const item = "flex cursor-default items-center gap-2.5 rounded-md px-2.5 py-2 text-[13px] text-ink data-[selected=true]:bg-accent-soft";
const heading = "[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:py-1 [&_[cmdk-group-heading]]:text-[10.5px] [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-wide [&_[cmdk-group-heading]]:text-faint";

/** ⌘K: find stocks by name, symbol, ISIN or brand; jump to pages and screens. */
export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const navigate = useNavigate();
  const tabs = useTabs();
  const { settings, update, isDark } = useSettings();
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQuery(text.trim()), 110);
    return () => clearTimeout(t);
  }, [text]);
  useEffect(() => {
    if (!open) setText("");
  }, [open]);
  const { data, isFetching } = useQuery({
    queryKey: ["search", query],
    queryFn: () => api<SearchResult>(`/api/search${qs({ q: query })}`),
    enabled: open && query.length > 0,
    placeholderData: (prev) => prev,
  });
  const go = (fn: () => void) => {
    onOpenChange(false);
    fn();
  };
  const results = query ? data : undefined;
  // Results arrive after typing, so pick the first one explicitly: Enter then opens the best match.
  const [selected, setSelected] = useState("");
  const first = results?.securities[0]
    ? `sec-${results.securities[0].isin}`
    : results?.screens[0]
      ? `screen-${results.screens[0].kind}-${results.screens[0].id}`
      : "";
  useEffect(() => {
    if (first) setSelected(first);
  }, [first]);
  return (
    <Command.Dialog
      open={open}
      onOpenChange={onOpenChange}
      value={selected}
      onValueChange={setSelected}
      shouldFilter={false}
      label="Search Market Lens"
      overlayClassName="fixed inset-0 z-[90] bg-black/40 backdrop-blur-[1px]"
      contentClassName="fade-in fixed left-1/2 top-[14%] z-[91] w-[min(92vw,640px)] -translate-x-1/2 overflow-hidden rounded-xl border border-line-strong bg-surface shadow-pop"
    >
      <div className="flex items-center gap-2 border-b border-line px-3.5">
        <Search className="size-4 text-faint" />
        <Command.Input
          value={text}
          onValueChange={setText}
          placeholder="Search by company, symbol, ISIN or brand (try “Dove”), or type a page name"
          className="h-11 w-full bg-transparent text-[14px] text-ink placeholder:text-faint focus:outline-none"
        />
        {isFetching ? <span className="text-[11px] text-faint">searching…</span> : null}
      </div>
      <Command.List className="max-h-[420px] overflow-auto p-1.5">
        <Command.Empty className="px-3 py-6 text-center text-[12.5px] text-muted">
          {query ? `Nothing matches “${query}”. Try a symbol such as RELIANCE, an ISIN, or part of the company name.` : "Start typing to search."}
        </Command.Empty>
        {!query && tabs.length ? (
          <Command.Group heading="Open companies" className={heading}>
            {tabs.map((t) => (
              <Command.Item key={t.isin} value={`tab-${t.isin}`} className={item} onSelect={() => go(() => navigate({ to: "/company/$id", params: { id: t.isin } }))}>
                <Building2 className="size-4 text-faint" />
                <span className="font-semibold">{t.symbol}</span>
                <span className="truncate text-muted">{t.name}</span>
              </Command.Item>
            ))}
          </Command.Group>
        ) : null}
        {results?.securities.length ? (
          <Command.Group heading="Stocks" className={heading}>
            {results.securities.map((s) => (
              <Command.Item key={s.isin} value={`sec-${s.isin}`} className={item} onSelect={() => go(() => navigate({ to: "/company/$id", params: { id: s.isin } }))}>
                <Building2 className="size-4 shrink-0 text-faint" />
                <span className="w-28 shrink-0 truncate font-semibold">{s.symbol}</span>
                <span className="min-w-0 flex-1 truncate text-muted">
                  {s.name}
                  {s.brand ? <span className="ml-1.5 rounded bg-accent-soft px-1 text-[10.5px] text-accent">brand: {s.brand}</span> : null}
                  {s.status !== "active" ? <span className="ml-1.5 rounded bg-surface-3 px-1 text-[10.5px]">not trading</span> : null}
                </span>
                <span className="hidden shrink-0 text-[11.5px] text-faint sm:inline">{s.industry ?? s.exchange}</span>
                <span className="num w-24 shrink-0 text-right text-[11.5px] text-muted">{s.market_cap ? fmtCrore(s.market_cap) : ""}</span>
              </Command.Item>
            ))}
          </Command.Group>
        ) : null}
        {results?.screens.length ? (
          <Command.Group heading="Screens" className={heading}>
            {results.screens.map((s) => (
              <Command.Item key={`${s.kind}-${s.id}`} value={`screen-${s.kind}-${s.id}`} className={item}
                onSelect={() => go(() => navigate({ to: "/screener", search: s.kind === "preset" ? { preset: String(s.id) } : { screen: Number(s.id) } }))}>
                <SlidersHorizontal className="size-4 text-faint" />
                <span>{s.name}</span>
                <span className="text-[11.5px] text-faint">{s.kind === "preset" ? `Preset · ${s.category}` : "Saved screen"}</span>
              </Command.Item>
            ))}
          </Command.Group>
        ) : null}
        <Command.Group heading="Pages" className={heading}>
          {(query ? NAV.filter((n) => n.title.toLowerCase().includes(query.toLowerCase())) : NAV.filter((n) => !n.phase && n.path !== "/company")).map((n) => (
            <Command.Item key={n.path} value={`page-${n.path}`} className={item} onSelect={() => go(() => navigate({ to: n.path === "/company" ? "/screener" : n.path }))}>
              <FileText className="size-4 text-faint" />
              <span>{n.title}</span>
              {n.phase ? <span className="text-[11.5px] text-faint">arrives in Phase {n.phase}</span> : null}
            </Command.Item>
          ))}
        </Command.Group>
        {!query || "theme dark light".includes(query.toLowerCase()) ? (
          <Command.Group heading="Actions" className={heading}>
            <Command.Item value="action-theme" className={item} onSelect={() => go(() => update({ theme: isDark ? "light" : "dark" }))}>
              {isDark ? <Sun className="size-4 text-faint" /> : <Moon className="size-4 text-faint" />}
              <span>Switch to {isDark ? "light" : "dark"} theme</span>
              <span className="text-[11.5px] text-faint">now: {settings.theme}</span>
            </Command.Item>
          </Command.Group>
        ) : null}
      </Command.List>
      <div className="flex items-center justify-between border-t border-line bg-surface-2 px-3 py-1.5 text-[11px] text-faint">
        <span>↑ ↓ to move</span>
        <span className="flex items-center gap-1"><CornerDownLeft className="size-3" /> to open · esc to close</span>
      </div>
    </Command.Dialog>
  );
}
