import { createRootRoute, createRoute, createRouter, lazyRouteComponent, redirect } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { EmptyState, ErrorState } from "@/components/States";
import { Dashboard } from "@/pages/Dashboard";
import type { PortfolioSearch } from "@/pages/portfolio/Portfolio";

// Every page but the Dashboard is loaded when it is first opened (its own JavaScript chunk), so the app starts faster.
const rootRoute = createRootRoute({
  component: AppShell,
  notFoundComponent: () => <EmptyState title="Page not found">Use the sidebar or press ⌘K to find what you need.</EmptyState>,
  errorComponent: ({ error, reset }) => <ErrorState error={error} retry={reset} />,
});

export interface ScreenerSearch {
  q?: string;
  preset?: string;
  screen?: number;
  /** A query written by the AI assistant: put in the box for me to check, never run on arrival. */
  draft?: string;
}
export interface CompanySearch {
  tab?: string;
}
export interface WatchlistSearch {
  list?: number;
}
/** /valuation?id=RELIANCE : the company open in the Valuation Lab. */
export interface ValuationSearch {
  id?: string;
}
/** /sectors?name=Information%20Technology : one sector's page; without it, the overview. */
export interface SectorSearch {
  name?: string;
  view?: string;
  series?: string;
}
/** /compare?ids=RELIANCE,TCS : up to four companies side by side (ISINs, NSE symbols or BSE codes, comma-separated). */
export interface CompareSearch {
  ids?: string;
}
/** /pead?tab=events&event=INE…:2026-09-30 : a PEAD Research tab, and one result event opened in the database. */
export interface PeadSearch {
  tab?: string;
  event?: string;
}
/** /backtests?run=12 : a saved backtest run's report. */
export interface BacktestSearch {
  run?: number;
}
/** /technicals?id=RELIANCE&tab=levels : one stock's levels, gaps, crossovers and breakouts; tab=scan is the market scan. */
export interface TechnicalsSearch {
  id?: string;
  tab?: string;
  watchlist?: number;
}
/** /documents?tab=search&q=capex : the document library, search, a document (doc, page) or the assistant (ask, company). */
export interface DocumentsSearch {
  tab?: string;
  q?: string;
  doc?: string;
  page?: number;
  company?: string;
  ask?: string;
  /** "guidance" when a transcript was opened from Concall Guidance, so its back link returns there (to `company`, if any). */
  from?: string;
}
/** /guidance?company=EMCURE : everything one company's management said; without it, the grid of companies. */
export interface GuidanceSearch {
  company?: string;
}
/** /news?list=3&category=results : the timeline for one watchlist and/or one kind of announcement. */
export interface NewsSearch {
  list?: number;
  category?: string;
}

const routes = [
  createRoute({ getParentRoute: () => rootRoute, path: "/", component: Dashboard }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/screener",
    component: lazyRouteComponent(() => import("@/pages/Screener"), "Screener"),
    validateSearch: (s: Record<string, unknown>): ScreenerSearch => ({
      q: typeof s.q === "string" ? s.q : undefined,
      preset: typeof s.preset === "string" ? s.preset : undefined,
      screen: Number.isFinite(Number(s.screen)) && s.screen !== undefined ? Number(s.screen) : undefined,
      draft: typeof s.draft === "string" ? s.draft : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/company/$id",
    component: lazyRouteComponent(() => import("@/pages/company/Company"), "Company"),
    validateSearch: (s: Record<string, unknown>): CompanySearch => ({ tab: typeof s.tab === "string" ? s.tab : undefined }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/watchlists",
    component: lazyRouteComponent(() => import("@/pages/Watchlists"), "Watchlists"),
    validateSearch: (s: Record<string, unknown>): WatchlistSearch => ({
      list: Number.isFinite(Number(s.list)) && s.list !== undefined ? Number(s.list) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/valuation",
    component: lazyRouteComponent(() => import("@/pages/ValuationLab"), "ValuationLab"),
    validateSearch: (s: Record<string, unknown>): ValuationSearch => ({ id: typeof s.id === "string" ? s.id : undefined }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/sectors",
    component: lazyRouteComponent(() => import("@/pages/Sectors"), "Sectors"),
    validateSearch: (s: Record<string, unknown>): SectorSearch => ({
      name: typeof s.name === "string" ? s.name : undefined,
      view: s.view === "trackers" || s.view === "stages" ? s.view : undefined,
      series: typeof s.series === "string" ? s.series : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/compare",
    component: lazyRouteComponent(() => import("@/pages/Compare"), "Compare"),
    // A lone BSE code (?ids=500325) arrives as a number: keep it as text.
    validateSearch: (s: Record<string, unknown>): CompareSearch => ({
      ids: typeof s.ids === "string" ? s.ids : typeof s.ids === "number" && Number.isFinite(s.ids) ? String(s.ids) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/news",
    component: lazyRouteComponent(() => import("@/pages/NewsFilings"), "NewsFilings"),
    validateSearch: (s: Record<string, unknown>): NewsSearch => ({
      list: Number.isFinite(Number(s.list)) && s.list !== undefined ? Number(s.list) : undefined,
      category: typeof s.category === "string" ? s.category : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/pead",
    component: lazyRouteComponent(() => import("@/pages/pead/PeadResearch"), "PeadResearch"),
    validateSearch: (s: Record<string, unknown>): PeadSearch => ({
      tab: typeof s.tab === "string" ? s.tab : undefined,
      event: typeof s.event === "string" ? s.event : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/backtests",
    component: lazyRouteComponent(() => import("@/pages/backtests/Backtests"), "Backtests"),
    validateSearch: (s: Record<string, unknown>): BacktestSearch => ({
      run: s.run !== undefined && Number.isFinite(Number(s.run)) ? Number(s.run) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/portfolio",
    component: lazyRouteComponent(() => import("@/pages/portfolio/Portfolio"), "Portfolio"),
    validateSearch: (s: Record<string, unknown>): PortfolioSearch => ({
      id: s.id !== undefined && Number.isFinite(Number(s.id)) ? Number(s.id) : undefined,
      tab: typeof s.tab === "string" ? s.tab : undefined,
    }),
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/journal", component: lazyRouteComponent(() => import("@/pages/journal/Journal"), "Journal") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/pulse", component: lazyRouteComponent(() => import("@/pages/pulse/MarketPulse"), "MarketPulse") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/alerts", component: lazyRouteComponent(() => import("@/pages/alerts/Alerts"), "Alerts") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/data", component: lazyRouteComponent(() => import("@/pages/DataManagement"), "DataManagement") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/settings", component: lazyRouteComponent(() => import("@/pages/Settings"), "SettingsPage") }),
  createRoute({ getParentRoute: () => rootRoute, path: "/formulas", component: lazyRouteComponent(() => import("@/pages/Formulas"), "Formulas") }),
  // /report/RELIANCE : the print-ready one-page company report (spec 6.14).
  createRoute({ getParentRoute: () => rootRoute, path: "/report/$id", component: lazyRouteComponent(() => import("@/pages/report/CompanyReport"), "CompanyReport") }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/technicals",
    component: lazyRouteComponent(() => import("@/pages/technicals/Technicals"), "Technicals"),
    validateSearch: (s: Record<string, unknown>): TechnicalsSearch => ({
      id: typeof s.id === "string" ? s.id : typeof s.id === "number" && Number.isFinite(s.id) ? String(s.id) : undefined,
      tab: typeof s.tab === "string" ? s.tab : undefined,
      watchlist: s.watchlist !== undefined && Number.isFinite(Number(s.watchlist)) ? Number(s.watchlist) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/documents",
    component: lazyRouteComponent(() => import("@/pages/documents/Documents"), "Documents"),
    validateSearch: (s: Record<string, unknown>): DocumentsSearch => ({
      tab: typeof s.tab === "string" ? s.tab : undefined,
      q: typeof s.q === "string" ? s.q : undefined,
      doc: typeof s.doc === "string" ? s.doc : undefined,
      page: s.page !== undefined && Number.isFinite(Number(s.page)) ? Number(s.page) : undefined,
      company: typeof s.company === "string" ? s.company : undefined,
      ask: typeof s.ask === "string" ? s.ask : undefined,
      from: s.from === "guidance" ? "guidance" : undefined,
    }),
    // Concall Guidance was a tab here at first: its old address still works.
    beforeLoad: ({ search }) => {
      if (search.tab === "guidance") throw redirect({ to: "/guidance", search: { company: search.company } });
    },
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/guidance",
    component: lazyRouteComponent(() => import("@/pages/documents/Guidance"), "ConcallGuidance"),
    validateSearch: (s: Record<string, unknown>): GuidanceSearch => ({
      company: typeof s.company === "string" ? s.company : typeof s.company === "number" && Number.isFinite(s.company) ? String(s.company) : undefined,
    }),
  }),
];

export const router = createRouter({ routeTree: rootRoute.addChildren(routes), defaultPreload: "intent", scrollRestoration: true });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
