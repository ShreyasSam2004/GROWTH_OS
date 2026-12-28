import { describe, expect, it } from "vitest";

import type { RunEvent } from "@/lib/types";
import { mergeEvents, steps } from "@/lib/use-run";

let seq = 0;
const ev = (type: string, title: string, data: Record<string, unknown> = {}, detail = ""): RunEvent => ({ seq: ++seq, type, title, detail, data, created_at: "2026-12-28T10:00:00Z" });

describe("mergeEvents", () => {
  it("drops duplicates from a resumed stream and keeps order", () => {
    const [a, b, c] = [ev("message", "a"), ev("message", "b"), ev("message", "c")];
    expect(mergeEvents([a, b], [c, b]).map((e) => e.title)).toEqual(["a", "b", "c"]);
  });
});

describe("steps", () => {
  it("folds repeated work into one step and keeps every finding", () => {
    const out = steps([
      ev("tool_start", "Finding businesses", { tool: "find" }), ev("progress", "Found 8 factories"), ev("tool_end", "", { tool: "find", ok: true }),
      ev("tool_start", "Finding businesses", { tool: "find" }), ev("progress", "Found 8 hotels"), ev("tool_end", "", { tool: "find", ok: true }),
    ]);
    expect(out).toHaveLength(1);
    expect(out[0].notes.map((n) => n.title)).toEqual(["Found 8 factories", "Found 8 hotels"]);
    expect(out[0].state).toBe("done");
  });
  it("marks failed and unfinished work", () => {
    const failed = steps([ev("tool_start", "Reading", { tool: "x" }), ev("tool_end", "", { tool: "x", ok: false })]);
    expect(failed[0].state).toBe("error");
    expect(steps([ev("tool_start", "Reading", { tool: "x" })])[0].state).toBe("running");
  });
  it("leaves plan updates out", () => {
    expect(steps([ev("tool_start", "Plan", { tool: "update_plan" })])).toHaveLength(0);
  });
});
