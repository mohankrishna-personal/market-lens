import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, type ReactNode, useContext, useEffect, useMemo } from "react";
import { api, put } from "./api";
import { setNumberFormat } from "./format";
import type { Settings } from "./types";

const DEFAULTS: Settings = {
  theme: "system", accent: "indigo", number_format: "indian", colorblind: false, density: "compact",
  default_basis: "C", menubar_watchlist: null, alert_notifications: true, menubar_mood: true,
};

function cached(): Partial<Settings> {
  // Only keys that are actually stored: an explicit `undefined` would wipe a default when spread.
  const out: Partial<Settings> = {};
  try {
    const theme = localStorage.getItem("ml.theme");
    if (theme === "light" || theme === "dark" || theme === "system") out.theme = theme;
    const accent = localStorage.getItem("ml.accent");
    if (accent === "indigo" || accent === "teal" || accent === "blue" || accent === "violet" || accent === "amber") out.accent = accent;
    const cvd = localStorage.getItem("ml.colorblind");
    if (cvd === "1" || cvd === "0") out.colorblind = cvd === "1";
    const fmt = localStorage.getItem("ml.numfmt");
    if (fmt === "indian" || fmt === "international") out.number_format = fmt;
  } catch {
    /* private mode: ignore */
  }
  return out;
}

/** Reflect settings on <html> immediately (theme switches without a reload). */
export function applySettings(s: Settings) {
  const root = document.documentElement;
  const dark = s.theme === "dark" || (s.theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  root.classList.toggle("dark", dark);
  root.dataset.accent = s.accent;
  if (s.colorblind) root.dataset.cvd = "1";
  else delete root.dataset.cvd;
  setNumberFormat(s.number_format);
  try {
    localStorage.setItem("ml.theme", s.theme);
    localStorage.setItem("ml.accent", s.accent);
    localStorage.setItem("ml.colorblind", s.colorblind ? "1" : "0");
    localStorage.setItem("ml.numfmt", s.number_format);
  } catch {
    /* private mode: ignore */
  }
  window.dispatchEvent(new CustomEvent("ml:theme"));
}

interface Ctx {
  settings: Settings;
  update: (patch: Partial<Settings>) => void;
  isDark: boolean;
}
const SettingsContext = createContext<Ctx>({ settings: DEFAULTS, update: () => {}, isDark: false });

export function SettingsProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: ["settings"], queryFn: () => api<Settings>("/api/settings"), staleTime: Infinity });
  const settings = useMemo<Settings>(() => ({ ...DEFAULTS, ...cached(), ...(data ?? {}) }), [data]);

  useEffect(() => applySettings(settings), [settings]);
  useEffect(() => {
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applySettings(settings);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [settings]);

  const mutation = useMutation({
    mutationFn: (patch: Partial<Settings>) => put<Settings>("/api/settings", patch),
    onMutate: (patch) => {
      const next = { ...settings, ...patch };
      qc.setQueryData(["settings"], next);
      applySettings(next);
    },
    onSuccess: (saved) => qc.setQueryData(["settings"], saved),
  });

  const isDark = settings.theme === "dark" || (settings.theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
  return (
    <SettingsContext.Provider value={{ settings, update: (p) => mutation.mutate(p), isDark }}>
      {children}
    </SettingsContext.Provider>
  );
}

export const useSettings = () => useContext(SettingsContext);
