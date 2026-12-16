/** Bridge to the native Mac shell. In a plain browser every call degrades gracefully. */
type Reply = { ok: boolean; result?: Record<string, unknown>; error?: string };
export type NativeEvent = { type: "navigate"; path: string } | { type: "command-palette" };

declare global {
  interface Window {
    __MARKET_LENS__?: { token: string; native: boolean; version?: string };
    __mlNativeReply?: (id: string, reply: Reply) => void;
    __mlNativeEvent?: (event: NativeEvent) => void;
    webkit?: { messageHandlers?: { native?: { postMessage: (msg: unknown) => void } } };
  }
}

const pending = new Map<string, (reply: Reply) => void>();
const listeners = new Set<(e: NativeEvent) => void>();
let seq = 0;

export const isNative = (): boolean => Boolean(window.__MARKET_LENS__?.native && window.webkit?.messageHandlers?.native);

if (typeof window !== "undefined") {
  window.__mlNativeReply = (id, reply) => {
    pending.get(id)?.(reply);
    pending.delete(id);
  };
  window.__mlNativeEvent = (event) => listeners.forEach((fn) => fn(event));
}

export function onNativeEvent(fn: (e: NativeEvent) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function call(action: string, payload: Record<string, unknown> = {}): Promise<Reply> {
  if (!isNative()) return Promise.resolve({ ok: false, error: "not running inside the Mac app" });
  const id = `m${++seq}`;
  return new Promise((resolve) => {
    pending.set(id, resolve);
    window.webkit!.messageHandlers!.native!.postMessage({ id, action, payload });
    setTimeout(() => {
      if (pending.delete(id)) resolve({ ok: false, error: "the Mac app did not answer" });
    }, 120000);
  });
}

async function blobToBase64(blob: Blob): Promise<string> {
  const buf = new Uint8Array(await blob.arrayBuffer());
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(bin);
}

export const native = {
  notify: (title: string, body: string) => call("notify", { title, body }),
  openExternal(url: string) {
    if (isNative()) return call("openExternal", { url });
    window.open(url, "_blank", "noopener,noreferrer");
    return Promise.resolve({ ok: true } as Reply);
  },
  refreshMenuBar: () => call("refreshMenuBar"),
  /** Save a file: a native Save panel in the app, a normal download in the browser. */
  async saveBlob(blob: Blob, filename: string): Promise<boolean> {
    if (isNative()) {
      const reply = await call("saveFile", { filename, base64: await blobToBase64(blob) });
      return Boolean(reply.ok && reply.result?.saved);
    }
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
    return true;
  },
  async shareBlob(blob: Blob, filename: string): Promise<boolean> {
    if (isNative()) return (await call("share", { filename, base64: await blobToBase64(blob), mime: blob.type })).ok;
    return native.saveBlob(blob, filename);
  },
  /** The macOS print sheet (it also offers "Save as PDF") in the app; the browser's own print dialog otherwise. */
  async print(): Promise<boolean> {
    if (isNative()) return (await call("print")).ok;
    window.print();
    return true;
  },
  /**
   * The page on screen as a vector PDF (text stays text): to the share sheet or a Save panel in the app.
   * `rect` is the part of the page to capture, in page coordinates. A plain browser has no such call, so it
   * opens its print dialog, where "Save as PDF" does the same job. Returns "printed" in that case.
   */
  async pagePdf(filename: string, mode: "share" | "save", rect?: { x: number; y: number; width: number; height: number }): Promise<"shared" | "saved" | "cancelled" | "printed"> {
    if (!isNative()) {
      window.print();
      return "printed";
    }
    const reply = await call("pdf", { filename, mode, ...(rect ? { rect } : {}) });
    if (!reply.ok) throw new Error(reply.error ?? "The PDF could not be made.");
    if (mode === "save") return reply.result?.saved ? "saved" : "cancelled";
    return "shared";
  },
};
