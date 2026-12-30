import { expect, it } from "vitest";

import { shown } from "@/components/schema-form";
import { grouped } from "@/components/social";
import { waitingFor } from "@/lib/media-jobs";
import type { PlannedPost, SocialPost } from "@/lib/types";

const post = (x: Partial<PlannedPost>): PlannedPost => ({ id: "1", platform: "facebook", format: "image", text: "", media_id: null, alt_text: "", at: "", ...x });

it("finds every order an approval still waits for, once", () => {
  expect(waitingFor({ posts: [post({ media_job: "a" }), post({ media_job: "a" }), post({ media_id: "m" }), post({ media_job: "b" })] })).toEqual(["a", "b"]);
  expect(waitingFor({ content: { media_id: "m", media_job: "", variants: [{ media_id: "", media_job: "c" }] } })).toEqual(["c"]);
  expect(waitingFor({})).toEqual([]);
});

it("asks what the picture shows only when AI makes it", () => {
  expect(shown("scene", { template: "ai" })).toBe(true);
  expect(shown("scene", { template: "statement" })).toBe(false);
  expect(shown("scene", { sound: "" })).toBe(true); // a video always has one
  expect(shown("take", { template: "ai" })).toBe(false);
});

it("keeps two posts apart while their pictures are being made", () => {
  const p = (id: string, job: string) => ({ id, campaign_id: "c", scheduled_at: "t", format: "image", media_id: null, media_job_id: job, caption: "Same" }) as SocialPost;
  expect(grouped([p("1", "a"), p("2", "a"), p("3", "b")]).map((g) => g.posts.length)).toEqual([2, 1]);
});
