/**
 * Settings → Excel templates. `__fixtures__/templates.json` was captured from the real backend for a small made-up
 * workbook (placeholder figures). The tests check that a new workbook is previewed before anything is stored, that a
 * correction is sent as the override the backend expects, that saving posts the file with its name and corrections,
 * that a saved template's row can be corrected, and that deleting asks first.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import fx from "./__fixtures__/templates.json";
import { ExcelTemplatesCard } from "./ExcelTemplates";

interface Call { path: string; method: string; body: any; form?: FormData }
let calls: Call[] = [];
let list: unknown = fx.list;

class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}

function respond(c: Call): unknown {
  if (c.path === "/api/templates" && c.method === "GET") return list;
  if (c.path === "/api/templates/preview") {
    const over = JSON.parse(String(c.form?.get("overrides") ?? "{}"));
    // The backend re-reads the workbook with the corrections: echo a cleared row as the backend does.
    const rows = fx.preview.rows.map((r) => {
      const v = over.rows?.[String(r.row)];
      if (v === undefined) return r;
      return { ...r, corrected: true, target: v, status: v === "clear" ? "clear" : v === null ? "leave" : "fill" };
    });
    return { ...fx.preview, rows };
  }
  if (c.path === "/api/templates" && c.method === "POST") return fx.detail;
  if (/^\/api\/templates\/\d+$/.test(c.path) && c.method === "GET") return fx.detail;
  if (/^\/api\/templates\/\d+$/.test(c.path) && c.method === "PUT") return fx.detail;
  if (/^\/api\/templates\/\d+$/.test(c.path) && c.method === "DELETE") return { deleted: true, templates: [] };
  if (/^\/api\/templates\/\d+\/default$/.test(c.path)) return { templates: fx.list.templates };
  return {};
}

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <TooltipProvider><ExcelTemplatesCard /></TooltipProvider>
    </QueryClientProvider>,
  );
}

function upload() {
  const input = screen.getByLabelText("Excel workbook to add as a template") as HTMLInputElement;
  const file = new File(["PK"], "custom.xlsx", { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  fireEvent.change(input, { target: { files: [file] } });
  return file;
}

beforeEach(() => {
  calls = [];
  list = fx.list;
  vi.stubGlobal("ResizeObserver", RO);
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const form = init?.body instanceof FormData ? init.body : undefined;
    const call: Call = { path: url.split("?")[0], method: init?.method ?? "GET", form, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined };
    calls.push(call);
    return new Response(JSON.stringify(respond(call)), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Excel templates card", () => {
  it("lists templates with the default first, and says what a template does", async () => {
    list = { ...fx.list, templates: [...fx.list.templates, { ...fx.list.templates[0], id: 2, name: "Old macro model", is_default: false, macros: true, file_missing: true }] };
    mount();
    expect(await screen.findByText("My model")).toBeInTheDocument();
    expect(screen.getByText("Default")).toBeInTheDocument();
    expect(screen.getByText("Macros")).toBeInTheDocument();
    expect(screen.getByText("File missing")).toBeInTheDocument();
    expect(screen.getByText(/left blank, never 0; macros are never run/)).toBeInTheDocument();
    expect(document.getElementById("templates")).not.toBeNull();             // /settings#templates scrolls here
    expect(document.body.textContent).not.toMatch(/NaN|Infinity/);
  });

  it("previews a new workbook before anything is stored, sends corrections, then saves", async () => {
    mount();
    await screen.findByText("My model");
    upload();
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("found by its name")).toBeInTheDocument();
    expect(within(dialog).getAllByText("PROFIT & LOSS").length).toBeGreaterThan(0);
    expect(within(dialog).getByText(/Row 2, B2 to F2/)).toBeInTheDocument();
    expect(within(dialog).getByText(/'Widgets shipped'/)).toBeInTheDocument();                // the unrecognised row is named
    expect(within(dialog).getByText("Similar, 96%")).toBeInTheDocument();                       // 'Other Incme' → Other income
    expect(calls.filter((c) => c.path === "/api/templates/preview")).toHaveLength(1);
    expect(calls.some((c) => c.path === "/api/templates" && c.method === "POST")).toBe(false);   // nothing stored yet

    fireEvent.change(within(dialog).getByLabelText("What row 6 (Widgets shipped) receives"), { target: { value: "clear" } });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/templates/preview")).toHaveLength(2));
    const sent = JSON.parse(String(calls.filter((c) => c.path === "/api/templates/preview")[1].form?.get("overrides")));
    expect(sent).toEqual({ rows: { 6: "clear" }, kinds: {} });
    expect(await within(dialog).findByText("Cleared")).toBeInTheDocument();

    fireEvent.change(within(dialog).getByLabelText("Periods of the block in row 10"), { target: { value: "A" } });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/templates/preview")).toHaveLength(3));
    expect(JSON.parse(String(calls.filter((c) => c.path === "/api/templates/preview")[2].form?.get("overrides"))).kinds).toEqual({ 10: "A" });

    fireEvent.change(within(dialog).getByLabelText("Template name"), { target: { value: "Quarterly model" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /Save template/ }));
    await waitFor(() => expect(calls.some((c) => c.path === "/api/templates" && c.method === "POST")).toBe(true));
    const save = calls.find((c) => c.path === "/api/templates" && c.method === "POST")!;
    expect(save.form?.get("name")).toBe("Quarterly model");
    expect((save.form?.get("file") as File).name).toBe("custom.xlsx");
    expect(JSON.parse(String(save.form?.get("overrides")))).toEqual({ rows: { 6: "clear" }, kinds: { 10: "A" } });
    expect(save.form?.get("make_default")).toBe("false");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("choosing another sheet re-reads the workbook and drops corrections made on the old sheet", async () => {
    mount();
    await screen.findByText("My model");
    upload();
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByText("found by its name");
    fireEvent.change(within(dialog).getByLabelText("What row 6 (Widgets shipped) receives"), { target: { value: "clear" } });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/templates/preview")).toHaveLength(2));
    fireEvent.change(within(dialog).getByLabelText("Data sheet"), { target: { value: "Summary" } });
    await waitFor(() => expect(calls.filter((c) => c.path === "/api/templates/preview")).toHaveLength(3));
    const third = calls.filter((c) => c.path === "/api/templates/preview")[2];
    expect(third.form?.get("sheet")).toBe("Summary");
    expect(JSON.parse(String(third.form?.get("overrides")))).toEqual({ rows: {}, kinds: {} });
  });

  it("corrects a saved template's row straight away", async () => {
    mount();
    fireEvent.click(await screen.findByRole("button", { name: /Rows/ }));
    const dialog = await screen.findByRole("dialog");
    const pick = await within(dialog).findByLabelText("What row 7 (Other Incme) receives");
    expect(pick).toHaveValue("auto");
    expect((within(dialog).getByLabelText("What row 6 (Widgets shipped) receives") as HTMLSelectElement).value).toBe("clear");   // the saved correction
    fireEvent.change(pick, { target: { value: "leave" } });
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")).toMatchObject({ path: "/api/templates/1", body: { rows: { 7: null } } });
  });

  it("asks before deleting a template", async () => {
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Delete My model" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Workbooks you already exported are not touched/)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete template" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/templates/1")).toBe(true));
  });
});
