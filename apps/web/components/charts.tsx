"use client";

import { Table2 } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from "recharts";

import { Panel } from "@/components/bits";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

/** Categorical slots in fixed order. Colour follows the measure, never its rank. */
export const SERIES = { blue: "#257de0", orange: "#f47230" } as const;
const REST = "#c9d3cc";

type Col<T> = { key: keyof T & string; label: string; format?: (v: never) => string; align?: "right" };

/** Every chart can also be read as a table. */
export function ChartPanel<T extends Record<string, unknown>>({ title, note, rows, columns, children, action }: { title: string; note?: ReactNode; rows: T[]; columns: Col<T>[]; children: ReactNode; action?: ReactNode }) {
  const [table, setTable] = useState(false);
  return (
    <Panel
      title={title}
      note={note}
      action={
        <div className="flex items-center gap-2">
          {action}
          <Button size="sm" variant="ghost" aria-pressed={table} onClick={() => setTable(!table)}>
            <Table2 aria-hidden />
            {table ? "Show chart" : "Show table"}
          </Button>
        </div>
      }
    >
      {table ? <DataTable rows={rows} columns={columns} /> : children}
    </Panel>
  );
}

export function DataTable<T extends Record<string, unknown>>({ rows, columns }: { rows: T[]; columns: Col<T>[] }) {
  return (
    <div className="max-h-72 overflow-auto">
      <Table>
        <TableHeader>
          <TableRow>
            {columns.map((c) => (
              <TableHead key={c.key} className={c.align === "right" ? "text-right" : undefined}>
                {c.label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((r, i) => (
            <TableRow key={i}>
              {columns.map((c) => (
                <TableCell key={c.key} className={c.align === "right" ? "text-right tabular-nums" : undefined}>
                  {c.format ? c.format(r[c.key] as never) : String(r[c.key] ?? "")}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

const AXIS = { fontSize: 11, fill: "var(--muted-foreground)" };

function Tip({ active, payload, label, name, format, labelFormat }: Partial<TooltipContentProps<number, string>> & { name: string; format: (v: number) => string; labelFormat: (v: string) => string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border bg-popover px-3 py-2 text-xs shadow-md">
      <p className="text-muted-foreground">{labelFormat(String(label))}</p>
      <p className="mt-0.5 font-semibold tabular-nums">
        {format(Number(payload[0]?.value ?? 0))} <span className="font-normal text-muted-foreground">{name}</span>
      </p>
    </div>
  );
}

/** One measure per day. Two measures get two charts, never two axes. */
export function DailyBars({ data, dataKey, name, color, format, tick, height = 150 }: { data: Record<string, unknown>[]; dataKey: string; name: string; color: string; format: (v: number) => string; tick?: (v: number) => string; height?: number }) {
  const label = (v: string) => new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${v}T00:00:00Z`));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 6, right: 0, bottom: 0, left: 0 }} barCategoryGap={2} accessibilityLayer>
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis dataKey="day" tickFormatter={label} tick={AXIS} tickLine={false} axisLine={{ stroke: "var(--input)" }} minTickGap={40} />
        <YAxis tick={AXIS} tickLine={false} axisLine={false} width={44} tickFormatter={tick ?? format} allowDecimals={false} tickCount={4} />
        <Tooltip cursor={{ fill: "var(--muted)" }} content={(p) => <Tip {...(p as Partial<TooltipContentProps<number, string>>)} name={name} format={format} labelFormat={label} />} />
        <Bar dataKey={dataKey} fill={color} radius={[3, 3, 0, 0]} maxBarSize={14} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Ranked horizontal bars drawn in plain HTML so names wrap and stay readable at any width. */
export function RankBars({ rows, format }: { rows: { name: string; value: number; note?: string; thin?: boolean }[]; format: (v: number) => string }) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-3">
      {rows.map((r) => (
        <li key={r.name} title={`${r.name}: ${format(r.value)}${r.note ? `. ${r.note}` : ""}`}>
          <div className="flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0 truncate">{r.name}</span>
            <span className="shrink-0 tabular-nums">
              <span className="font-semibold">{format(r.value)}</span>
              {r.note && <span className="ml-2 text-xs text-muted-foreground">{r.note}</span>}
            </span>
          </div>
          <div className="mt-1.5 h-1.5 rounded-full bg-muted">
            <div className="h-full rounded-full" style={{ width: `${(r.value / max) * 100}%`, background: r.thin ? REST : SERIES.blue }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

