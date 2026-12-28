import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Cpu, Download, Loader2, Play } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { api, getToken, post, put } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { AiJob, AiStatus } from "./types";

export const DISCLAIMER = "For education and research only. Not investment advice.";

export function fmtBytes(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${fmtNumber(n / 1024, 0, "international")} KB`;
  return `${fmtNumber(n / (1024 * 1024), 1, "international")} MB`;
}

/** A passage with the matched words marked. `marks` are [start, end) character offsets into `text`. */
export function Highlighted({ text, marks, className }: { text: string; marks?: [number, number][] | null; className?: string }) {
  if (!marks?.length) return <span className={className}>{text}</span>;
  const parts: ReactNode[] = [];
  let at = 0;
  [...marks].sort((a, b) => a[0] - b[0]).forEach(([s, e], i) => {
    if (s < at || e <= s || s > text.length) return;
    if (s > at) parts.push(text.slice(at, s));
    parts.push(<mark key={i} className="rounded-sm bg-warn-soft px-0.5 text-ink">{text.slice(s, e)}</mark>);
    at = e;
  });
  if (at < text.length) parts.push(text.slice(at));
  return <span className={className}>{parts}</span>;
}

/** An image from the API, fetched with the session token in a header (never in the URL) and shown from a blob. */
export function AuthImage({ path, alt, className }: { path: string; alt: string; className?: string }) {
  const q = useQuery({
    queryKey: ["auth-image", path],
    queryFn: async () => {
      const res = await fetch(path, { headers: { "X-ML-Token": getToken() ?? "" } });
      if (!res.ok) throw new Error("The page image could not be made.");
      return res.blob();
    },
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!q.data) return;
    const u = URL.createObjectURL(q.data);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [q.data]);
  if (q.isError) return <div className="p-4 text-[12px] text-muted">{(q.error as Error).message}</div>;
  if (!url) return <div className="flex h-40 items-center justify-center text-faint"><Loader2 className="size-4 animate-spin" /></div>;
  return <img src={url} alt={alt} className={className} />;
}

export function DocTypeBadge({ type, label }: { type: string; label: string }) {
  const tone = type === "concall_transcript" ? "accent" : type === "annual_report" ? "info" : type === "presentation" ? "up" : "neutral";
  return <Badge tone={tone}>{label}</Badge>;
}

export function useAiStatus(poll = false) {
  return useQuery({
    queryKey: ["ai", "status"],
    queryFn: () => api<AiStatus>("/api/ai/status"),
    refetchInterval: (q) => (poll || (q.state.data?.pull && !q.state.data.pull.done) ? 2000 : false),
    staleTime: 10_000,
  });
}

/** Whether the AI on this Mac is ready, in a page's heading. */
export function AiBadge() {
  const { data } = useAiStatus();
  if (!data) return null;
  return (
    <Badge tone={data.ready ? "up" : "warn"} title={data.message}>
      AI: {data.ready ? `${data.model}, on this Mac` : data.state === "not_installed" ? "not installed" : data.state === "no_model" ? "model not downloaded" : "starts when used"}
    </Badge>
  );
}

/** Follow a background AI job until it ends. The model can take a minute; progress text comes from the backend. */
export function useJob<R>(id: string | null) {
  return useQuery({
    queryKey: ["ai", "job", id],
    queryFn: () => api<AiJob<R>>(`/api/ai/jobs/${id}`),
    enabled: Boolean(id),
    refetchInterval: (q) => (q.state.data && q.state.data.status !== "running" ? false : 1000),
    retry: false,
  });
}

/** Where the local AI engine stands, and the buttons to start it or download the model. Nothing is sent anywhere. */
export function AiStatusCard({ className, compact = false }: { className?: string; compact?: boolean }) {
  const qc = useQueryClient();
  const status = useAiStatus();
  const s = status.data;
  const [model, setModel] = useState<string>("");
  useEffect(() => {
    if (s && !model) setModel(s.model);
  }, [s, model]);
  const refresh = () => qc.invalidateQueries({ queryKey: ["ai", "status"] });
  const start = useMutation({ mutationFn: () => post<AiStatus>("/api/ai/start"), onSuccess: (d) => qc.setQueryData(["ai", "status"], d) });
  const choose = useMutation({ mutationFn: (m: string) => put<AiStatus>("/api/ai/model", { model: m }), onSuccess: (d) => qc.setQueryData(["ai", "status"], d) });
  const pull = useMutation({ mutationFn: (m: string) => post<AiStatus>("/api/ai/pull", { model: m }), onSuccess: (d) => qc.setQueryData(["ai", "status"], d) });
  if (!s) {
    return <div className={cn("text-[12px] text-muted", className)}>{status.isError ? (status.error as Error).message : "Checking the local AI engine…"}</div>;
  }
  const tone = s.ready ? "up" : s.state === "not_installed" ? "down" : "warn";
  const names = [...new Set([...s.suggested.map((m) => m.name), ...s.models, s.model])];
  const pulling = s.pull && !s.pull.done;
  const err = (start.error ?? choose.error ?? pull.error) as Error | null;
  return (
    <div className={cn("space-y-2 text-[12.5px]", className)}>
      <div className="flex flex-wrap items-center gap-2">
        <Cpu className="size-4 text-faint" />
        <Badge tone={tone}>{s.ready ? "Ready" : s.state === "not_installed" ? "Not installed" : s.state === "not_running" ? "Not running" : "Model not downloaded"}</Badge>
        <span className="text-muted">{s.message}</span>
      </div>
      {s.state === "not_installed" ? (
        <div className="rounded-md bg-surface-2 p-2.5 text-muted">
          Install the free Ollama engine once (in Terminal): <code className="rounded bg-surface-3 px-1 py-0.5 text-ink">{s.install_command}</code>, then press
          <Button variant="ghost" size="sm" className="ml-1" onClick={refresh}>Check again</Button>
        </div>
      ) : null}
      {s.state === "not_running" ? (
        <Button onClick={() => start.mutate()} disabled={start.isPending}>
          {start.isPending ? <Loader2 className="animate-spin" /> : <Play />}Start the AI engine
        </Button>
      ) : null}
      {!compact && s.installed ? (
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-muted" htmlFor="ai-model">Model</label>
          <Select id="ai-model" value={model} onChange={(e) => setModel(e.target.value)} className="w-56">
            {names.map((n) => {
              const info = s.suggested.find((m) => m.name === n);
              const have = s.models.includes(n);
              return <option key={n} value={n}>{n}{info ? ` (${fmtNumber(info.size_gb, 1, "international")} GB)` : ""}{have ? " · downloaded" : ""}</option>;
            })}
          </Select>
          {model && model !== s.model ? (
            <Button onClick={() => choose.mutate(model)} disabled={choose.isPending}>Use this model</Button>
          ) : null}
          {model && !s.models.includes(model) && s.running ? (
            <Button onClick={() => pull.mutate(model)} disabled={Boolean(pulling) || pull.isPending} title="Downloads the model from Ollama's library to this Mac. Only the model comes in; nothing of yours goes out.">
              <Download />Download {model}
            </Button>
          ) : null}
        </div>
      ) : null}
      {!compact ? (
        <p className="text-[11.5px] text-faint">
          {s.suggested.find((m) => m.name === model)?.note ?? ""} The model runs on this Mac (engine {s.engine}{s.version ? ` ${s.version}` : ""}); questions,
          documents and answers never leave it. {s.cloud.note}
        </p>
      ) : null}
      {s.pull ? (
        <div className="rounded-md bg-surface-2 p-2 text-[12px] text-muted">
          {s.pull.error ? <span className="text-down">Download of {s.pull.model} stopped: {s.pull.error}</span>
            : s.pull.done ? <span className="text-up">{s.pull.model} downloaded.</span>
              : (
                <span>
                  Downloading {s.pull.model}: {s.pull.status}
                  {s.pull.total ? ` · ${fmtNumber((s.pull.completed / s.pull.total) * 100, 0, "international")}% of ${fmtBytes(s.pull.total)}` : ""}
                </span>
              )}
        </div>
      ) : null}
      {err ? <div className="text-down">{err.message}</div> : null}
    </div>
  );
}

/** A small "S3" chip that names a source. */
export function SourceChip({ id, active, onClick, added }: { id: string; active?: boolean; onClick?: () => void; added?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={added ? `Source ${id} (added by the checks: the figure is in this source)` : `Show source ${id}`}
      className={cn(
        "num ml-1 inline-flex h-[18px] items-center rounded px-1 align-[1px] text-[10.5px] font-semibold",
        active ? "bg-accent text-accent-fg" : "bg-accent-soft text-accent hover:opacity-80", added && "ring-1 ring-inset ring-accent/40",
      )}
    >
      {id}
    </button>
  );
}

/** A few telling words of the sentence, to be marked on the page it opens (a line break there can split any longer phrase). */
export const markWords = (sentence: string) => [...new Set(sentence.match(/[A-Za-z]{5,}/g) ?? [])].slice(0, 6).join(" ");
