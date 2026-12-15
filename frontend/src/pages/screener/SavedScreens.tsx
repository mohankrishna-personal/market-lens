import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, History, MoreHorizontal, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { ErrorState } from "@/components/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input, Textarea } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, post, put } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import type { SavedScreen } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ConfirmDialog } from "./shared";

export function useSavedScreens() {
  return useQuery({ queryKey: ["screens"], queryFn: () => api<{ screens: SavedScreen[] }>("/api/screens") });
}

export interface ScreenDraft {
  query: string;
  columns: string[];
  sort_key: string | null;
  sort_desc: boolean;
}

/** Save the current query: update the open screen (a new version if the query changed) or save it under a new name. */
export function SaveScreenDialog({ open, onOpenChange, draft, current, onSaved }: {
  open: boolean; onOpenChange: (v: boolean) => void; draft: ScreenDraft; current: SavedScreen | null; onSaved: (s: SavedScreen) => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [asNew, setAsNew] = useState(false);
  useEffect(() => {
    if (open) {
      setName(current?.name ?? "");
      setDescription(current?.description ?? "");
      setAsNew(!current);
    }
  }, [open, current]);
  const save = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), description: description.trim() || null, ...draft };
      return current && !asNew ? put<SavedScreen>(`/api/screens/${current.id}`, body) : post<SavedScreen>("/api/screens", body);
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: ["screens"] });
      qc.invalidateQueries({ queryKey: ["screen-versions", saved.id] });
      onSaved(saved);
      onOpenChange(false);
    },
  });
  useEffect(() => {
    if (!open) save.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const updating = Boolean(current) && !asNew;
  const queryChanged = current ? current.query !== draft.query : false;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={updating ? `Update “${current?.name}”` : "Save screen"} description="Saved screens keep their query, columns and sort order.">
        <form
          className="space-y-2.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim() && draft.query.trim()) save.mutate();
          }}
        >
          <label className="block text-[12px] text-muted">
            Name
            <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="e.g. Quality compounders" className="mt-1" />
          </label>
          <label className="block text-[12px] text-muted">
            Note (optional)
            <Textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={2} placeholder="What this screen looks for" className="mt-1" />
          </label>
          <div className="num max-h-24 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-2 px-2.5 py-1.5 text-[12px] text-muted">{draft.query || "The query box is empty."}</div>
          {current ? (
            <label className="flex items-center gap-2 text-[12px] text-muted">
              <input type="checkbox" className="accent-[var(--accent)]" checked={asNew} onChange={(e) => { setAsNew(e.target.checked); if (e.target.checked && name === current.name) setName(`${current.name} (2)`); }} />
              Save as a new screen instead of updating
            </label>
          ) : null}
          {updating ? (
            <div className="text-[11.5px] text-faint">
              {queryChanged ? `The query changed, so this becomes version ${current!.version + 1}. Earlier versions stay in the history.` : `The query is unchanged; it stays at version ${current!.version}.`}
            </div>
          ) : null}
          {save.error ? <div className="rounded bg-down-soft px-2 py-1.5 text-[12px] text-down">{(save.error as Error).message}</div> : null}
          <div className="flex justify-end gap-2 pt-1">
            <Button type="button" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={!name.trim() || !draft.query.trim() || save.isPending}>{updating ? "Update" : "Save"}</Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function VersionsDialog({ screen, onOpenChange, onLoad }: { screen: SavedScreen | null; onOpenChange: (v: boolean) => void; onLoad: (query: string) => void }) {
  const versions = useQuery({
    queryKey: ["screen-versions", screen?.id],
    queryFn: () => api<{ versions: { version: number; query: string; saved_at: string }[] }>(`/api/screens/${screen!.id}/versions`),
    enabled: Boolean(screen),
  });
  return (
    <Dialog open={Boolean(screen)} onOpenChange={onOpenChange}>
      <DialogContent title={`Versions of “${screen?.name ?? ""}”`} description="Every change to the query is kept, so an old result can be reproduced.">
        {versions.isLoading ? <SkeletonRows rows={4} /> : versions.error ? <ErrorState error={versions.error} retry={() => versions.refetch()} /> : (
          <ul className="space-y-1.5">
            {(versions.data?.versions ?? []).map((v) => (
              <li key={v.version} className="rounded-lg border border-line px-2.5 py-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-semibold text-ink">
                    Version {v.version}
                    {v.version === screen?.version ? <span className="ml-1.5 rounded bg-accent-soft px-1 text-[10.5px] text-accent">current</span> : null}
                  </span>
                  <span className="text-[11.5px] text-faint">{fmtDateTime(v.saved_at)}</span>
                </div>
                <div className="num mt-1 whitespace-pre-wrap break-words text-[12px] text-muted">{v.query}</div>
                <div className="mt-1.5 flex justify-end">
                  <Button onClick={() => { onLoad(v.query); onOpenChange(false); }}>Load this version</Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** The list of my saved screens, with duplicate, version history and delete. */
export function SavedScreensList({ activeId, onOpen, onLoadQuery, onDeleted }: {
  activeId: number | null; onOpen: (s: SavedScreen) => void; onLoadQuery: (query: string) => void; onDeleted: (id: number) => void;
}) {
  const qc = useQueryClient();
  const screens = useSavedScreens();
  const [history, setHistory] = useState<SavedScreen | null>(null);
  const [doomed, setDoomed] = useState<SavedScreen | null>(null);
  const duplicate = useMutation({
    mutationFn: (id: number) => post<SavedScreen>(`/api/screens/${id}/duplicate`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["screens"] }),
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/api/screens/${id}`),
    onSuccess: (_d, id) => {
      qc.invalidateQueries({ queryKey: ["screens"] });
      onDeleted(id);
      setDoomed(null);
    },
  });
  if (screens.isLoading) return <SkeletonRows rows={5} />;
  if (screens.error) return <ErrorState error={screens.error} retry={() => screens.refetch()} />;
  const list = screens.data?.screens ?? [];
  if (!list.length) {
    return (
      <div className="px-3 py-8 text-center text-[12px] leading-relaxed text-muted">
        No saved screens yet. Write or load a query, then press <kbd className="num rounded border border-line-strong bg-surface px-1 text-[10.5px]">⌘S</kbd> to keep it.
      </div>
    );
  }
  return (
    <>
      <ul className="space-y-0.5 p-1.5">
        {list.map((s) => (
          <li key={s.id} className={cn("group flex items-start gap-1 rounded-md", s.id === activeId ? "bg-accent-soft" : "hover:bg-surface-2")}>
            <button type="button" onClick={() => onOpen(s)} className="min-w-0 flex-1 px-2 py-1.5 text-left">
              <div className={cn("truncate text-[12.5px] font-medium", s.id === activeId ? "text-accent" : "text-ink")}>{s.name}</div>
              <div className="truncate text-[11px] text-faint">{s.description || s.query}</div>
              <div className="text-[10.5px] text-faint">v{s.version} · {fmtDateTime(s.updated_at)}</div>
            </button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button type="button" aria-label={`Actions for ${s.name}`} className="mr-1 mt-1.5 rounded p-1 text-faint hover:bg-surface-3 hover:text-ink">
                  <MoreHorizontal className="size-3.5" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                <DropdownMenuItem onSelect={() => duplicate.mutate(s.id)}><Copy className="size-3.5" /> Duplicate</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setHistory(s)}><History className="size-3.5" /> Version history</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => setDoomed(s)} className="text-down"><Trash2 className="size-3.5" /> Delete</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </li>
        ))}
      </ul>
      <VersionsDialog screen={history} onOpenChange={(v) => { if (!v) setHistory(null); }} onLoad={onLoadQuery} />
      <ConfirmDialog
        open={Boolean(doomed)}
        onOpenChange={(v) => { if (!v) setDoomed(null); }}
        title={`Delete “${doomed?.name ?? ""}”?`}
        confirmLabel="Delete screen"
        busy={remove.isPending}
        onConfirm={() => doomed && remove.mutate(doomed.id)}
      >
        The screen and its version history are removed. This cannot be undone.
      </ConfirmDialog>
    </>
  );
}
