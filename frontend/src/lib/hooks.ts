import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { FieldCatalogue, Formula, MetaStatus, ScreenerField, Watchlist } from "./types";

export function useFormulas(): Record<string, Formula> {
  const { data } = useQuery({
    queryKey: ["formulas"],
    queryFn: () => api<{ formulas: Formula[] }>("/api/formulas"),
    staleTime: Infinity,
  });
  return useMemo(() => Object.fromEntries((data?.formulas ?? []).map((f) => [f.id, f])), [data]);
}

export function useMeta() {
  return useQuery({ queryKey: ["meta"], queryFn: () => api<MetaStatus>("/api/meta/status"), refetchInterval: 30_000 });
}

export function useFields() {
  const q = useQuery({ queryKey: ["screener-fields"], queryFn: () => api<FieldCatalogue>("/api/screener/fields"), staleTime: 60_000 });
  const byKey = useMemo(() => Object.fromEntries((q.data?.fields ?? []).map((f) => [f.key, f])) as Record<string, ScreenerField>, [q.data]);
  return { ...q, byKey };
}

export function useWatchlists() {
  return useQuery({ queryKey: ["watchlists"], queryFn: () => api<{ watchlists: Watchlist[] }>("/api/watchlists") });
}

/** Re-render when the theme, accent or up/down colours change (charts read CSS variables). */
export function useThemeVersion(): number {
  const [v, setV] = useState(0);
  useEffect(() => {
    const bump = () => setV((x) => x + 1);
    window.addEventListener("ml:theme", bump);
    return () => window.removeEventListener("ml:theme", bump);
  }, []);
  return v;
}

export function useLocalState<T>(key: string, initial: T): [T, (v: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = localStorage.getItem(key);
      return raw === null ? initial : (JSON.parse(raw) as T);
    } catch {
      return initial;
    }
  });
  const set = (v: T) => {
    setValue(v);
    try {
      localStorage.setItem(key, JSON.stringify(v));
    } catch {
      /* ignore */
    }
  };
  return [value, set];
}

/** Global keyboard shortcut. Ignored while typing in a field unless `always` is set. */
export function useHotkey(combo: string, handler: (e: KeyboardEvent) => void, opts: { always?: boolean; enabled?: boolean } = {}) {
  useEffect(() => {
    if (opts.enabled === false) return;
    const parts = combo.toLowerCase().split("+");
    const key = parts[parts.length - 1];
    const needMeta = parts.includes("mod");
    const needShift = parts.includes("shift");
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && (e.target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName));
      if (typing && !opts.always && !needMeta) return;
      if (needMeta !== (e.metaKey || e.ctrlKey)) return;
      if (needShift !== e.shiftKey && key.length > 1) return;
      if (e.key.toLowerCase() !== key) return;
      handler(e);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [combo, handler, opts.always, opts.enabled]);
}
