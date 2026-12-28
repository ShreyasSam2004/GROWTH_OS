import { expect, test } from "@playwright/test";

/** The whole promise in one test: a new owner signs up, sets a goal, approves the work, gets an enquiry and sees the result. */
test("a new owner goes from sign-up to a measured enquiry", async ({ page, context }) => {
  const tag = Date.now().toString(36);
  const business = `Sunrise Solar ${tag}`;

  await test.step("create an account and a demo business", async () => {
    await page.goto("/signup");
    await page.getByLabel("Your name").fill("Test Owner");
    await page.getByLabel("Email").fill(`owner-${tag}@example.com`);
    await page.getByLabel("Password").fill("a-long-test-password");
    await page.getByRole("button", { name: "Create account" }).click();
    await page.getByLabel("Business name").fill(business);
    await page.getByLabel("Industry").selectOption("solar");
    await page.getByRole("button", { name: "Continue" }).click();
  });

  await test.step("describe the business and confirm what was learned", async () => {
    await page.getByLabel("What does your business do?").fill("Rooftop solar for homes and businesses in Chennai.");
    await page.getByLabel("Products and services").fill("Residential rooftop solar\nCommercial rooftop solar");
    await page.getByLabel("Who do you sell to?").fill("Homeowners\nFactories\nHospitals");
    await page.getByLabel("Where do you work?").fill("Chennai");
    await page.getByLabel("Monthly marketing budget").fill("20000");
    await page.getByRole("button", { name: "Save and analyse" }).click();
    await expect(page.getByRole("heading", { name: "Check what we learned" })).toBeVisible();
    await page.getByRole("button", { name: "Confirm and continue" }).click();
  });

  await test.step("give the agent a goal and watch it work", async () => {
    await page.getByLabel("What do you want to achieve?").fill("Find new residential and commercial solar customers in Chennai. My monthly marketing budget is ₹20,000. Prioritise qualified enquiries and booked site visits.");
    await page.getByRole("button", { name: "Start" }).click();
    await expect(page.getByText("Finding businesses")).toBeVisible({ timeout: 60_000 });
    await expect(page.getByRole("heading", { name: "Waiting for your decision" })).toBeVisible({ timeout: 90_000 });
  });

  await test.step("see scored prospects with evidence", async () => {
    await page.getByRole("link", { name: "CRM", exact: true }).click();
    await page.getByRole("row").nth(1).getByRole("link").click();
    await expect(page.getByRole("heading", { name: "Why this score" })).toBeVisible();
    await expect(page.getByText(/simulated/i).first()).toBeVisible();
    await page.goto("/agent");
  });

  await test.step("approve the page first, then the ads", async () => {
    for (const title of ["Publish page", "Launch Google search ads", "Launch Facebook and Instagram ads", "Launch Email outreach", "Launch Referral programme"]) {
      const card = page.getByRole("article").filter({ has: page.getByRole("heading", { name: title }) });
      await card.getByRole("button", { name: "Approve", exact: true }).click();
      await expect(card.getByText("Done", { exact: true })).toBeVisible({ timeout: 40_000 });
    }
    await page.getByRole("link", { name: "Campaigns", exact: true }).click();
    await expect(page.getByText("Live", { exact: true }).first()).toBeVisible();
  });

  await test.step("a visitor uses the calculator and enquires on the published page", async () => {
    const [visitor] = await Promise.all([context.waitForEvent("page"), page.getByRole("link", { name: /^Open/ }).last().click()]);
    await visitor.getByLabel(/Monthly electricity bill/).fill("5200");
    await visitor.getByRole("button", { name: "Work it out" }).click();
    await expect(visitor.getByText("How this is worked out")).toBeVisible();
    await visitor.getByLabel("Your name").fill("Asha Tester");
    await visitor.getByLabel("Phone number").fill("9840012345");
    await visitor.getByLabel("Area", { exact: true }).fill("Velachery");
    await visitor.getByLabel(/I agree that/).check();
    await visitor.getByRole("button", { name: "Request a site visit" }).click();
    await expect(visitor.getByText("Thank you. We have your enquiry.")).toBeVisible();
    await visitor.close();
  });

  await test.step("the enquiry is in the CRM with what they told us", async () => {
    await page.goto("/crm?search=Asha");
    await page.getByRole("link", { name: "Asha Tester" }).click();
    await expect(page.getByRole("heading", { name: "Asha Tester" })).toBeVisible();
    await expect(page.getByText("5,200").first()).toBeVisible();
    await expect(page.locator("dd").getByText("Interested", { exact: true })).toBeVisible();
  });

  await test.step("a day passes and results are measured", async () => {
    await page.goto("/");
    await page.getByRole("button", { name: "Skip to next day" }).click();
    await expect(page.getByRole("button", { name: "Skip to next day" })).toBeEnabled({ timeout: 60_000 });
    await page.getByRole("link", { name: "Analytics" }).click();
    await expect(page.getByRole("heading", { name: "Advertising spend" })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Google search ads" })).toBeVisible();
  });

  await test.step("the owner can stop everything, and delete the business", async () => {
    await page.getByRole("button", { name: "Pause automation" }).click();
    await page.getByRole("dialog").or(page.getByRole("alertdialog")).getByRole("button", { name: /Pause/ }).click();
    await expect(page.getByText(/Automation is paused/).first()).toBeVisible();
    await page.goto("/settings?tab=privacy");
    await page.getByLabel("Type the business name to confirm").fill(business);
    await page.getByRole("button", { name: "Delete permanently" }).click();
    await expect(page).toHaveURL(/onboarding/);
  });
});
