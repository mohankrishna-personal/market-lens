import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Card, EmptyState, ErrorState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { SkeletonRows } from "@/components/ui/skeleton";
import { api, del, post, put } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";
import type { CompanyHeader } from "@/lib/types";

export interface Note {
  id: number;
  isin: string;
  body: string;
  review_on: string | null;
  created_at: string;
  updated_at: string;
  due: boolean;
}
interface NotesPayload {
  isin: string;
  notes: Note[];
  due: number;
}

function NoteEditor({ initial, onSave, onCancel, busy, error }: {
  initial?: Note; onSave: (body: string, review: string | null) => void; onCancel?: () => void; busy: boolean; error?: string | null;
}) {
  const [body, setBody] = useState(initial?.body ?? "");
  const [review, setReview] = useState(initial?.review_on ?? "");
  return (
    <div className="space-y-2">
      <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={5} maxLength={20000} aria-label="Note"
        placeholder="Your thesis or observation: why you hold or watch it, what would change your mind, what to check next quarter…" />
      <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
        <label className="flex items-center gap-1.5 text-muted">
          Review on
          <Input type="date" value={review} onChange={(e) => setReview(e.target.value)} className="h-7 w-40" aria-label="Review date" />
        </label>
        <span className="text-[11.5px] text-faint">Optional: the note is marked "review due" from that day.</span>
        <div className="ml-auto flex gap-2">
          {onCancel ? <Button variant="ghost" onClick={onCancel}>Cancel</Button> : null}
          <Button variant="primary" disabled={!body.trim() || busy} onClick={() => onSave(body, review || null)}>Save note</Button>
        </div>
      </div>
      {error ? <div className="text-[12px] text-down">{error}</div> : null}
    </div>
  );
}

/** My notes on this company: dated, editable, with an optional review date. Kept on this Mac and in the backup. */
export function NotesTab({ head }: { head: CompanyHeader }) {
  const qc = useQueryClient();
  const key = ["notes", head.isin];
  const q = useQuery({ queryKey: key, queryFn: () => api<NotesPayload>(`/api/company/${head.isin}/notes`) });
  const set = (d: NotesPayload) => qc.setQueryData(key, d);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<number | null>(null);
  const add = useMutation({
    mutationFn: (v: { body: string; review_on: string | null }) => post<NotesPayload>(`/api/company/${head.isin}/notes`, v),
    onSuccess: (d) => {
      set(d);
      setAdding(false);
    },
  });
  const edit = useMutation({
    mutationFn: (v: { id: number; body: string; review_on: string | null }) => put<NotesPayload>(`/api/notes/${v.id}`, { body: v.body, review_on: v.review_on }),
    onSuccess: (d) => {
      set(d);
      setEditing(null);
    },
  });
  const remove = useMutation({ mutationFn: (id: number) => del<NotesPayload>(`/api/notes/${id}`), onSuccess: (d) => {
    set(d);
    setConfirm(null);
  } });
  if (q.isLoading) return <SkeletonRows rows={4} />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const notes = q.data?.notes ?? [];
  return (
    <div className="mx-auto max-w-[860px] space-y-3">
      <Card
        title={`My notes on ${head.name}`}
        right={
          <>
            {q.data?.due ? <Badge tone="warn"><BellRing className="size-3" />{q.data.due} review{q.data.due === 1 ? "" : "s"} due</Badge> : null}
            {!adding ? <Button variant="primary" onClick={() => setAdding(true)}><Plus />New note</Button> : null}
          </>
        }
      >
        {adding ? (
          <NoteEditor busy={add.isPending} error={add.isError ? (add.error as Error).message : null}
            onCancel={() => setAdding(false)} onSave={(body, review_on) => add.mutate({ body, review_on })} />
        ) : notes.length ? null : (
          <EmptyState title="No notes yet">Write down why you own or watch this company, and set a review date to be reminded to check the thesis.</EmptyState>
        )}
      </Card>
      {notes.map((n) => (
        <Card key={n.id} className={n.due ? "border-warn" : undefined}
          title={<span className="font-normal text-muted">Written {fmtDateTime(n.created_at)}{n.updated_at !== n.created_at ? ` · edited ${fmtDateTime(n.updated_at)}` : ""}</span>}
          right={
            <>
              {n.review_on ? <Badge tone={n.due ? "warn" : "neutral"}>{n.due ? "Review due since" : "Review on"} {fmtDate(n.review_on)}</Badge> : null}
              <Button variant="ghost" size="icon" title="Edit" aria-label="Edit note" onClick={() => setEditing(n.id)}><Pencil /></Button>
              {confirm === n.id ? (
                <span className="flex items-center gap-1">Delete?<Button variant="danger" onClick={() => remove.mutate(n.id)}>Delete</Button><Button variant="ghost" onClick={() => setConfirm(null)}>Keep</Button></span>
              ) : <Button variant="ghost" size="icon" title="Delete" aria-label="Delete note" onClick={() => setConfirm(n.id)}><Trash2 /></Button>}
            </>
          }
        >
          {editing === n.id ? (
            <NoteEditor initial={n} busy={edit.isPending} error={edit.isError ? (edit.error as Error).message : null}
              onCancel={() => setEditing(null)} onSave={(body, review_on) => edit.mutate({ id: n.id, body, review_on })} />
          ) : (
            <div className="whitespace-pre-wrap text-[13px] leading-relaxed text-ink">{n.body}</div>
          )}
        </Card>
      ))}
      <p className="text-[11.5px] text-faint">Notes are personal: they stay on this Mac and are included in Settings → Backup. Trade plans with entry, stop and target belong in the Journal.</p>
    </div>
  );
}
