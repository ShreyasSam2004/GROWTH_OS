"use client";

import { AlertTriangle, Check, CircleDashed, ExternalLink, FlaskConical, KeyRound } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { Field, Load, PageHead, Tag } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, useAction, useApi } from "@/lib/api";
import { ago, inr, num } from "@/lib/format";

type Item = {
  key: string; name: string; category: string; purpose: string; permissions: string[]; docs: string; status: string; has_credentials: boolean; needs_credentials: boolean; config: Record<string, string>;
  last_tested_at: string | null; last_error: string; usage: number; cost: string; unit_cost: number; fields: { key: string; label: string; secret: boolean; required: boolean; help: string }[];
};

function State({ i }: { i: Item }) {
  const map: Record<string, React.ReactNode> = {
    simulated: <Tag icon={FlaskConical}>Simulated</Tag>,
    ready: <Tag tone="good" icon={Check}>Ready</Tag>,
    connected: <Tag tone="good" icon={Check}>Connected</Tag>,
    untested: <Tag tone="wait" icon={CircleDashed}>Not tested yet</Tag>,
    error: <Tag tone="bad" icon={AlertTriangle}>Not working</Tag>,
    not_connected: <Tag icon={CircleDashed}>Not connected</Tag>,
    server_setting: <Tag tone="wait" icon={KeyRound}>Needs a server key</Tag>,
  };
  return map[i.status] ?? <Tag>{i.status}</Tag>;
}

export function Integrations() {
  const { demo } = useApp();
  const q = useApi<Item[]>("/integrations");
  return (
    <>
      <PageHead
        title="Integrations"
        note={
          demo
            ? "This is a demo workspace, so every service below is simulated and nothing leaves GrowthOS. You can still save and test real credentials here. They are only used in a live workspace."
            : "Connect the accounts you want the agent to use. It only plans around what is connected."
        }
      />
      <Load query={q} rows={8}>
        {(items) => (
          <div className="space-y-8">
            {Object.entries(Object.groupBy(items, (i) => i.category)).map(([category, list]) => (
              <section key={category}>
                <h2 className="mb-3 text-[1.05rem] font-semibold">{category}</h2>
                <ul className="divide-y rounded-xl border bg-card">
                  {list!.map((i) => (
                    <Row key={i.key} i={i} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Load>
    </>
  );
}

function Row({ i }: { i: Item }) {
  const { can, demo } = useApp();
  const [open, setOpen] = useState(false);
  const admin = can("settings");
  const test = useAction(() => api<{ ok: boolean; message: string }>(`/integrations/${i.key}/test`, { method: "POST" }));
  return (
    <li className="grid gap-x-8 gap-y-3 p-5 md:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_15rem]">
      <div>
        <p className="flex flex-wrap items-center gap-2 font-medium">
          {i.name}
          <State i={i} />
        </p>
        <p className="mt-0.5 text-sm text-muted-foreground">{i.purpose}</p>
        {(test.data || i.last_error) && <p className={`mt-1.5 text-sm ${(test.data?.ok ?? false) ? "text-primary" : "text-destructive"}`}>{test.data?.message ?? i.last_error}</p>}
        {i.last_tested_at && <p className="mt-0.5 text-xs text-muted-foreground">Tested {ago(i.last_tested_at)}</p>}
      </div>
      <div className="text-xs text-muted-foreground">
        <p className="font-medium text-foreground">What it needs</p>
        {i.permissions.length > 5 ? (
          <p className="mt-0.5 break-words">{i.permissions.join(", ")}</p>
        ) : (
          <ul className="mt-0.5 space-y-0.5">
            {i.permissions.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <p className="mt-2 tabular-nums">
          Last 30 days: {num(i.usage)} {demo ? "simulated calls" : "calls"}
          {Number(i.cost) > 0 && `, about ${inr(i.cost)}`}
        </p>
      </div>
      <div className="flex items-start gap-1 md:justify-end">
        <Button size="sm" variant="ghost" nativeButton={false} render={<a href={i.docs} target="_blank" rel="noreferrer" />}>
          Guide
          <ExternalLink aria-hidden />
        </Button>
        {admin && i.has_credentials && (
          <Button size="sm" variant="outline" onClick={() => test.mutate()} disabled={test.isPending}>
            {test.isPending ? "Testing…" : "Test"}
          </Button>
        )}
        {admin && i.key === "meta_ads" && !demo && (
          <Button size="sm" variant={i.has_credentials ? "outline" : "default"} nativeButton={false} render={<Link href="/social?tab=account" />}>
            {i.has_credentials ? "Manage" : "Connect"}
          </Button>
        )}
        {admin && i.needs_credentials && (
          <Button size="sm" variant={i.has_credentials || demo || i.key === "meta_ads" ? "outline" : "default"} onClick={() => setOpen(true)}>
            {i.key === "meta_ads" ? "Use a token" : i.has_credentials ? "Edit" : "Connect"}
          </Button>
        )}
      </div>
      {open && <Credentials i={i} close={() => setOpen(false)} test={() => test.mutate()} />}
    </li>
  );
}

function Credentials({ i, close, test }: { i: Item; close: () => void; test: () => void }) {
  const save = useAction((body: Record<string, FormDataEntryValue>) => api(`/integrations/${i.key}`, { method: "PUT", body }), { success: "Saved. Testing the connection.", onSuccess: () => (close(), test()) });
  const remove = useAction(() => api(`/integrations/${i.key}`, { method: "DELETE" }), { success: `${i.name} disconnected`, onSuccess: close });
  return (
    <Dialog open onOpenChange={(o) => !o && close()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{i.has_credentials ? `Edit ${i.name}` : `Connect ${i.name}`}</DialogTitle>
          <DialogDescription>Secrets are encrypted before they are stored and are never shown again.</DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate(Object.fromEntries(new FormData(e.currentTarget)));
          }}
        >
          {i.fields.map((f) => (
            <Field key={f.key} label={f.required ? f.label : `${f.label} (optional)`} htmlFor={`i-${f.key}`} hint={f.help}>
              <Input id={`i-${f.key}`} name={f.key} type={f.secret ? "password" : "text"} autoComplete="off" required={f.required && !(f.secret && i.has_credentials)} defaultValue={f.secret ? "" : (i.config[f.key] ?? "")} placeholder={f.secret && i.has_credentials ? "Saved. Leave blank to keep it." : ""} />
            </Field>
          ))}
          <DialogFooter>
            {i.has_credentials && (
              <Button type="button" variant="destructive" className="sm:mr-auto" disabled={remove.isPending} onClick={() => remove.mutate()}>
                Disconnect
              </Button>
            )}
            <Button type="submit" disabled={save.isPending}>
              Save and test
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
