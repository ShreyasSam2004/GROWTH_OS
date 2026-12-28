import { describe, expect, it } from "vitest";

import { ago, dateKey, inr, plural, sourceName, words } from "@/lib/format";

describe("money", () => {
  it("groups in lakhs and hides paise", () => {
    expect(inr("4125000.00")).toBe("₹41,25,000");
    expect(inr(null)).toBe("₹0");
  });
});

describe("ago", () => {
  const now = "2026-12-28T12:00:00Z";
  it("counts from the clock it is given, so demo time works", () => {
    expect(ago("2026-12-28T11:59:40Z", now)).toBe("just now");
    expect(ago("2026-12-28T09:00:00Z", now)).toBe("3 h ago");
    expect(ago("2026-12-26T12:00:00Z", now)).toBe("2 d ago");
  });
  it("shows a date for older and for future moments", () => {
    expect(ago("2026-11-01T12:00:00Z", now)).toBe("1 Nov");
    expect(ago("2026-12-30T04:30:00Z", now)).toContain("30 Dec");
  });
});

it("uses the business day in India, not the browser's", () => {
  expect(dateKey("2026-12-27T19:00:00Z")).toBe("2026-12-28");
});

it("names our own sources and leaves providers as they are", () => {
  expect(sourceName("meta_lead_form")).toBe("Facebook or Instagram form");
  expect(sourceName("Company website")).toBe("Company website");
  expect(words("no_show")).toBe("No show");
  expect(plural(1, "email reply", "email replies")).toBe("1 email reply");
});
