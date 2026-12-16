import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, RefreshCw, ShieldCheck, Smartphone } from "lucide-react";
import { useEffect, useState } from "react";
import { Card } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { api, ApiError, forgetPhone, isPhoneDoor, post, put } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { AuthImage } from "@/pages/documents/shared";

export interface PhoneStatus {
  enabled: boolean;
  keep_awake: boolean;
  listening: boolean;
  port: number | null;
  error: string | null;
  paired_key: boolean;
  addresses: { host: string; kind: string; url: string }[];
  clients: { ip: string; device: string; last_seen: number; requests: number }[];
  locked: { ip: string; until: number }[];
  awake: boolean;
  blocked: string[];
}

function ago(seconds: number): string {
  const s = Math.max(0, Date.now() / 1000 - seconds);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** Settings → Phone access (decision 94): open Market Lens in the phone's browser over the home Wi-Fi. */
export function PhoneAccessCard() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["phone"],
    queryFn: () => api<PhoneStatus>("/api/phone"),
    refetchInterval: (query) => (query.state.data?.listening ? 5000 : false),
    retry: false,
  });
  const set = (d: PhoneStatus) => qc.setQueryData(["phone"], d);
  const toggle = useMutation({ mutationFn: (body: { enabled: boolean; keep_awake?: boolean }) => put<PhoneStatus>("/api/phone", body), onSuccess: set });
  const reset = useMutation({ mutationFn: () => post<PhoneStatus>("/api/phone/reset-key"), onSuccess: set });
  const [host, setHost] = useState("");
  const [confirmReset, setConfirmReset] = useState(false);
  const [copied, setCopied] = useState(false);
  const s = q.data;
  useEffect(() => {
    if (s?.addresses.length && !s.addresses.some((a) => a.host === host)) setHost(s.addresses[0].host);
  }, [s, host]);

  if (isPhoneDoor() || (q.error instanceof ApiError && q.error.status === 403)) {
    return (
      <Card title="Phone access" right={<span>You are on a phone</span>}>
        <div className="space-y-2 text-[12.5px] text-muted">
          <p>Phone access is managed on the Mac (Settings → Phone access there). This phone stays paired until its key is reset on the Mac.</p>
          <Button onClick={() => { forgetPhone(); window.location.reload(); }}><Smartphone />Forget this phone</Button>
        </div>
      </Card>
    );
  }

  const copyLink = async () => {
    const r = await api<{ url: string }>(`/api/phone/link?host=${encodeURIComponent(host)}`);
    await navigator.clipboard.writeText(r.url);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  return (
    <div id="phone" className="scroll-mt-4">
      <Card title="Phone access" right={<span>Open Market Lens in your phone's browser over your home Wi-Fi</span>}>
        <div className="space-y-3 text-[12.5px]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="font-medium text-ink">Allow my phone to open Market Lens</div>
              <div className="text-[11.5px] text-muted">Off unless you turn it on. Only a phone that scanned the code below can use it.</div>
            </div>
            <Switch checked={Boolean(s?.enabled)} onCheckedChange={(v) => toggle.mutate({ enabled: v })} label="Allow phone access" />
          </div>
          {toggle.isError ? <div className="text-down">{(toggle.error as Error).message}</div> : null}
          {s?.error ? <div className="text-down">Phone access could not start: {s.error}</div> : null}

          {s?.listening ? (
            <>
              <div className="grid gap-4 md:grid-cols-[auto_minmax(0,1fr)]">
                <div className="flex flex-col items-center gap-1.5">
                  <AuthImage key={`${host}-${s.paired_key}-${reset.data ? "r" : ""}`} path={`/api/phone/qr.svg?host=${encodeURIComponent(host)}`} alt="Pairing code for your phone"
                    className="size-[188px] rounded-lg border border-line bg-white p-1" />
                  <span className="text-[11px] text-faint">Scan with the phone's camera</span>
                </div>
                <div className="space-y-2.5">
                  <ol className="list-decimal space-y-1 pl-4 text-muted">
                    <li>Connect the phone to the same Wi-Fi as this Mac.</li>
                    <li>Scan the code with the phone's camera and open the link. Market Lens opens in the phone's browser and remembers the key.</li>
                    <li>Optional: use the browser's Share → <span className="text-ink">Add to Home Screen</span> for an app icon.</li>
                  </ol>
                  <label className="flex flex-wrap items-center gap-2 text-muted">
                    Address in the code
                    <Select value={host} onChange={(e) => setHost(e.target.value)} className="w-auto max-w-full" aria-label="Address in the code">
                      {s.addresses.map((a) => <option key={a.host} value={a.host}>{a.host} ({a.kind})</option>)}
                    </Select>
                  </label>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button onClick={() => void copyLink()} title="The link contains the key: send it only to yourself">
                      <Copy />{copied ? "Copied" : "Copy the pairing link"}
                    </Button>
                    <span className="text-[11.5px] text-faint">It contains the key: treat it like a password.</span>
                  </div>
                  <div className="text-[11.5px] text-muted">
                    Addresses: {s.addresses.map((a) => a.url).join(" · ")}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-2.5">
                <div className="min-w-0">
                  <div className="font-medium text-ink">Keep this Mac awake while phone access is on</div>
                  <div className="text-[11.5px] text-muted">The phone can only reach the app while the Mac is awake and Market Lens is open. The screen can still turn off.</div>
                </div>
                <Switch checked={s.keep_awake} onCheckedChange={(v) => toggle.mutate({ enabled: true, keep_awake: v })} label="Keep this Mac awake" />
              </div>

              <div className="border-t border-line pt-2.5">
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="font-medium text-ink">Devices that used it</span>
                  {confirmReset ? (
                    <span className="flex items-center gap-1 text-[12px]">
                      Every phone will have to scan the new code.
                      <Button variant="danger" onClick={() => { reset.mutate(); setConfirmReset(false); }}>Forget all phones</Button>
                      <Button variant="ghost" onClick={() => setConfirmReset(false)}>Keep</Button>
                    </span>
                  ) : (
                    <Button variant="ghost" onClick={() => setConfirmReset(true)} title="Make a new key: phones paired so far stop working until they scan the new code">
                      <RefreshCw />Forget all phones
                    </Button>
                  )}
                </div>
                {s.clients.length ? (
                  <ul className="divide-y divide-line">
                    {s.clients.map((c) => (
                      <li key={c.ip} className="flex flex-wrap items-center gap-2 py-1.5 text-[12px]">
                        <Smartphone className="size-3.5 text-faint" />
                        <span className="text-ink">{c.device}</span>
                        <span className="num text-faint">{c.ip}</span>
                        <span className="ml-auto text-muted">{ago(c.last_seen)} · {fmtNumber(c.requests, 0)} requests</span>
                      </li>
                    ))}
                  </ul>
                ) : <div className="text-[12px] text-muted">No phone has connected since the app started.</div>}
                {s.locked.length ? (
                  <div className="mt-1 text-[12px] text-warn">Refused for 10 minutes after repeated wrong keys: {s.locked.map((l) => l.ip).join(", ")}.</div>
                ) : null}
              </div>
            </>
          ) : null}

          <div className="flex gap-2 rounded-md bg-surface-2 px-3 py-2 text-[11.5px] text-muted">
            <ShieldCheck className="mt-0.5 size-4 shrink-0 text-up" />
            <div className="space-y-1">
              <p>
                Every request from a phone must carry the pairing key, which is kept in this Mac's Keychain. Wrong keys are counted and
                refused after 20 tries. From a phone you cannot do: {s?.blocked.join("; ") ?? "backup and restore; these settings"}.
              </p>
              <p>
                The connection is not encrypted on your network, so use it on your own home Wi-Fi only. Away from home, install the free
                Tailscale app on this Mac and the phone: its address then appears above, and Tailscale encrypts the traffic.
              </p>
              <p>The first time, macOS may ask whether to accept incoming connections for "python": click Allow, or phones cannot connect.</p>
            </div>
          </div>
          {s?.listening ? (
            <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted">
              <Badge tone="up">On</Badge> listening on port {s.port}{s.awake ? " · keeping the Mac awake" : ""}
            </div>
          ) : null}
        </div>
      </Card>
    </div>
  );
}
