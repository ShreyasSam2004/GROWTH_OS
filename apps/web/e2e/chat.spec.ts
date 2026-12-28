import { expect, test } from "@playwright/test";

/** Uses the seeded demo workspace: python -m growthos.seed --if-missing */
test("a visitor chats on the website and the team can take over", async ({ page, browser }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@example.com");
  await page.getByLabel("Password").fill("demo-growthos");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  const settings = await (await page.request.get("/api/settings")).json();

  // A separate site embedding the one-line script, exactly as an owner would paste it.
  // Chrome asks before one site may load from localhost. A deployed address needs no such permission.
  const site = await (await browser.newContext({ permissions: ["local-network-access"] })).newPage();
  const shop = new URL("/shop", page.url().replace("localhost", "127.0.0.1")).href; // another origin, served by the test
  await site.route(shop, (r) => r.fulfill({ contentType: "text/html", body: `<h1>Shop</h1><script src="${new URL(page.url()).origin}/embed.js" data-key="${settings.org.widget_key}" defer></script>` }));
  await site.goto(shop);
  await site.getByRole("button", { name: "Chat with us" }).click();
  const chat = site.frameLocator("iframe");
  await chat.getByRole("button", { name: "English" }).click();
  await expect(chat.getByText(/I am the assistant for Power World Solar/)).toBeVisible();

  const visitor = `Priya ${Date.now().toString(36)}`;
  const say = async (text: string) => {
    await chat.getByLabel("Write a message").fill(text);
    await chat.getByRole("button", { name: "Send" }).click();
  };
  await say("My monthly electricity bill is ₹5200. How much could I save?");
  await expect(chat.getByText(/kW/).first()).toBeVisible();
  await say(`${visitor}, 98${String(Date.now()).slice(-8)}, Velachery`);
  await expect(chat.getByText(/These times are free/)).toBeVisible();
  await say("1");
  await expect(chat.getByText(/booked/i)).toBeVisible();

  await page.getByRole("link", { name: "Conversations" }).click();
  await page.getByRole("button", { name: new RegExp(visitor) }).first().click();
  await page.getByRole("button", { name: "Take over" }).click();
  await page.getByLabel("Reply", { exact: true }).fill("Hello, this is Kavitha from the team.");
  await page.getByRole("button", { name: "Send reply" }).click();
  await expect(chat.getByText("Hello, this is Kavitha from the team.")).toBeVisible();
  await expect(chat.getByText("A person from the team is in this chat.")).toBeVisible();

  await chat.getByRole("button", { name: "Close chat" }).click();
  await expect(site.getByRole("button", { name: "Chat with us" })).toBeVisible();
});

test("pages that need an account send visitors to sign in, and unknown pages say so", async ({ page }) => {
  await page.goto("/crm");
  await expect(page).toHaveURL(/login/);
  const missing = await page.goto("/p/nobody/nothing");
  expect(missing?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "This page is not available" })).toBeVisible();
  expect(missing?.headers()["content-security-policy"]).toContain("frame-ancestors 'none'");
});
