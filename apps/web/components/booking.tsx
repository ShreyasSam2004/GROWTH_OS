"use client";

import { CalendarPlus } from "lucide-react";
import { useState } from "react";

import { Empty, Field, Load } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { api, useAction, useApi } from "@/lib/api";
import { cn } from "cn";

type Slot = { start: string; label: string };

export function BookVisit({ leadId, name }: { leadId: string; name: string }) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const slots = useApi<Slot[]>(open ? "/slots?days=10" : null);
  const book = useAction(() => api("/appointments", { body: { lead_id: leadId, start, notes } }), {
    success: "Booked",
    onSuccess: () => setOpen(false),
  });
  const days = Object.entries(Object.groupBy(slots.data ?? [], (s) => s.label.slice(0, s.label.lastIndexOf(","))));
  return (
    <Dialog open={open} onOpenChange={(o) => (setOpen(o), setStart(null))}>
      <DialogTrigger render={<Button variant="outline" />}>
        <CalendarPlus aria-hidden />
        Book a visit
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Book a visit with {name}</DialogTitle>
          <DialogDescription>Only free times inside your working hours are shown.</DialogDescription>
        </DialogHeader>
        <Load query={slots} rows={3}>
          {() =>
            days.length ? (
              <div className="max-h-72 space-y-4 overflow-y-auto pr-1">
                {days.map(([d, list]) => (
                  <div key={d}>
                    <p className="mb-1.5 text-sm font-medium">{d}</p>
                    <div className="flex flex-wrap gap-1.5">
                      {list?.map((s) => (
                        <button key={s.start} type="button" aria-pressed={start === s.start} onClick={() => setStart(s.start)} className={cn("rounded-md border px-2.5 py-1.5 text-xs tabular-nums outline-none focus-visible:ring-3 focus-visible:ring-ring/50", start === s.start ? "border-primary bg-primary text-primary-foreground" : "hover:bg-muted")}>
                          {s.label.slice(s.label.lastIndexOf(",") + 2)}
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <Empty title="No free times in the next ten days">Change your working hours in Settings to open more.</Empty>
            )
          }
        </Load>
        <Field label="Notes for the visit" htmlFor="visit-notes">
          <Textarea id="visit-notes" value={notes} maxLength={1000} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <DialogFooter>
          <Button disabled={!start || book.isPending} onClick={() => book.mutate()}>
            {book.isPending ? "Booking…" : "Book this time"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
