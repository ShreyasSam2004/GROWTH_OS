import { expect, test, type Page } from "@playwright/test";

/** The agent works on one thing at a time, so these take turns and wait for work started by other tests. */
test.describe.configure({ mode: "serial" });

/** Uses the seeded demo workspace: python -m growthos.seed --if-missing */
async function open(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@example.com");
  await page.getByLabel("Password").fill("demo-growthos");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByRole("link", { name: "Email marketing" }).click();
}

async function prepare(page: Page, request: string) {
  await page.getByLabel("Tell the agent who to email").fill(request);
  await expect(async () => {
    const answer = page.waitForResponse((r) => r.url().endsWith("/email/requests"), { timeout: 30_000 });
    await page.getByRole("button", { name: "Prepare emails" }).click({ timeout: 2_000 });
    expect((await answer).status()).toBe(200);
  }).toPass({ timeout: 90_000 });
}

test("the owner asks for new customers, checks the emails and approves them", async ({ page }) => {
  await open(page);
  await prepare(page, "Find 3 new hotels in Chennai and offer them a free site visit");

  const card = page.getByRole("region", { name: "3 emails ready to check" }).first();
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(card.getByText("New hotels in Chennai", { exact: true })).toBeVisible();
  const first = await card.getByText(/^To /).textContent();
  await card.getByRole("button", { name: "Next email" }).click();
  await expect(card.getByText(/^To /)).not.toHaveText(first!);
  await card.getByRole("button", { name: "Send me a test" }).click();
  await expect(page.getByText(/Test simulated/)).toBeVisible();
  await card.getByRole("button", { name: "Approve and send 3" }).click();

  const row = page.getByRole("row", { name: /New hotels in Chennai/ }).first();
  await expect(row.getByText(/follow-ups waiting/)).toBeVisible({ timeout: 30_000 });
  await expect(row.getByRole("cell").nth(1)).toHaveText("3");
});

test("the owner's own words are planned, corrected and repeated", async ({ page }) => {
  const words = `Our office moves to Adyar this month ${Date.now().toString(36)}`;
  await open(page);
  await prepare(page, "Find 20 homeowners in Adyar and email them");
  await expect(page.getByRole("alert").getByText(/do not look up private people/)).toBeVisible({ timeout: 30_000 });

  await prepare(page, `Email our customers tomorrow at 9 am: ${words}`);
  const card = page.getByRole("region", { name: /ready to check/ }).filter({ hasText: words });
  await expect(card.getByText(/9:00 am/i)).toBeVisible({ timeout: 30_000 });

  await card.getByRole("button", { name: "Edit" }).click();
  const text = page.getByLabel("Text", { exact: true });
  await text.fill((await text.inputValue()).replace(words, `${words}, see you there`));
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(card.getByText(new RegExp(`${words}, see you there`))).toBeVisible({ timeout: 30_000 });

  await card.getByLabel("Repeat").selectOption("7");
  await card.getByRole("button", { name: "Approve and schedule" }).click();
  await expect(page.getByRole("row", { name: /Goes out/ }).first()).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("listitem").filter({ hasText: words }).getByText(/Every week, next on/)).toBeVisible();
});
