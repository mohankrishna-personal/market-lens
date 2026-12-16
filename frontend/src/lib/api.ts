/** Local API client. Every request carries the session token; nothing leaves 127.0.0.1. */
import { native } from "./native";

const KEY = "ml.token";
const PHONE_KEY = "ml.phone.key";

/** True when this page was opened through phone access (the Mac's Wi-Fi address), not on the Mac itself. */
export function isPhoneDoor(): boolean {
  const h = window.location.hostname;
  return Boolean(h) && h !== "127.0.0.1" && h !== "localhost" && !window.__MARKET_LENS__?.native;
}

function readToken(): string | null {
  if (window.__MARKET_LENS__?.token) return window.__MARKET_LENS__.token;
  const m = /[#&]token=([A-Za-z0-9_-]+)/.exec(window.location.hash);
  if (m) {
    sessionStorage.setItem(KEY, m[1]);
    // A phone keeps its pairing key, so it opens straight in next time; the Mac's session token changes every launch.
    if (isPhoneDoor()) localStorage.setItem(PHONE_KEY, m[1]);
    // Remove the token from the address bar; the fragment is never sent to a server anyway.
    history.replaceState(null, "", window.location.pathname + window.location.search);
    return m[1];
  }
  return sessionStorage.getItem(KEY) ?? (isPhoneDoor() ? localStorage.getItem(PHONE_KEY) : null);
}

/** On a phone: forget the pairing key (it must scan the code again). */
export function forgetPhone() {
  localStorage.removeItem(PHONE_KEY);
  sessionStorage.removeItem(KEY);
  token = null;
}

let token: string | null = null;
export function getToken(): string | null {
  token = token ?? readToken();
  return token;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

function messageFrom(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) return String((detail as { message: unknown }).message);
  if (status === 401) return "This window is not connected to the Market Lens backend (missing session token).";
  return `Request failed (${status}).`;
}

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const t = getToken();
  if (t) headers.set("X-ML-Token", t);
  if (init.body && typeof init.body === "string") headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the Market Lens backend. If you just opened the app, give it a few seconds.");
  }
  if (!res.ok) {
    let detail: unknown;
    try {
      detail = (await res.json()).detail;
    } catch {
      detail = undefined;
    }
    throw new ApiError(res.status, messageFrom(detail, res.status), detail);
  }
  return res;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await request(path, init)).json() as Promise<T>;
}

export const post = <T>(path: string, body?: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body ?? {}) });
export const put = <T>(path: string, body?: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) });
export const patch = <T>(path: string, body?: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) });
export const del = <T>(path: string) => api<T>(path, { method: "DELETE" });

export async function upload<T>(path: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("file", file);
  return (await request(path, { method: "POST", body: form })).json() as Promise<T>;
}

/** Fetch a file from the API (with the token in a header, never in the URL) and save it. */
export async function download(path: string, filename: string, init: RequestInit = {}): Promise<boolean> {
  const res = await request(path, init);
  return native.saveBlob(await res.blob(), filename);
}

export const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};
