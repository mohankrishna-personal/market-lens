import { createRootRoute, createRoute, createRouter } from "@tanstack/react-router";
import { AppShell } from "@/components/AppShell";
import { EmptyState, ErrorState } from "@/components/States";
import { Company } from "@/pages/company/Company";
import { Compare } from "@/pages/Compare";
import { Dashboard } from "@/pages/Dashboard";
import { DataManagement } from "@/pages/DataManagement";
import { Formulas } from "@/pages/Formulas";
import { NewsFilings } from "@/pages/NewsFilings";
import { Planned } from "@/pages/Planned";
import { Screener } from "@/pages/Screener";
import { Sectors } from "@/pages/Sectors";
import { SettingsPage } from "@/pages/Settings";
import { ValuationLab } from "@/pages/ValuationLab";
import { Watchlists } from "@/pages/Watchlists";

const rootRoute = createRootRoute({
  component: AppShell,
  notFoundComponent: () => <EmptyState title="Page not found">Use the sidebar or press ⌘K to find what you need.</EmptyState>,
  errorComponent: ({ error, reset }) => <ErrorState error={error} retry={reset} />,
});

const plannedPaths = ["/pulse", "/pead", "/technicals", "/portfolio", "/journal", "/backtests", "/documents", "/alerts"];

export interface ScreenerSearch {
  q?: string;
  preset?: string;
  screen?: number;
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
}
/** /compare?ids=RELIANCE,TCS : up to four companies side by side (ISINs, NSE symbols or BSE codes, comma-separated). */
export interface CompareSearch {
  ids?: string;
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
    component: Screener,
    validateSearch: (s: Record<string, unknown>): ScreenerSearch => ({
      q: typeof s.q === "string" ? s.q : undefined,
      preset: typeof s.preset === "string" ? s.preset : undefined,
      screen: Number.isFinite(Number(s.screen)) && s.screen !== undefined ? Number(s.screen) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/company/$id",
    component: Company,
    validateSearch: (s: Record<string, unknown>): CompanySearch => ({ tab: typeof s.tab === "string" ? s.tab : undefined }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/watchlists",
    component: Watchlists,
    validateSearch: (s: Record<string, unknown>): WatchlistSearch => ({
      list: Number.isFinite(Number(s.list)) && s.list !== undefined ? Number(s.list) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/valuation",
    component: ValuationLab,
    validateSearch: (s: Record<string, unknown>): ValuationSearch => ({ id: typeof s.id === "string" ? s.id : undefined }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/sectors",
    component: Sectors,
    validateSearch: (s: Record<string, unknown>): SectorSearch => ({ name: typeof s.name === "string" ? s.name : undefined }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/compare",
    component: Compare,
    // A lone BSE code (?ids=500325) arrives as a number: keep it as text.
    validateSearch: (s: Record<string, unknown>): CompareSearch => ({
      ids: typeof s.ids === "string" ? s.ids : typeof s.ids === "number" && Number.isFinite(s.ids) ? String(s.ids) : undefined,
    }),
  }),
  createRoute({
    getParentRoute: () => rootRoute,
    path: "/news",
    component: NewsFilings,
    validateSearch: (s: Record<string, unknown>): NewsSearch => ({
      list: Number.isFinite(Number(s.list)) && s.list !== undefined ? Number(s.list) : undefined,
      category: typeof s.category === "string" ? s.category : undefined,
    }),
  }),
  createRoute({ getParentRoute: () => rootRoute, path: "/data", component: DataManagement }),
  createRoute({ getParentRoute: () => rootRoute, path: "/settings", component: SettingsPage }),
  createRoute({ getParentRoute: () => rootRoute, path: "/formulas", component: Formulas }),
  ...plannedPaths.map((path) => createRoute({ getParentRoute: () => rootRoute, path, component: Planned })),
];

export const router = createRouter({ routeTree: rootRoute.addChildren(routes), defaultPreload: "intent", scrollRestoration: true });

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
