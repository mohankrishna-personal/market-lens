import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JobState, MetaStatus } from "@/lib/types";
import { RefreshButton, refreshOutcome } from "./RefreshButton";

const meta = (over: Partial<MetaStatus> = {}) => ({ as_of: "2026-12-24", nse_as_of: "2026-12-24", expected_latest: "2026-12-24", jobs: null,
  snapshot: { as_of: "2026-12-24", built_at: "a", rows: 1 }, ...over }) as MetaStatus;
const job = (over: Partial<JobState> = {}) => ({ name: "eod_update", label: "End-of-day update", status: "ok", progress: "", message: null, stats: {}, ...over }) as JobState;

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("refreshOutcome", () => {
  const say = (j: JobState | undefined, before: string | null, after: MetaStatus) => refreshOutcome(j, before, after).text;
  it("tells new prices, nothing new, late files and failures apart", () => {
    expect(say(job(), "2026-12-23", meta())).toBe("Updated: prices now run to 24 Dec 2026.");
    expect(say(job(), "2026-12-24", meta())).toMatch(/^Already up to date: 24 Dec 2026 is the latest published session/);
    expect(say(job(), "2026-12-24", meta({ expected_latest: "2026-12-28" }))).toMatch(/nothing newer than 24 Dec 2026, though 28 Dec 2026 was expected/);
    // BSE's file can arrive first: that is not "updated" for NSE stocks.
    expect(say(job(), "2026-12-24", meta({ as_of: "2026-12-28", expected_latest: "2026-12-28" }))).toMatch(/nothing newer than 24 Dec 2026/);
    expect(say(job({ status: "partial", message: "refused access (403)" }), "2026-12-24", meta())).toMatch(/could not be fetched \(refused access \(403\)\)/);
    expect(say(job({ status: "error", message: "disk full" }), "2026-12-24", meta())).toBe("The refresh did not finish: disk full. You have prices up to 24 Dec 2026.");
    expect(say(undefined, "2026-12-24", meta())).toMatch(/did not finish/);
    expect(refreshOutcome(job({ stats: { pulse_error: "x" } }), "2026-12-23", meta())).toMatchObject({ tone: "warn", text: expect.stringMatching(/^Updated.*Some other feeds/) });
    expect(say(job(), null, meta({ nse_as_of: null }))).toMatch(/returned no prices/);
  });
});

describe("RefreshButton", () => {
  function mount(first: MetaStatus) {
    const page = vi.fn(async () => 1);
    const Page = () => { useQuery({ queryKey: ["some-page"], queryFn: page, staleTime: Infinity }); return null; };
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = (m: MetaStatus) => <QueryClientProvider client={client}><Page /><RefreshButton meta={m} pollMs={5} /></QueryClientProvider>;
    const view = render(tree(first));
    return { page, update: (m: MetaStatus) => view.rerender(tree(m)) };
  }

  it("runs the update, waits its turn, reports the new date and redraws the page", async () => {
    const other = job({ name: "old_results", label: "Re-read results", status: "running" });
    const polls = [
      { current: other, queued: [job({ status: "queued" })], recent: [], available: [] },
      { current: job({ status: "running", progress: "2026-12-24" }), queued: [], recent: [other], available: [] },
      { current: null, queued: [], recent: [job(), other], available: [] },
    ];
    const posts: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") posts.push(url);
      const body = init?.method === "POST" ? job({ status: "queued" }) : url.includes("/api/data/jobs") ? (polls.length > 1 ? polls.shift() : polls[0]) : meta();
      return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    }));
    const { page } = mount(meta({ nse_as_of: "2026-12-23", as_of: "2026-12-23" }));
    await waitFor(() => expect(page).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    expect(await screen.findByRole("button", { name: "Refreshing data" })).toBeDisabled();
    expect(await screen.findByText("Updated: prices now run to 24 Dec 2026.")).toBeInTheDocument();
    expect(posts).toEqual(["/api/data/jobs/eod_update"]);
    await waitFor(() => expect(page.mock.calls.length).toBeGreaterThan(1));
    expect(screen.getByRole("button", { name: "Refresh data" })).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("shows an update started elsewhere, and redraws the page when it brings new data", async () => {
    const { page, update } = mount(meta({ jobs: job({ status: "running", progress: "2026-12-28" }) }));
    expect(screen.getByRole("button", { name: "Refreshing data" })).toHaveAttribute("title", "Refreshing: 2026-12-28");
    await waitFor(() => expect(page).toHaveBeenCalledTimes(1));
    update(meta({ as_of: "2026-12-28", nse_as_of: "2026-12-28" }));
    await waitFor(() => expect(page).toHaveBeenCalledTimes(2));
  });

  it("says when the app cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    mount(meta());
    fireEvent.click(screen.getByRole("button", { name: "Refresh data" }));
    expect(await screen.findByText(/could not be followed/)).toBeInTheDocument();
  });
});
