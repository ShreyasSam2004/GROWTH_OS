"use client";

import { Upload } from "lucide-react";
import { useRef, useState } from "react";

import { Field, NativeSelect } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, useAction } from "@/lib/api";
import { plural } from "@/lib/format";

type Result = { created: number; merged: number; errors: { row: number; message: string }[]; error_count: number };

export function ImportCustomers({ existing: initial = false, label = "Import" }: { existing?: boolean; label?: string }) {
  const [open, setOpen] = useState(false);
  const [type, setType] = useState("b2c");
  const [existing, setExisting] = useState(initial);
  const [agreed, setAgreed] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const run = useAction((form: FormData) => api<Result>(`/leads/import?type=${type}&existing=${existing}&agreed=${agreed}`, { form }));
  const r = run.data;
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) run.reset();
      }}
    >
      <DialogTrigger render={<Button variant="outline" />}>
        <Upload aria-hidden />
        {label}
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Import from a spreadsheet</DialogTitle>
          <DialogDescription>Save it as CSV with a header row. A “name” column is required. We also read email, phone, website, address, area, city, category and notes. People you already have are updated, not duplicated.</DialogDescription>
        </DialogHeader>
        {r ? (
          <div className="space-y-3">
            <p className="font-medium">
              {plural(r.created, "customer")} added, {r.merged} matched to existing records.
            </p>
            {r.error_count > 0 && (
              <div>
                <p className="text-destructive">{plural(r.error_count, "row")} could not be imported:</p>
                <ul className="mt-1 max-h-40 overflow-auto text-muted-foreground">
                  {r.errors.map((e) => (
                    <li key={e.row}>
                      Row {e.row}: {e.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <DialogFooter>
              <Button onClick={() => setOpen(false)}>Done</Button>
            </DialogFooter>
          </div>
        ) : (
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              const f = file.current?.files?.[0];
              if (!f) return;
              const form = new FormData();
              form.set("file", f);
              run.mutate(form);
            }}
          >
            <Field label="CSV file" htmlFor="csv" hint="Up to 5,000 rows">
              <Input id="csv" ref={file} type="file" accept=".csv,text/csv" required />
            </Field>
            <Field label="Rows without a type are" htmlFor="csv-type">
              <NativeSelect id="csv-type" value={type} onChange={(e) => setType(e.target.value)}>
                <option value="b2c">Individuals</option>
                <option value="b2b">Businesses</option>
              </NativeSelect>
            </Field>
            <label className="flex items-start gap-2.5 text-sm">
              <Checkbox className="mt-0.5" checked={existing} onCheckedChange={(v) => setExisting(v === true)} />
              <span>
                These are existing customers
                <span className="block text-xs text-muted-foreground">They are added as won, so they are not contacted as new prospects.</span>
              </span>
            </label>
            <label className="flex items-start gap-2.5 text-sm">
              <Checkbox className="mt-0.5" checked={agreed} onCheckedChange={(v) => setAgreed(v === true)} />
              <span>
                They agreed to get emails from us
                <span className="block text-xs text-muted-foreground">Individuals are only emailed if they agreed. Tick this only if everyone in the file did. Anyone who opted out stays opted out.</span>
              </span>
            </label>
            <DialogFooter>
              <Button type="submit" disabled={run.isPending}>
                {run.isPending ? "Importing…" : "Import"}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
