import { Link, Outlet, useLocation, useNavigate } from "@tanstack/react-router";
import { Keyboard, Loader2, Menu, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Search, Smartphone, Sun, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { CommandPalette } from "@/components/CommandPalette";
import { RefreshButton } from "@/components/RefreshButton";
import { EmptyState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Tip } from "@/components/ui/tooltip";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError, forgetPhone, getToken, isPhoneDoor } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { useHotkey, useLocalState, useMeta } from "@/lib/hooks";
import { onNativeEvent } from "@/lib/native";
import { GROUPS, NAV } from "@/lib/nav";
import { useSettings } from "@/lib/settings";
import { closeTab, useTabs } from "@/lib/tabs";
import { cn } from "@/lib/utils";

const SHORTCUTS: [string, string][] = [
  ["⌘K  or  /", "Search stocks, screens and pages"],
  ["G then D", "Dashboard"], ["G then C", "Concall Guidance"], ["G then S", "Screener"], ["G then W", "Watchlists"], ["G then M", "Data Management"],
  ["1 … 9", "Switch tabs on a company page"],
  ["W", "Add the open company to a watchlist"],
  ["H", "Show or hide the price graph on a company page"],
  ["↑ ↓  /  J K", "Move through table rows"], ["Enter", "Open the selected row"],
  ["⌘Enter", "Run the screen"], ["⌘S", "Save the screen"],
  ["⌘\\", "Show or hide the sidebar"], ["T", "Switch light / dark theme"], ["?", "This list"],
];

function Logo({ collapsed }: { collapsed: boolean }) {
  return (
    <div className="flex h-11 items-center gap-2 px-3">
      <svg viewBox="0 0 24 24" className="size-6 shrink-0" aria-hidden>
        <circle cx="10.5" cy="10.5" r="7" fill="none" stroke="var(--accent)" strokeWidth="2.2" />
        <path d="M6.6 12.4l2.5-2.6 2 1.7 2.9-3.6" fill="none" stroke="var(--accent)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M15.8 15.8L21 21" stroke="var(--accent)" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
      {collapsed ? null : <span className="text-[14px] font-semibold tracking-tight text-ink">Market Lens</span>}
    </div>
  );
}

/** The page list: in the sidebar on a laptop, in a drawer on a phone. */
function NavLinks({ collapsed, unread, onPick }: { collapsed: boolean; unread: number; onPick?: () => void }) {
  const location = useLocation();
  return (
    <nav className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-2" aria-label="Main">
      {GROUPS.map((g) => (
        <div key={g} className="mt-2">
          {collapsed ? <div className="mx-2 my-1.5 h-px bg-line" /> : <div className="px-2 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-faint">{g}</div>}
          {NAV.filter((n) => n.group === g && n.path !== "/company").map((n) => {
            const active = n.path === "/" ? location.pathname === "/" : location.pathname.startsWith(n.path);
            const link = (
              <Link
                key={n.path}
                to={n.path}
                onClick={onPick}
                className={cn(
                  "flex h-[30px] items-center gap-2.5 rounded-md px-2 text-[12.5px] transition-colors",
                  active ? "bg-accent-soft font-semibold text-accent shadow-[0_1px_2px_rgb(16_24_40/0.12)]" : "text-muted hover:bg-surface-2 hover:text-ink",
                  collapsed && "justify-center px-0",
                )}
              >
                <n.icon className="size-4 shrink-0" />
                {collapsed ? null : <span className="truncate">{n.title}</span>}
                {!collapsed && n.phase ? <span className="ml-auto rounded bg-surface-3 px-1 text-[9.5px] font-semibold text-faint">P{n.phase}</span> : null}
                {n.path === "/alerts" && unread > 0 ? (
                  <span className={cn("rounded-full bg-accent px-1.5 text-[10px] font-semibold text-accent-fg", collapsed ? "absolute ml-5 -mt-4" : "ml-auto")}
                    aria-label={`${unread} new alerts`}>{unread > 99 ? "99+" : unread}</span>
                ) : null}
              </Link>
            );
            return collapsed || n.phase ? (
              <Tip key={n.path} side="right" content={n.phase ? `${n.title}: arrives in Phase ${n.phase}` : n.title}>{link}</Tip>
            ) : link;
          })}
        </div>
      ))}
</nav>
  );
}

export function AppShell() {
  const alertCount = useQuery({
    queryKey: ["alert-events", "count"], refetchInterval: 60_000, enabled: Boolean(getToken()),
    queryFn: () => api<{ unread: number }>("/api/alerts/events?limit=1"),
  });
  const unread = alertCount.data?.unread ?? 0;
  const navigate = useNavigate();
  const location = useLocation();
  const meta = useMeta();
  const tabs = useTabs();
  const { settings, update, isDark } = useSettings();
  const [collapsed, setCollapsed] = useLocalState("ml.sidebar.collapsed", false);
  const [palette, setPalette] = useState(false);
  const [help, setHelp] = useState(false);
  const [drawer, setDrawer] = useState(false);            // the page list on a phone-width screen
  const phoneDoor = isPhoneDoor();
  const gPressed = useRef(0);

  useHotkey("mod+k", useCallback((e) => { e.preventDefault(); setPalette((v) => !v); }, []), { always: true });
  useHotkey("/", useCallback((e) => { e.preventDefault(); setPalette(true); }, []));
  useHotkey("?", useCallback(() => setHelp(true), []));
  useHotkey("mod+\\", useCallback((e) => { e.preventDefault(); setCollapsed(!collapsed); }, [collapsed, setCollapsed]), { always: true });
  useHotkey("t", useCallback(() => update({ theme: isDark ? "light" : "dark" }), [isDark, update]));
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "g") {
        gPressed.current = Date.now();
        return;
      }
      if (Date.now() - gPressed.current < 900) {
        const to = { d: "/", c: "/guidance", s: "/screener", w: "/watchlists", m: "/data" }[k];
        if (to) {
          e.preventDefault();
          navigate({ to });
        }
        gPressed.current = 0;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);
  useEffect(() => onNativeEvent((e) => {
    if (e.type === "command-palette") setPalette(true);
    if (e.type === "navigate") navigate({ to: e.path });
  }), [navigate]);

  const unpaired = phoneDoor && meta.error instanceof ApiError && meta.error.status === 401;
  if (phoneDoor && (!getToken() || unpaired)) {
    return (
      <div className="flex h-full items-center justify-center bg-bg p-4">
        <EmptyState icon={<Smartphone className="size-5" />} title={unpaired ? "This phone is no longer paired" : "Pair this phone with Market Lens"}>
          On your Mac, open Market Lens → Settings → Phone access and scan the code with this phone's camera. The link opens Market
          Lens here and remembers the key. {unpaired ? "The key was reset on the Mac, so every phone has to scan the new code." : ""}
          {unpaired ? (
            <div className="mt-3"><Button onClick={() => { forgetPhone(); window.location.reload(); }}>Forget the old key</Button></div>
          ) : null}
        </EmptyState>
      </div>
    );
  }
  if (!getToken()) {
    return (
      <div className="flex h-full items-center justify-center bg-bg">
        <EmptyState title="This window is not connected">
          Market Lens only answers requests that carry its session token. Open the app from your Applications folder, or in
          development run <code className="num">./scripts/dev.sh</code> and use the link it prints (it ends with <code className="num">#token=…</code>).
        </EmptyState>
      </div>
    );
  }

  const m = meta.data;
  const job = m?.jobs;
  const behind = (m?.behind_days ?? 0) > 0;
  const themeIcon = settings.theme === "system" ? <Monitor /> : settings.theme === "dark" ? <Moon /> : <Sun />;
  const nextTheme = settings.theme === "light" ? "dark" : settings.theme === "dark" ? "system" : "light";

  return (
    <div className="flex h-full bg-bg text-ink">
      <aside className={cn("ml-chrome no-print hidden shrink-0 flex-col border-r border-line transition-[width] duration-150 md:flex", collapsed ? "w-[52px]" : "w-[224px]")}>
        <Logo collapsed={collapsed} />
        <NavLinks collapsed={collapsed} unread={unread} />
        <button
          type="button"
          onClick={() => setCollapsed(!collapsed)}
          className="flex h-9 items-center gap-2 border-t border-line px-3.5 text-[12px] text-muted hover:bg-surface-2 hover:text-ink"
          title="Show or hide the sidebar (⌘\)"
        >
          {collapsed ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
          {collapsed ? null : "Collapse"}
        </button>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="ml-chrome no-print flex h-11 shrink-0 items-center gap-2 border-b border-line px-2 md:px-3">
          <Button variant="ghost" size="icon" className="md:hidden" onClick={() => setDrawer(true)} aria-label="Pages">
            <Menu />
          </Button>
          <button
            type="button"
            onClick={() => setPalette(true)}
            className="flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md border border-line-strong bg-surface px-2.5 text-[12.5px] text-faint hover:border-accent hover:text-muted md:w-[300px] md:flex-none md:shrink-0"
            aria-label="Search (Command K)"
          >
            <Search className="size-3.5 shrink-0" />
            <span className="truncate">Search stocks, screens, pages…</span>
            <kbd className="num ml-auto hidden rounded border border-line-strong bg-surface-2 px-1 text-[10.5px] text-muted md:inline">⌘K</kbd>
          </button>
          <div className="hidden min-w-0 flex-1 items-center gap-1 overflow-x-auto md:flex" aria-label="Open companies">
            {tabs.map((t) => {
              const active = location.pathname === `/company/${t.isin}`;
              return (
                <div key={t.isin} className={cn("group flex h-7 shrink-0 items-center rounded-md border text-[12px]", active ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface text-muted hover:text-ink")}>
                  <Link to="/company/$id" params={{ id: t.isin }} className="px-2 font-semibold" title={t.name}>{t.symbol}</Link>
                  <button
                    type="button"
                    aria-label={`Close ${t.symbol}`}
                    className="mr-1 rounded p-0.5 opacity-50 hover:bg-surface-3 hover:opacity-100"
                    onClick={() => {
                      closeTab(t.isin);
                      if (active) navigate({ to: "/" });
                    }}
                  >
                    <X className="size-3" />
                  </button>
                </div>
              );
            })}
          </div>
          {job ? (
            <Link to="/data" className="flex shrink-0 items-center gap-1.5 rounded-md bg-accent-soft px-2 py-1 text-[11.5px] text-accent" title={`${job.label}${job.progress ? `: ${job.progress}` : ""}. Click for details.`} aria-label="A data job is running: details">
              <Loader2 className="size-3.5 animate-spin" />
              <span className="hidden max-w-[220px] truncate xl:inline">{job.label}{job.progress ? `: ${job.progress}` : ""}</span>
            </Link>
          ) : null}
          <Tip
            side="bottom"
            content={
              <div className="space-y-1">
                <div className="font-semibold">{m?.as_of_label ?? "Loading…"}</div>
                <div className="text-muted">{m?.freshness_note}</div>
                {behind ? <div className="text-warn">The latest expected trading day is {fmtDate(m?.expected_latest)}. An update runs by itself each evening; Refresh fetches it now.</div> : null}
              </div>
            }
          >
            <Link to="/data" className={cn("flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1 text-[11.5px] font-medium", behind ? "bg-warn-soft text-warn" : "bg-surface-2 text-muted")}>
              <span className={cn("size-1.5 rounded-full", behind ? "bg-[var(--warn)]" : "bg-[var(--up-fill)]")} />
              EOD {m?.as_of ? fmtDate(m.as_of) : "—"}
            </Link>
          </Tip>
          <RefreshButton meta={m} />
          <Button variant="ghost" size="icon" onClick={() => update({ theme: nextTheme })} title={`Theme: ${settings.theme}. Click for ${nextTheme}. (T)`} aria-label="Change theme">
            {themeIcon}
          </Button>
          <Button variant="ghost" size="icon" className="hidden md:inline-flex" onClick={() => setHelp(true)} title="Keyboard shortcuts (?)" aria-label="Keyboard shortcuts">
            <Keyboard />
          </Button>
        </header>

        <main className="min-h-0 flex-1 overflow-auto" id="main">
          <Outlet />
        </main>

        <footer className="no-print flex h-6 shrink-0 items-center justify-between gap-4 border-t border-line bg-surface px-3 text-[10.5px] text-faint">
          <span>For education and research only. Not investment advice.</span>
          <span className="hidden truncate sm:inline">
            Prices are end-of-day from NSE and BSE · {m ? `${m.active_securities.toLocaleString("en-IN")} securities` : ""} · Market Lens {m?.version ?? ""}
          </span>
        </footer>
      </div>

      {drawer ? (
        <div className="fixed inset-0 z-50 md:hidden" role="dialog" aria-modal="true" aria-label="Pages">
          <button type="button" aria-label="Close the page list" className="absolute inset-0 bg-black/40" onClick={() => setDrawer(false)} />
          <div className="ml-chrome absolute inset-y-0 left-0 flex w-[264px] max-w-[85vw] flex-col shadow-pop">
            <div className="flex items-center justify-between pr-2">
              <Logo collapsed={false} />
              <Button variant="ghost" size="icon" aria-label="Close" onClick={() => setDrawer(false)}><X /></Button>
            </div>
            <NavLinks collapsed={false} unread={unread} onPick={() => setDrawer(false)} />
            {phoneDoor ? (
              <button type="button" className="flex h-10 items-center gap-2 border-t border-line px-3.5 text-[12px] text-muted hover:text-ink"
                onClick={() => { forgetPhone(); window.location.reload(); }}>
                <Smartphone className="size-4" />Forget this phone
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      <CommandPalette open={palette} onOpenChange={setPalette} />
      <Dialog open={help} onOpenChange={setHelp}>
        <DialogContent title="Keyboard shortcuts">
          <div className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-1.5 text-[12.5px]">
            {SHORTCUTS.map(([k, d]) => (
              <div key={k} className="contents">
                <kbd className="num rounded border border-line-strong bg-surface-2 px-1.5 py-0.5 text-[11.5px]">{k}</kbd>
                <span className="self-center text-muted">{d}</span>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
