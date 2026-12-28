"use client";

import { ArrowLeft, ExternalLink, Pencil, Send } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { useApp } from "@/components/app-context";
import { ApprovalCard } from "@/components/approvals";
import { Failed, Field, Load, Loading, NativeSelect, Panel, Status } from "@/components/bits";
import { ContentPreview } from "@/components/content-preview";
import { blank, SchemaForm, type Schema } from "@/components/schema-form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api, useAction, useApi } from "@/lib/api";
import { plural } from "@/lib/format";
import type { Approval, LandingPage } from "@/lib/types";

import type { CampaignList } from "../../campaigns";

export function PageEditor({ id }: { id: string | null }) {
  const list = useApi<CampaignList>("/campaigns");
  return (
    <>
      <Link href="/campaigns" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground underline-offset-4 hover:underline">
        <ArrowLeft className="size-3.5" aria-hidden />
        Campaigns
      </Link>
      {id ? (
        <Load query={list} rows={6}>
          {(d) => {
            const page = d.pages.find((p) => p.id === id);
            return page ? <Existing page={page} /> : <Failed error={{ message: "This page was not found. It may have been removed." }} />;
          }}
        </Load>
      ) : (
        <Form />
      )}
    </>
  );
}

function Existing({ page }: { page: LandingPage }) {
  const { can } = useApp();
  const [editing, setEditing] = useState(false);
  const approvals = useApi<Approval[]>("/approvals?status=pending");
  const pending = approvals.data?.find((a) => a.subject_id === page.id);
  const submit = useAction(() => api(`/pages/${page.id}/submit`, { method: "POST" }), { success: "Ready for approval" });
  if (editing) return <Form page={page} done={() => setEditing(false)} />;
  return (
    <>
      <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-[1.65rem] leading-tight font-semibold tracking-[-0.02em]">{page.title}</h1>
          <p className="mt-1.5 flex items-center gap-3 text-sm text-muted-foreground tabular-nums">
            <Status value={page.status} />
            {plural(page.views, "visit")}, {plural(page.enquiries, "enquiry", "enquiries")}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {page.status === "published" && (
            <Button variant="outline" nativeButton={false} render={<a href={page.url} target="_blank" rel="noreferrer" />}>
              <ExternalLink aria-hidden />
              Open page
            </Button>
          )}
          {can("campaigns") && (
            <Button variant="outline" onClick={() => setEditing(true)}>
              <Pencil aria-hidden />
              Edit
            </Button>
          )}
          {can("campaigns") && page.status === "draft" && !pending && (
            <Button onClick={() => submit.mutate()} disabled={submit.isPending}>
              <Send aria-hidden />
              Send for approval
            </Button>
          )}
        </div>
      </header>
      {pending ? (
        <ApprovalCard a={pending} open />
      ) : (
        <Panel title="Content">
          <ContentPreview channel="landing_page" content={page.content} />
        </Panel>
      )}
    </>
  );
}

function Form({ page, done }: { page?: LandingPage; done?: () => void }) {
  const router = useRouter();
  const schema = useApi<Schema>("/content-schema/landing_page");
  const inner = schema.data?.$defs?.PageContent;
  const [title, setTitle] = useState(page?.title ?? "");
  const [language, setLanguage] = useState(page?.language ?? "en");
  const [content, setContent] = useState<Record<string, unknown> | null>(page?.content ?? null);
  const value = content ?? (inner ? (blank(inner, schema.data?.$defs) as Record<string, unknown>) : null);
  const save = useAction(() => api<LandingPage>(page ? `/pages/${page.id}` : "/pages", { method: page ? "PUT" : "POST", body: { title, language, content: value } }), {
    success: "Saved as a draft",
    onSuccess: (r) => (done ? done() : router.replace(`/campaigns/pages/${r.id}`)),
  });
  return (
    <form
      className="grid max-w-3xl gap-5 rounded-xl border bg-card p-5"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div>
        <h1 className="text-xl font-semibold">{page ? "Edit page" : "New page"}</h1>
        {page?.status === "published" && <p className="mt-1 text-sm text-attention">Saving takes the page offline until the new version is approved.</p>}
      </div>
      <div className="grid gap-4 sm:grid-cols-[1fr_10rem]">
        <Field label="Title" htmlFor="p-title" hint="Shown in browser tabs and search results. Sets the web address of a new page.">
          <Input id="p-title" value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} maxLength={120} />
        </Field>
        <Field label="Language" htmlFor="p-lang">
          <NativeSelect id="p-lang" value={language} onChange={(e) => setLanguage(e.target.value as "en")}>
            <option value="en">English</option>
            <option value="ta">தமிழ்</option>
          </NativeSelect>
        </Field>
      </div>
      {inner && value ? <SchemaForm schema={inner} defs={schema.data?.$defs} value={value} onChange={setContent} /> : <Loading rows={4} />}
      <div className="flex gap-2">
        <Button type="submit" disabled={save.isPending || !value}>
          Save draft
        </Button>
        <Button type="button" variant="ghost" onClick={() => (done ? done() : router.push("/campaigns"))}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
