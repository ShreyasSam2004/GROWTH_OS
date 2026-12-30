import { expect, test, type Page } from "@playwright/test";

async function signIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@example.com");
  await page.getByLabel("Password").fill("demo-growthos");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
}

test("the owner looks at another version of a picture before using it", async ({ page }) => {
  await signIn(page);
  await page.goto("/social?tab=posts");
  await page.getByLabel("Tell the agent what to post").fill(`Post on Facebook tomorrow at 5 pm: Ask us anything about solar ${Date.now().toString(36)}`);
  await page.getByRole("button", { name: "Prepare post" }).click();
  const preview = page.getByRole("region", { name: "Your post is ready to check" });
  const picture = preview.locator("img");
  await expect(picture).toBeVisible({ timeout: 30_000 });
  const first = await picture.getAttribute("src");

  await preview.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("What it shows")).toHaveValue(/\w/);
  await expect(dialog.getByText("not made by AI")).toBeVisible();
  await dialog.getByLabel("What it shows").fill("A family looking up at the panels on their roof in the evening.");
  await dialog.getByRole("button", { name: "Make the picture" }).click();
  await dialog.getByRole("button", { name: "Make another version" }).click({ timeout: 30_000 });
  await expect(dialog.getByRole("button", { name: "Make another version" })).toBeEnabled({ timeout: 30_000 });
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).toBeHidden({ timeout: 30_000 });
  await expect(picture).not.toHaveAttribute("src", first!, { timeout: 30_000 });
  await preview.getByRole("button", { name: "Discard" }).click();
});

test("a picture that is being made, fails and is tried again", async ({ page }) => {
  await signIn(page);
  let status = "making";
  const job = "00000000-0000-4000-8000-000000000001";
  await page.route("**/api/social/posts", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const res = await route.fetch();
    const posts = await res.json();
    await route.fulfill({ response: res, json: posts.slice(0, 1).map((p: object) => ({ ...p, status: "draft", media_id: null, media_job_id: job })) });
  });
  await page.route(`**/api/social/media/jobs/${job}`, (route) => route.fulfill({ json: { id: job, kind: "image", seconds: 0, status, error: status === "failed" ? "Google AI is not answering." : "", ordered_at: new Date().toISOString() } }));
  await page.route(`**/api/social/media/jobs/${job}/retry`, (route) => ((status = "making"), route.fulfill({ json: { ok: true } })));
  await page.goto("/social?tab=posts");
  await expect(page.getByText("Being made")).toBeVisible();
  status = "failed";
  await expect(page.getByText("Google AI is not answering.")).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Being made")).toBeVisible();
  await page.unrouteAll({ behavior: "ignoreErrors" });
});
