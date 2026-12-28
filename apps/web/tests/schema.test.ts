import { expect, it } from "vitest";

import { blank, type Schema } from "@/components/schema-form";

it("starts a new item in the shape the server expects", () => {
  const schema: Schema = {
    type: "object", $defs: { Post: { type: "object", properties: { platform: { enum: ["facebook", "x"] }, text: { type: "string" } } } },
    properties: { posts: { type: "array", minItems: 1, items: { $ref: "#/$defs/Post" } }, days: { type: "integer", minimum: 2 }, on: { type: "boolean" }, tone: { type: "string", default: "Warm" } },
  };
  expect(blank(schema)).toEqual({ posts: [{ platform: "facebook", text: "" }], days: 2, on: false, tone: "Warm" });
});
