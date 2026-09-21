import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
for (const source of ["mimic", "alf"])
  test(`${source}: shared report, annotation persistence and both diagnostics`, async ({
    page,
    request,
  }) => {
    const ids = JSON.parse(
      readFileSync(
        path.join(process.env.AMSAGENT_E2E_ROOT!, "analyses.json"),
        "utf8",
      ),
    );
    const id = ids[`${source}-llm`];
    await page.goto("/#analyses");
    await page
      .getByRole("link", { name: "Open analysis", exact: true })
      .first()
      .waitFor();
    await page.locator(`a[href="#/analyses/${id}"]`).click();
    await expect(page.locator(".task-section")).toHaveCount(24);
    await page.getByRole("button", { name: "F8", exact: true }).click();
    await expect(page.locator("#task-F8")).toHaveClass(/active-task/);
    const response = await request.post("/operations/workspace_inventory", {
      data: { identifier: id },
    });
    const files = await response.json();
    const csv = files.find((f: { path: string }) => f.path.endsWith(".csv"));
    await page
      .getByRole("button", { name: "Source Data", exact: true })
      .click();
    await page.getByLabel("File", { exact: true }).selectOption(csv.path);
    await expect(page.locator(".source-table table")).toBeVisible();
    await page.getByLabel("CSV ID or range").fill("999999999");
    await page.getByRole("button", { name: "Jump to ID" }).click();
    await expect(page.getByText(/Unresolved ID/)).toBeVisible();
    const download = request.get(
      `/analyses/${id}/source-download?path=${encodeURIComponent(csv.path)}`,
    );
    expect((await download).ok()).toBeTruthy();
    await page.getByLabel("Close dialog").click();
    await page.getByRole("button", { name: "Annotate", exact: true }).click();
    await page
      .getByLabel("Annotator ID", { exact: true })
      .fill("browser-reviewer");
    await page.getByRole("button", { name: "Use annotator ID" }).click();
    await page.getByLabel("Fully sufficient", { exact: true }).check();
    await page.getByLabel("5 — Fully correct", { exact: true }).check();
    await page
      .getByLabel("Optional comment or correction", { exact: true })
      .fill("Saved clinical review");
    await expect(page.getByText("Saved", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "M2", exact: true }).click();
    await expect(
      page.getByRole("region", { name: "Annotation for M2" }),
    ).toBeVisible();
    await page.locator(".report-pane").evaluate((e) => {
      e.scrollTop = e.scrollHeight;
    });
    await expect(page.locator("#task-M2")).toHaveClass(/active-task/);
    await expect(page.locator(".annotation-form")).toHaveCount(1);
    await expect(page.locator(".task-section")).toHaveCount(24);
    await page.getByRole("button", { name: "F8", exact: true }).click();
    await expect(
      page.getByLabel("Optional comment or correction", { exact: true }),
    ).toHaveValue("Saved clinical review");
    await page.reload();
    await page.getByRole("button", { name: "Annotate", exact: true }).click();
    await expect(page.getByLabel("Annotator ID", { exact: true })).toHaveValue(
      "browser-reviewer",
    );
    await page.getByRole("button", { name: "F8", exact: true }).click();
    await expect(
      page.getByLabel("Optional comment or correction", { exact: true }),
    ).toHaveValue("Saved clinical review");
    await page
      .getByRole("button", { name: "Diagnostics", exact: true })
      .click();
    await expect(page.getByTestId("llm-trace")).toBeVisible();
    const split = page.getByRole("separator", {
      name: "Report and diagnostics height",
    });
    const box = (await split.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width / 2, box.y - 70);
    await page.mouse.up();
    expect(await split.getAttribute("aria-valuenow")).not.toBe("55");
    await page.getByRole("button", { name: "E3", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "Diagnostics · E3" }),
    ).toBeVisible();
    await page
      .getByLabel("Same-case Analysis")
      .selectOption(ids[`${source}-agentic`]);
    await expect(page.locator(".task-section")).toHaveCount(24);
    await expect(page.getByText("Retained opening summary.")).toBeVisible();
    await page
      .getByRole("button", { name: "Diagnostics", exact: true })
      .click();
    await expect(page.getByLabel("Event type")).toBeVisible();
    await page.getByLabel("Event type").selectOption("Model");
    await page.getByText("2 · Model · assistant", { exact: true }).click();
    await page
      .getByText("Provider-returned reasoning", { exact: true })
      .click();
    await expect(page.getByText("Retained provider reasoning.")).toBeVisible();
    await page.getByLabel("Event type").selectOption("Tool");
    await page.getByText("3 · Tool · tool", { exact: true }).click();
    await page
      .locator(".trace-event summary")
      .filter({ hasText: /^content$/ })
      .click();
    await page.locator(".trace-event .citation.source").click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByLabel("Close dialog").click();
    for (const kind of ["Search", "Error", "Prompt"]) {
      await page.getByLabel("Event type").selectOption(kind);
      await expect(page.locator(".trace-event")).toHaveCount(1);
    }
    await page.getByLabel("Search trajectory").fill("no matching event");
    await expect(page.locator(".trace-event")).toHaveCount(0);
    await page.getByRole("button", { name: "Review", exact: true }).click();
    await expect(page.getByText("Provider-returned reasoning")).toHaveCount(0);
  });
