import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PointInTimeNote } from "@/pages/Screener";

// Shape of `point_in_time` and `coverage` as /api/screener/run returned them on a copy of the real data (as of 31 Mar 2022).
const pit = {
  requested: "2022-04-02", as_of: "2022-03-31", rows: 2063, built_at: "2026-12-16T08:36:14Z", seconds: 2.6,
  unavailable: [{ key: "roce_3y", name: "ROCE 3Years" }, { key: "fii_holding", name: "FII holding" }],
  notes: ["Only figures whose exchange filing time is on or before this date are used."],
};

describe("Screener: screening as of a past date", () => {
  it("says which day it is, how many securities traded, and how many companies had a value for each field", () => {
    render(<PointInTimeNote pit={pit} coverage={[
      { key: "roce", name: "ROCE", with_value: 1, of: 2063 },
      { key: "market_cap", name: "Market Cap", with_value: 94, of: 2063 },
    ]} />);
    expect(screen.getByText("Point in time: the market as of 31 Mar 2022")).toBeInTheDocument();
    expect(screen.getByText("(the last session on or before 2 Apr 2022)")).toBeInTheDocument();
    expect(screen.getByText(/2,063 securities traded then/)).toBeInTheDocument();
    expect(screen.getByText(/older dates match fewer companies/)).toBeInTheDocument();
    expect(screen.queryByText(/FII holding/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "What this means" }));
    expect(screen.getByText(/No company has a value on that date for: ROCE 3Years, FII holding/)).toBeInTheDocument();
    expect(screen.getByText(/exchange filing time/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/NaN|Infinity|undefined/);
  });
});
