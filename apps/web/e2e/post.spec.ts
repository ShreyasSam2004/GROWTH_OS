import { expect, test } from "@playwright/test";

/** Uses the seeded demo workspace: python -m growthos.seed --if-missing */
test("the owner says what to post, checks it and approves it", async ({ page }) => {
  const words = `We are closed for Pongal ${Date.now().toString(36)}`;
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@example.com");
  await page.getByLabel("Password").fill("demo-growthos");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.goto("/social?tab=posts");

  const box = page.getByLabel("Tell the agent what to post");
  await box.fill(`Post on Instagram tomorrow at 6 pm: ${words}`);
  await page.getByRole("button", { name: "Prepare post" }).click();
  const preview = page.getByRole("region", { name: "Your post is ready to check" });
  await expect(preview.getByText(words)).toBeVisible({ timeout: 30_000 });
  await expect(preview.getByText("Instagram", { exact: true })).toBeVisible();
  await expect(preview.getByText(/6:00 pm/i)).toBeVisible();

  // Correcting it keeps the owner in the same place, and what is approved is the corrected version.
  await preview.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Caption").fill(`${words}. Happy Pongal!`);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(preview.getByText(`${words}. Happy Pongal!`)).toBeVisible({ timeout: 30_000 });
  await preview.getByRole("button", { name: "Approve and schedule" }).click();

  await expect(box).toBeVisible();
  const item = page.getByRole("listitem").filter({ hasText: words }).last();
  await expect(item.getByText("Scheduled")).toBeVisible({ timeout: 30_000 });

  await box.fill(`Post now on Instagram: ${words}, posted at once`);
  await page.getByRole("button", { name: "Prepare post" }).click();
  await preview.getByRole("button", { name: "Approve and post now" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "posted at once" }).last().getByText("Published")).toBeVisible({ timeout: 40_000 });
});
