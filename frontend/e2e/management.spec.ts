import { test, expect } from "@playwright/test";
import path from "node:path";
const root = path.resolve(
  process.env.AMSAGENT_E2E_ROOT || "test-results/fixtures",
);
test("installed management workflow executes independent cases concurrently", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await expect(page.getByLabel("Case packages")).toBeHidden();
  await expect(
    page.getByRole("heading", { name: "Overview", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Cases", exact: true }).click();
  await page
    .getByLabel("Case packages")
    .setInputFiles([
      path.join(root, "mimic/case.zip"),
      path.join(root, "alf/case.zip"),
      path.join(root, "invalid.zip"),
    ]);
  await expect(
    page.getByText("2 imported / 0 reused / 1 failed"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await page.getByLabel("Find cases").fill("mimic");
  await expect(page.locator("tbody tr")).toHaveCount(1);
  await page.getByLabel("Find cases").clear();
  await page.getByLabel("Select all visible cases").check();
  await page
    .getByRole("button", { name: "Run Analysis (2)", exact: true })
    .click();
  await page.getByRole("button", { name: "Submit analyses" }).click();
  await expect(page.getByText("2 submitted / 0 failed")).toBeVisible();
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await page.getByRole("link", { name: "Analyses", exact: true }).click();
  await expect
    .poll(
      async () => {
        const d = await (await request.get("/management")).json();
        return d.analyses.filter(
          (a: { status: string }) => a.status === "running",
        ).length;
      },
      { timeout: 60000 },
    )
    .toBe(2);
  await expect(page.locator("tbody .badge.running")).toHaveCount(2);
  await expect
    .poll(
      async () => {
        const d = await (await request.get("/management")).json();
        return d.analyses.filter(
          (a: { status: string }) => a.status === "completed",
        ).length;
      },
      { timeout: 90000 },
    )
    .toBe(2);
  await expect(page.locator("tbody .badge.completed")).toHaveCount(2);
  await page.locator("tbody .link").first().click();
  await expect(
    page.getByRole("dialog", { name: "Analysis management" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Job history" }),
  ).toBeVisible();
  expect(new URL(page.url()).hash).toBe("#analyses");
  await page.getByLabel("Close dialog").click();
  await page.getByRole("button", { name: "Run Again" }).first().click();
  await expect(page.getByRole("dialog")).toContainText("1 selected case");
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByLabel("Max active analyses").fill("1");
  await page.getByRole("button", { name: "Save capacity" }).click();
  await expect(page.getByText("Application capacity updated.")).toBeVisible();
  await page.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(page.locator("tbody .badge.completed")).toHaveCount(2);
  await page.screenshot({
    path: path.join(root, "management.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("link", { name: "Cases", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Cases", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  await page.screenshot({
    path: path.join(root, "management-mobile.png"),
    fullPage: true,
  });
  const html = await page.content();
  expect(html).not.toContain("public-test-placeholder");
  expect(html).not.toContain("Patient Context");
});
