/**
 * Settings → Phone access. The status payload has the shape GET /api/phone returned on a copy of the real data
 * (16 Dec 2026); the QR picture is fetched as an image and replaced here by a stub response.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { PhoneAccessCard, type PhoneStatus } from "./PhoneAccess";

const on: PhoneStatus = {
  enabled: true, keep_awake: true, listening: true, port: 47820, error: null, paired_key: true,
  addresses: [
    { host: "192.168.0.4", kind: "Wi-Fi or network", url: "http://192.168.0.4:47820/" },
    { host: "IN-W2J1C9RQ09.local", kind: "This Mac's name on the network (works on most phones)", url: "http://IN-W2J1C9RQ09.local:47820/" },
  ],
  clients: [{ ip: "192.168.0.7", device: "iPhone, Safari", last_seen: Date.now() / 1000 - 30, requests: 42 }],
  locked: [], awake: true,
  blocked: ["backup and restore", "these phone settings", "opening files or notifications on the Mac", "downloading or changing the AI model"],
};
const off: PhoneStatus = { ...on, enabled: false, listening: false, port: null, addresses: [], clients: [], awake: false };

let calls: { url: string; method: string; body: unknown }[] = [];
let status: PhoneStatus = off;

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  calls = [];
  status = off;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ url, method, body });
    if (url.startsWith("/api/phone/qr.svg")) return new Response("<svg xmlns='http://www.w3.org/2000/svg'/>", { headers: { "Content-Type": "image/svg+xml" } });
    if (url === "/api/phone" && method === "PUT") status = (body as { enabled: boolean }).enabled ? on : off;
    if (url === "/api/phone/reset-key") status = { ...on, clients: [] };
    return new Response(JSON.stringify(status), { headers: { "Content-Type": "application/json" } });
  }));
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:qr", revokeObjectURL: () => {} }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Settings: phone access", () => {
  it("is off until switched on, then shows the code, the addresses and who connected", async () => {
    render(wrap(<PhoneAccessCard />));
    const toggle = await screen.findByRole("switch", { name: "Allow phone access" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByAltText("Pairing code for your phone")).toBeNull();
    expect(screen.getByText(/not encrypted on your network/)).toBeInTheDocument();
    fireEvent.click(toggle);
    await waitFor(() => expect(calls.some((c) => c.url === "/api/phone" && c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ enabled: true });
    expect(await screen.findByAltText("Pairing code for your phone")).toBeInTheDocument();
    expect(screen.getByText(/http:\/\/192\.168\.0\.4:47820\//)).toBeInTheDocument();
    expect(screen.getByText("iPhone, Safari")).toBeInTheDocument();
    expect(screen.getByText(/just now · 42 requests/)).toBeInTheDocument();
    expect(screen.getByText(/keeping the Mac awake/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/token=|NaN|undefined/);          // the key itself is never printed
  });

  it("asks before forgetting all phones", async () => {
    status = on;
    render(wrap(<PhoneAccessCard />));
    fireEvent.click(await screen.findByRole("button", { name: /Forget all phones/ }));
    expect(calls.some((c) => c.url === "/api/phone/reset-key")).toBe(false);
    expect(screen.getByText(/Every phone will have to scan the new code/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Forget all phones" }));
    await waitFor(() => expect(calls.some((c) => c.url === "/api/phone/reset-key" && c.method === "POST")).toBe(true));
  });
});
