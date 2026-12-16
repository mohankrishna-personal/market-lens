import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { CandlestickChart, ChevronDown, Download, FunctionSquare, History, Play, Save, SearchX, SlidersHorizontal, Users, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { type Column, DataTable } from "@/components/DataTable";
import { BasisBadge } from "@/components/Num";
import { QueryEditor } from "@/components/QueryEditor";
import { ShareMenu } from "@/components/ShareMenu";
import { EmptyState, ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Segmented } from "@/components/ui/segmented";
import { SkeletonRows } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tip } from "@/components/ui/tooltip";
import { ApiError, download, post } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import { useFields, useFormulas, useHotkey, useLocalState } from "@/lib/hooks";
import type { Preset, QueryErrorDetail, SavedScreen, ScreenResult, ScreenRow, ScreenerField } from "@/lib/types";
import { screenerSpec } from "@/lib/share/specs";
import { cn } from "@/lib/utils";
import { ColumnChooser } from "./screener/ColumnChooser";
import { CustomRatiosDialog } from "./screener/CustomRatiosDialog";
import { PresetsPanel, usePresets } from "./screener/PresetsPanel";
import { SaveScreenDialog, SavedScreensList, useSavedScreens } from "./screener/SavedScreens";
import { PlainEnglish } from "./screener/PlainEnglish";
import { FieldTip, isSignedField, RatioTip } from "./screener/shared";
import { type Group, newGroup, toQuery, VisualBuilder } from "./screener/VisualBuilder";

const EXAMPLES = [
  "ROCE > 20 AND Debt to equity < 0.5",
  "Market Cap > 500 AND Sales growth 3Years > 15 AND Profit growth 3Years > 15",
  "Current Price > DMA 200 AND RS Rank > 80 AND Traded value 1month > 2",
];

const PRICE_CATEGORIES = new Set(["Technicals", "Price", "Size"]);

/** Survives leaving and returning to the page (results then come straight from the cache). */
const memory: { ran: string | null; sort: { key: string; desc: boolean }; limit: number; presetId: string | null; screen: SavedScreen | null; applied: string; asOf: string } = {
  ran: null, sort: { key: "market_cap", desc: true }, limit: 500, presetId: null, screen: null, applied: "", asOf: "",
};

function columnWidth(f: ScreenerField): number {
  if (f.kind === "text") return 190;
  return Math.max(96, Math.min(190, f.name.length * 7.6 + 34));
}

function missingReason(field: ScreenerField | undefined, row: ScreenRow): string {
  if (field && PRICE_CATEGORIES.has(field.category) && field.key !== "market_cap" && field.key !== "enterprise_value") {
    return "Not available: not enough price history is loaded for this security yet";
  }
  if (!row.fund_source) return "No fundamentals loaded for this company";
  return "Not available for this company: an input is missing or the ratio does not apply";
}

function sourceHint(row: ScreenRow) {
  const src = typeof row.fund_source === "string" ? row.fund_source : null;
  if (!src) {
    return (
      <Tip content="No financial statements are loaded for this company, so fundamental columns show “—”. Import a file or run the fundamentals job from Data Management.">
        <span className="rounded bg-surface-3 px-1 text-[9.5px] font-medium text-faint">no fin.</span>
      </Tip>
    );
  }
  const imported = src.includes("import");
  const yahoo = src.includes("yahoo");
  if (!imported && !yahoo) return null;
  return (
    <Tip
      content={
        <div className="space-y-1">
          <div>Fundamentals source: {src}{row.pl_period ? ` · ${row.pl_period}` : ""}</div>
          {imported ? <div className="text-muted">Imported from a file you supplied.</div> : null}
          {yahoo ? <div className="text-muted">Yahoo Finance is a fallback source (about five years of history, treated as consolidated).</div> : null}
        </div>
      }
    >
      <span className={cn("rounded px-1 text-[9.5px] font-medium", imported ? "bg-accent-soft text-accent" : "bg-surface-3 text-faint")}>{imported ? "imported" : "yahoo"}</span>
    </Tip>
  );
}

export function Screener() {
  const navigate = useNavigate();
  const search = useSearch({ strict: false }) as { q?: string; preset?: string; screen?: number; draft?: string };
  const fields = useFields();
  const formulas = useFormulas();
  const presets = usePresets();
  const screens = useSavedScreens();

  const [query, setQuery] = useLocalState<string>("ml.screener.query", "");
  const [columns, setColumns] = useLocalState<string[]>("ml.screener.columns", []);
  const [customCols, setCustomCols] = useLocalState<string[]>("ml.screener.customcols", []);
  const [includeSme, setIncludeSme] = useLocalState<boolean>("ml.screener.sme", true);
  const [includeFunds, setIncludeFunds] = useLocalState<boolean>("ml.screener.funds", false);
  const [mode, setMode] = useLocalState<"text" | "builder">("ml.screener.mode", "text");
  const [tree, setTree] = useLocalState<Group>("ml.screener.builder", newGroup());
  const [panel, setPanel] = useLocalState<"presets" | "saved">("ml.screener.panel", "presets");

  const [ran, setRan] = useState<string | null>(memory.ran);
  const [sort, setSort] = useState(memory.sort);
  const [limit, setLimit] = useState(memory.limit);
  const [activePreset, setActivePreset] = useState<string | null>(memory.presetId);
  const [activeScreen, setActiveScreen] = useState<SavedScreen | null>(memory.screen);
  const [saveOpen, setSaveOpen] = useState(false);
  const [ratiosOpen, setRatiosOpen] = useState(false);
  const [showSql, setShowSql] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [asOf, setAsOf] = useState(memory.asOf);           // "" = today; a past date screens point in time

  useEffect(() => {
    Object.assign(memory, { ran, sort, limit, presetId: activePreset, screen: activeScreen, asOf });
  }, [ran, sort, limit, activePreset, activeScreen, asOf]);

  const allFields = useMemo(() => fields.data?.fields ?? [], [fields.data]);
  const customRatios = useMemo(() => fields.data?.custom_ratios ?? [], [fields.data]);
  const defaults = useMemo(() => fields.data?.default_columns ?? [], [fields.data]);
  const shownColumns = columns.length ? columns : defaults;
  const builderText = useMemo(() => toQuery(tree, allFields), [tree, allFields]);
  const text = mode === "builder" ? builderText : query;

  const include = useMemo(
    () => ["equity", ...(includeSme ? ["sme"] : []), ...(includeFunds ? ["etf", "reit", "invit"] : [])],
    [includeSme, includeFunds],
  );
  const request = useMemo(() => {
    if (!ran || !fields.data) return null;
    const known = new Set(customRatios.map((c) => c.name));
    return { query: ran, columns: shownColumns, custom_columns: customCols.filter((n) => known.has(n)), sort: sort.key, descending: sort.desc, limit, include,
      as_of: asOf || undefined };
  }, [ran, fields.data, customRatios, shownColumns, customCols, sort, limit, include, asOf]);

  const result = useQuery({
    queryKey: ["screen-run", request],
    queryFn: () => post<ScreenResult>("/api/screener/run", request),
    enabled: Boolean(request),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
  const refetch = result.refetch;

  const run = useCallback(
    (override?: string) => {
      const q = (override ?? text).trim();
      if (!q) return;
      setExportError(null);
      if (q === ran) void refetch();
      else {
        setLimit(500);
        setRan(q);
      }
    },
    [text, ran, refetch],
  );

  /** Run what is in the box now; if it no longer matches the opened preset, forget the preset. */
  const runFromBox = useCallback(() => {
    const q = text.trim();
    if (!q) return;
    const preset = presets.data?.presets.find((p) => p.id === activePreset);
    if (preset && preset.query.trim() !== q) {
      setActivePreset(null);
      memory.applied = "";
      void navigate({ to: "/screener", search: {}, replace: true });
    }
    run(q);
  }, [text, presets.data, activePreset, navigate, run]);

  const loadText = useCallback(
    (q: string) => {
      setQuery(q);
      setMode("text");
      run(q);
    },
    [setQuery, setMode, run],
  );

  const openPreset = useCallback(
    (p: Preset, fromUrl = false) => {
      setActivePreset(p.id);
      setActiveScreen(null);
      setSort({ key: "market_cap", desc: true });
      loadText(p.query);
      memory.applied = `preset:${p.id}`;
      if (!fromUrl) void navigate({ to: "/screener", search: { preset: p.id }, replace: true });
    },
    [loadText, navigate],
  );

  const openScreen = useCallback(
    (s: SavedScreen, fromUrl = false) => {
      setActiveScreen(s);
      setActivePreset(null);
      if (s.columns?.length) setColumns(s.columns);
      if (s.sort_key) setSort({ key: s.sort_key, desc: s.sort_desc });
      loadText(s.query);
      memory.applied = `screen:${s.id}`;
      if (!fromUrl) void navigate({ to: "/screener", search: { screen: s.id }, replace: true });
    },
    [loadText, navigate, setColumns],
  );

  // Arriving with ?preset=, ?screen= or ?q= loads and runs it (once per distinct value).
  useEffect(() => {
    if (search.preset) {
      const key = `preset:${search.preset}`;
      const p = presets.data?.presets.find((x) => x.id === search.preset);
      if (p && memory.applied !== key) openPreset(p, true);
    } else if (search.screen !== undefined) {
      const key = `screen:${search.screen}`;
      const s = screens.data?.screens.find((x) => x.id === search.screen);
      if (s && memory.applied !== key) openScreen(s, true);
    } else if (search.q) {
      const key = `q:${search.q}`;
      if (memory.applied !== key) {
        memory.applied = key;
        setActivePreset(null);
        setActiveScreen(null);
        loadText(search.q);
      }
    } else if (search.draft) {
      // A query written by the AI assistant: put it in the box to check, and do NOT run it.
      const key = `draft:${search.draft}`;
      if (memory.applied !== key) {
        memory.applied = key;
        setActivePreset(null);
        setActiveScreen(null);
        setQuery(search.draft);
        setMode("text");
      }
    }
  }, [search.preset, search.screen, search.q, search.draft, presets.data, screens.data, openPreset, openScreen, loadText, setQuery, setMode]);

  useHotkey("mod+s", useCallback((e: KeyboardEvent) => {
    e.preventDefault();
    if (text.trim()) setSaveOpen(true);
  }, [text]), { always: true });

  const exportAs = async (format: "xlsx" | "csv") => {
    if (!request) return;
    setExporting(format);
    setExportError(null);
    const title = activeScreen?.name ?? presets.data?.presets.find((p) => p.id === activePreset)?.name ?? "Screen results";
    const filename = `${title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") || "screen_results"}.${format}`;
    try {
      await download("/api/screener/export", filename, { method: "POST", body: JSON.stringify({ ...request, format, title }) });
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "The export failed.");
    } finally {
      setExporting(null);
    }
  };

  const data = result.data;
  const runError = result.error;
  const queryError: QueryErrorDetail | null =
    runError instanceof ApiError && runError.status === 422 && runError.detail && typeof runError.detail === "object" && "message" in runError.detail && ran === query.trim() && mode === "text"
      ? (runError.detail as QueryErrorDetail)
      : null;

  const tableColumns = useMemo<Column<ScreenRow>[]>(() => {
    if (!data) return [];
    const cols: Column<ScreenRow>[] = [
      {
        key: "symbol", header: "Symbol", unit: "text", width: 196, pinned: true,
        tip: "NSE symbol (BSE symbol for BSE-only companies). Click to open the company; the chart icon opens its chart.",
        cell: (r) => (
          <span className="flex items-center gap-1.5">
            <Link to="/company/$id" params={{ id: r.isin }} className="font-semibold text-ink hover:text-accent hover:underline">{r.symbol}</Link>
            <BasisBadge basis={typeof r.basis === "string" ? r.basis : null} />
            {sourceHint(r)}
            <Link
              to="/company/$id"
              params={{ id: r.isin }}
              search={{ tab: "chart" }}
              title={`Open the ${r.symbol} chart`}
              aria-label={`Open the ${r.symbol} chart`}
              className="rounded p-0.5 text-faint opacity-0 hover:bg-surface-3 hover:text-accent focus:opacity-100 group-hover:opacity-100"
            >
              <CandlestickChart className="size-3.5" />
            </Link>
          </span>
        ),
      },
      { key: "name", header: "Name", unit: "text", width: 240, tip: "Company name." },
    ];
    for (const key of data.columns) {
      const f = fields.byKey[key];
      if (!f) continue;
      cols.push({
        key, header: f.name, unit: f.kind === "text" ? "text" : f.unit, width: columnWidth(f),
        tip: <FieldTip field={f} formulas={formulas} />, colored: isSignedField(f), missingReason: (r) => missingReason(f, r),
      });
    }
    for (const name of data.custom_columns) {
      const ratio = customRatios.find((c) => c.name === name);
      cols.push({
        key: `custom:${name}`, header: name, unit: "x", width: Math.max(110, name.length * 7.6 + 30), sortable: false,
        tip: ratio ? <RatioTip ratio={ratio} /> : name,
        missingReason: (r) => (r.fund_source ? "An input of this formula is missing for the company" : "No fundamentals loaded for this company"),
      });
    }
    return cols;
  }, [data, fields.byKey, formulas, customRatios]);

  const dirty = activeScreen ? activeScreen.query.trim() !== text.trim() : false;
  const presetName = presets.data?.presets.find((p) => p.id === activePreset)?.name;

  return (
    <div className="flex h-full min-h-0">
      <aside className="flex w-[252px] shrink-0 flex-col border-r border-line bg-surface">
        <div className="border-b border-line p-2">
          <Segmented
            className="w-full [&>button]:flex-1"
            label="Screen library"
            value={panel}
            onChange={setPanel}
            options={[{ value: "presets", label: "Presets" }, { value: "saved", label: `My screens${screens.data ? ` (${screens.data.screens.length})` : ""}` }]}
          />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {panel === "presets" ? (
            <PresetsPanel activeId={activePreset} onOpen={(p) => openPreset(p)} />
          ) : (
            <SavedScreensList
              activeId={activeScreen?.id ?? null}
              onOpen={(s) => openScreen(s)}
              onLoadQuery={(q) => {
                setQuery(q);
                setMode("text");
              }}
              onDeleted={(id) => {
                if (activeScreen?.id === id) {
                  setActiveScreen(null);
                  memory.applied = "";
                  void navigate({ to: "/screener", search: {}, replace: true });
                }
              }}
            />
          )}
        </div>
        <div className="space-y-1.5 border-t border-line bg-surface-2 p-2.5">
          <div className="text-[10.5px] font-semibold uppercase tracking-wider text-faint">Good to know</div>
          <div className="text-[11.5px] leading-snug text-muted"><span className="font-medium text-ink">Screen as of a past date:</span> set <span className="font-medium text-ink">As of</span> above the query. Only figures filed by then are used.</div>
          <div className="text-[11.5px] leading-snug text-muted"><span className="font-medium text-ink">Run every evening and notify:</span> save the screen, then create a "New match in a saved screen" alert on the <Link to="/alerts" className="text-accent hover:underline">Alerts</Link> page.</div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col gap-2.5 overflow-y-auto p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-[18px] font-semibold tracking-tight text-ink">
              Screener
              {activeScreen ? (
                <span className="truncate rounded bg-accent-soft px-1.5 py-0.5 text-[11.5px] font-medium text-accent">
                  {activeScreen.name} · v{activeScreen.version}{dirty ? " · edited" : ""}
                </span>
              ) : presetName ? (
                <span className="truncate rounded bg-surface-3 px-1.5 py-0.5 text-[11.5px] font-medium text-muted">Preset: {presetName}</span>
              ) : null}
            </h1>
            <div className="mt-0.5 text-[12px] text-muted">
              Filter every listed company with a formula. The text is checked and compiled; it is never run as code.
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <Button onClick={() => setRatiosOpen(true)} title="Save your own formulas and reuse them by name"><FunctionSquare /> My ratios</Button>
            <Button onClick={() => setSaveOpen(true)} disabled={!text.trim()} title="Save this screen (⌘S)"><Save /> {activeScreen ? "Save…" : "Save"}</Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button disabled={!data || !data.total || Boolean(exporting)} title="Export every match, not just the rows shown">
                  <Download /> {exporting ? "Exporting…" : "Export"} <ChevronDown />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem onSelect={() => void exportAs("xlsx")}>Excel (.xlsx)</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => void exportAs("csv")}>CSV (.csv)</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <ShareMenu
              disabled={!data || !data.total || !ran}
              what="the screen results as they are sorted on screen,"
              filename={`screen_${(activeScreen?.name ?? presetName ?? "results").replace(/[^A-Za-z0-9]+/g, "_").slice(0, 40)}`}
              spec={() => {
                if (!data || !ran) throw new Error("Run a screen first.");
                return screenerSpec({
                  title: activeScreen?.name ?? presetName ?? "Screen results", query: ran, result: data, fields: fields.byKey,
                  isSigned: isSignedField, sortName: fields.byKey[sort.key]?.name ?? (sort.key === "symbol" ? "Symbol" : sort.key),
                });
              }}
            />
          </div>
        </div>

        <section className="rounded-xl border border-line bg-surface p-3">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <Segmented
              label="How to write the screen"
              value={mode}
              onChange={(m) => {
                if (m === "text" && mode === "builder" && builderText) setQuery(builderText);
                setMode(m);
              }}
              options={[{ value: "text", label: "Type a query" }, { value: "builder", label: "Visual builder", title: "Build with AND / OR groups and sliders" }]}
            />
            <div className="flex flex-wrap items-center gap-1.5">
              <label
                className={cn("flex h-7 items-center gap-1.5 rounded-md border px-2 text-[12px]", asOf ? "border-accent bg-accent-soft text-accent" : "border-line-strong text-muted")}
                title="Screen the market as it stood on a past date: prices up to that day, and only figures filed by then. Leave empty for today."
              >
                <History className="size-3.5" />As of
                <input
                  type="date"
                  value={asOf}
                  max={new Date().toISOString().slice(0, 10)}
                  onChange={(e) => setAsOf(e.target.value)}
                  aria-label="Screen as of a past date"
                  className="h-6 w-[118px] bg-transparent text-[12px] text-ink outline-none"
                />
                {asOf ? (
                  <button type="button" aria-label="Back to today" title="Back to today" onClick={() => setAsOf("")} className="text-accent hover:opacity-70">
                    <X className="size-3.5" />
                  </button>
                ) : <span className="text-faint">today</span>}
              </label>
              <Popover>
                <PopoverTrigger asChild>
                  <Button title="Which kinds of securities to search"><Users /> Universe</Button>
                </PopoverTrigger>
                <PopoverContent align="end" className="w-[300px] space-y-2.5">
                  <div className="text-[12px] font-semibold text-ink">Securities to search</div>
                  <label className="flex items-center justify-between gap-3 text-[12.5px] text-muted">
                    <span>Ordinary shares (main board)</span>
                    <span className="text-[11px] text-faint">always</span>
                  </label>
                  <label className="flex items-center justify-between gap-3 text-[12.5px] text-ink">
                    <span>SME-platform listings</span>
                    <Switch checked={includeSme} onCheckedChange={setIncludeSme} label="Include SME listings" />
                  </label>
                  <label className="flex items-center justify-between gap-3 text-[12.5px] text-ink">
                    <span>ETFs, REITs and InvITs</span>
                    <Switch checked={includeFunds} onCheckedChange={setIncludeFunds} label="Include ETFs, REITs and InvITs" />
                  </label>
                  <div className="text-[11px] leading-snug text-faint">Only securities traded in the last 30 days are in the screening universe.</div>
                </PopoverContent>
              </Popover>
              <ColumnChooser
                fields={allFields}
                selected={shownColumns}
                onChange={setColumns}
                defaults={defaults}
                customRatios={customRatios}
                selectedCustom={customCols}
                onCustomChange={setCustomCols}
              />
              <Button variant="primary" size="md" onClick={runFromBox} disabled={!text.trim() || result.isFetching}>
                <Play /> {result.isFetching ? "Running…" : "Run"} <kbd className="num rounded bg-white/20 px-1 text-[10.5px]">⌘↵</kbd>
              </Button>
            </div>
          </div>
          {fields.isLoading ? (
            <SkeletonRows rows={3} />
          ) : fields.error ? (
            <ErrorState error={fields.error} retry={() => fields.refetch()} />
          ) : mode === "text" ? (
            <>
            <PlainEnglish onUse={(q) => {
              setActivePreset(null);
              setActiveScreen(null);
              setQuery(q);
            }} />
            <QueryEditor
              value={query}
              onChange={setQuery}
              onRun={runFromBox}
              onSave={() => text.trim() && setSaveOpen(true)}
              fields={allFields}
              customRatios={customRatios}
              error={queryError}
              unitsNote={fields.data?.units_note}
              placeholder={"ROCE > 20 AND Debt to equity < 0.5\n\nStart typing a field name for suggestions, or press Ctrl+Space to browse every field."}
            />
            </>
          ) : (
            <>
              <VisualBuilder tree={tree} onChange={setTree} fields={allFields} customRatios={customRatios} />
              <div className="mt-1.5 text-[11.5px] text-faint">
                The builder writes the query; it does not read typed text. Switch to “Type a query” to fine-tune what it built (the builder keeps its own state).
              </div>
            </>
          )}
        </section>

        <div className="flex min-h-[300px] flex-1 flex-col">
          {!ran ? (
            <div className="flex-1 rounded-xl border border-dashed border-line-strong bg-surface">
              <EmptyState icon={<SlidersHorizontal className="size-5" />} title="Write a screen, or pick a preset on the left">
                <p>Conditions compare fields with numbers or with each other, joined by AND, OR and brackets. Try one of these:</p>
                <div className="mt-3 flex flex-col items-center gap-1.5">
                  {EXAMPLES.map((ex) => (
                    <button
                      key={ex}
                      type="button"
                      onClick={() => {
                        setActivePreset(null);
                        setActiveScreen(null);
                        loadText(ex);
                      }}
                      className="num rounded-md border border-line-strong bg-surface-2 px-2.5 py-1 text-[12px] text-ink hover:border-accent hover:text-accent"
                    >
                      {ex}
                    </button>
                  ))}
                </div>
              </EmptyState>
            </div>
          ) : result.isLoading || (!data && result.isFetching) ? (
            <div className="flex-1 rounded-xl border border-line bg-surface">
              {asOf ? <div className="px-3.5 pt-3 text-[12.5px] text-muted">Rebuilding the market as of {fmtDate(asOf)} from what had been filed by then (a few seconds the first time for each date)…</div> : null}
              <SkeletonRows rows={12} />
            </div>
          ) : runError && !data ? (
            runError instanceof ApiError && runError.status === 422 ? (
              <div className="flex-1 rounded-xl border border-dashed border-line-strong bg-surface">
                <EmptyState icon={<SearchX className="size-5 text-warn" />} title="The query needs a fix before it can run">
                  {runError.message}
                </EmptyState>
              </div>
            ) : (
              <div className="flex-1 rounded-xl border border-line bg-surface"><ErrorState error={runError} retry={() => void refetch()} /></div>
            )
          ) : data && data.total === 0 ? (
            <div className="flex-1 rounded-xl border border-dashed border-line-strong bg-surface">
              <EmptyState icon={<SearchX className="size-5" />} title="No company matches every condition">
                <p>Loosen a threshold or remove a condition and run again.</p>
                <p className="mt-2">
                  A company with no financial statements loaded can never match a fundamental condition (missing data is never treated as zero).
                  See what is loaded, or add more, in <Link to="/data" className="font-medium text-accent hover:underline">Data Management</Link>.
                </p>
                <p className="mt-2 text-faint">Searched {fmtNumber(data.universe, 0)} securities as of {fmtDate(data.as_of)}.</p>
              </EmptyState>
            </div>
          ) : data ? (
            <>
              {runError ? (
                <div className="mb-2 rounded-md bg-warn-soft px-2.5 py-1.5 text-[12px] text-warn">
                  Showing the previous result: {runError.message}
                </div>
              ) : null}
              {data.point_in_time ? <PointInTimeNote pit={data.point_in_time} coverage={data.coverage ?? []} /> : null}
              <DataTable<ScreenRow>
                className={cn("min-h-0 flex-1", result.isPlaceholderData && "opacity-70")}
                columns={tableColumns}
                rows={data.rows}
                rowKey={(r) => r.isin}
                onRowOpen={(r) => void navigate({ to: "/company/$id", params: { id: r.isin } })}
                sort={sort}
                onSortChange={setSort}
                emptyText="No rows."
                footer={
                  <div>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span><span className="num font-semibold text-ink">{fmtNumber(data.total, 0)}</span> {data.total === 1 ? "match" : "matches"} of <span className="num">{fmtNumber(data.universe, 0)}</span> securities</span>
                      <span>·</span>
                      <span title="Time to compile and run the screen"><span className="num">{fmtNumber(data.elapsed_ms, data.elapsed_ms < 10 ? 1 : 0)}</span> ms</span>
                      <span>·</span>
                      <span>end-of-day data, {fmtDate(data.as_of)}</span>
                      {data.rows.length < data.total ? (
                        <>
                          <span>·</span>
                          <span>
                            showing the first <span className="num">{fmtNumber(data.rows.length, 0)}</span>{" "}
                            <button type="button" className="font-medium text-accent hover:underline" onClick={() => setLimit(10000)}>Load all</button>
                          </span>
                        </>
                      ) : null}
                      <button type="button" className="ml-auto text-muted hover:text-ink hover:underline" onClick={() => setShowSql(!showSql)}>
                        {showSql ? "Hide" : "Show"} compiled SQL shape
                      </button>
                    </div>
                    {exportError ? <div className="mt-1 text-down">Export failed: {exportError}</div> : null}
                    {showSql ? (
                      <div className="mt-1.5 rounded-md border border-line bg-surface px-2.5 py-1.5">
                        <div className="num whitespace-pre-wrap break-all text-[11.5px] text-ink">WHERE {data.compiled_where}</div>
                        <div className="mt-1 text-[11px] text-faint">
                          {data.param_count} value{data.param_count === 1 ? "" : "s"} bound as parameters (shown as ?). Field names come from a fixed list; your text is parsed, never executed.
                          Double-click a row, or press Enter on it, to open the company.
                        </div>
                      </div>
                    ) : null}
                  </div>
                }
              />
            </>
          ) : null}
        </div>
      </div>

      <SaveScreenDialog
        open={saveOpen}
        onOpenChange={setSaveOpen}
        current={activeScreen}
        draft={{ query: text.trim(), columns: shownColumns, sort_key: sort.key, sort_desc: sort.desc }}
        onSaved={(s) => {
          setActiveScreen(s);
          setActivePreset(null);
          setPanel("saved");
          memory.applied = `screen:${s.id}`;
          void navigate({ to: "/screener", search: { screen: s.id }, replace: true });
        }}
      />
      <CustomRatiosDialog open={ratiosOpen} onOpenChange={setRatiosOpen} fields={allFields} customRatios={customRatios} />
    </div>
  );
}


/** A screen run as of a past date: what that means, and how many companies had a value for each field used. */
export function PointInTimeNote({ pit, coverage }: { pit: NonNullable<ScreenResult["point_in_time"]>; coverage: NonNullable<ScreenResult["coverage"]> }) {
  const [open, setOpen] = useState(false);
  const thin = coverage.filter((c) => c.of > 0 && c.with_value / c.of < 0.5);
  return (
    <div className="mb-2 rounded-md border border-accent/40 bg-accent-soft/50 px-3 py-2 text-[12px] text-ink">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <History className="size-3.5 text-accent" />
        <span className="font-medium">Point in time: the market as of {fmtDate(pit.as_of)}</span>
        {pit.as_of !== pit.requested ? <span className="text-muted">(the last session on or before {fmtDate(pit.requested)})</span> : null}
        <span className="text-muted">· {fmtNumber(pit.rows, 0)} securities traded then · only figures filed by that day</span>
        <button type="button" className="ml-auto text-accent hover:underline" onClick={() => setOpen((x) => !x)}>{open ? "Less" : "What this means"}</button>
      </div>
      {coverage.length ? (
        <div className="mt-1 text-[11.5px] text-muted">
          Companies with a value on that date:{" "}
          {coverage.map((c, i) => (
            <span key={c.key} className={cn(c.of && c.with_value / c.of < 0.5 && "text-warn")}>
              {i ? " · " : ""}{c.name} <span className="num">{fmtNumber(c.with_value, 0)}</span>
            </span>
          ))}
          {thin.length ? ". A company without a value never matches, so older dates match fewer companies." : "."}
        </div>
      ) : null}
      {open ? (
        <div className="mt-1.5 space-y-1 text-[11.5px] text-muted">
          <ul className="list-disc space-y-0.5 pl-4">{pit.notes.map((n) => <li key={n}>{n}</li>)}</ul>
          {pit.unavailable.length ? (
            <div>No company has a value on that date for: {pit.unavailable.map((u) => u.name).join(", ")}.</div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

