import { useSyncExternalStore } from "react";

/** Open company tabs (kept across restarts). */
export interface CompanyTab {
  isin: string;
  symbol: string;
  name: string;
}

const KEY = "ml.tabs";
const MAX = 12;
let tabs: CompanyTab[] = load();
const listeners = new Set<() => void>();

function load(): CompanyTab[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((t) => t && typeof t.isin === "string").slice(0, MAX) : [];
  } catch {
    return [];
  }
}

function commit(next: CompanyTab[]) {
  tabs = next;
  try {
    localStorage.setItem(KEY, JSON.stringify(tabs));
  } catch {
    /* ignore */
  }
  listeners.forEach((fn) => fn());
}

export function openTab(tab: CompanyTab) {
  const i = tabs.findIndex((t) => t.isin === tab.isin);
  if (i >= 0) {
    if (tabs[i].symbol !== tab.symbol || tabs[i].name !== tab.name) commit(tabs.map((t, j) => (j === i ? tab : t)));
    return;
  }
  commit([...tabs, tab].slice(-MAX));
}

export function closeTab(isin: string) {
  commit(tabs.filter((t) => t.isin !== isin));
}

export function useTabs(): CompanyTab[] {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    () => tabs,
  );
}
