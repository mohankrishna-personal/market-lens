import {
  Activity, Bell, BookOpen, Briefcase, CandlestickChart, Database, FileSearch, FlaskConical, Gauge, LayoutDashboard,
  LineChart, type LucideIcon, Newspaper, PieChart, Scale, Settings, SlidersHorizontal, Star, Zap,
} from "lucide-react";

export interface NavItem {
  title: string;
  path: string;
  icon: LucideIcon;
  phase?: number;          // set when the page arrives in a later phase
  summary?: string;        // what the page will do, shown on its placeholder
  group: "Research" | "Market" | "My work" | "System";
}

export const NAV: NavItem[] = [
  { title: "Dashboard", path: "/", icon: LayoutDashboard, group: "Market" },
  { title: "Market Pulse", path: "/pulse", icon: Activity, group: "Market", phase: 4,
    summary: "Market Mood gauge with its seven readings, FII/DII flows, participant-wise F&O open interest, breadth history, ASM/GSM lists, deals and the IPO and results calendars, on customisable multi-pane workspaces." },
  { title: "Sectors", path: "/sectors", icon: PieChart, group: "Market" },
  { title: "Screener", path: "/screener", icon: SlidersHorizontal, group: "Research" },
  { title: "Company", path: "/company", icon: LineChart, group: "Research" },
  { title: "Valuation Lab", path: "/valuation", icon: Scale, group: "Research" },
  { title: "PEAD Research", path: "/pead", icon: Zap, group: "Research", phase: 3,
    summary: "The post-earnings drift engine: result events with exact filing times, Day 0 placement, SUE and operating surprise, price and volume reaction, AAR and CAR event studies, the scanner, the PEAD score and the results calendar." },
  { title: "Technicals", path: "/technicals", icon: CandlestickChart, group: "Research", phase: 4,
    summary: "Support and resistance detection, gap analysis, crossover and breakout scans and custom indicators. Full charting with indicators is already on every company page." },
  { title: "Watchlists & Master Tracker", path: "/watchlists", icon: Star, group: "My work" },
  { title: "Portfolio", path: "/portfolio", icon: Briefcase, group: "My work", phase: 5,
    summary: "Multiple portfolios with broker and CAS imports, tax lots, XIRR, contribution to return, diagnostics, style box, diversification score and the Indian capital-gains view." },
  { title: "Journal", path: "/journal", icon: BookOpen, group: "My work", phase: 5,
    summary: "Trade journal with setup, thesis, entry, stop, target, exit and review, and statistics by setup." },
  { title: "Backtests", path: "/backtests", icon: FlaskConical, group: "My work", phase: 3,
    summary: "A general backtesting engine with point-in-time data, Indian transaction costs, out-of-sample splits and saved, reproducible strategy versions." },
  { title: "News & Filings", path: "/news", icon: Newspaper, group: "My work" },
  { title: "Documents & AI", path: "/documents", icon: FileSearch, group: "My work", phase: 6,
    summary: "Annual reports, presentations and concall transcripts with full-text search, and a local AI assistant that cites its sources and never invents numbers." },
  { title: "Alerts", path: "/alerts", icon: Bell, group: "My work", phase: 4,
    summary: "Price, technical, fundamental, ownership, event and screen alerts, delivered in the app and as Mac notifications." },
  { title: "Data Management", path: "/data", icon: Database, group: "System" },
  { title: "Settings", path: "/settings", icon: Settings, group: "System" },
  { title: "Formula catalogue", path: "/formulas", icon: Gauge, group: "System" },
];

export const GROUPS: NavItem["group"][] = ["Market", "Research", "My work", "System"];
