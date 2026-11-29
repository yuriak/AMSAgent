import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
for (const source of ["mimic", "alf"])
  test(`${source}: independent reading, explicit submission, evidence and dedicated diagnostics`, async ({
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
    let citationFile = "",
      citationID = "";
    const inventory = await (
      await request.post("/operations/workspace_inventory", {
        data: { identifier: id },
      })
    ).json();
    for (const file of inventory.filter((f: { path: string }) =>
      f.path.endsWith(".csv"),
    )) {
      const sourcePage = await (
        await request.post("/operations/workspace_page", {
          data: { identifier: id, path: file.path, limit: 30 },
        })
      ).json();
      const row = sourcePage.rows?.find((r: Record<string, string>) =>
        /^\d+$/.test(r.id || ""),
      );
      if (row) {
        citationFile = file.path;
        citationID = row.id;
        break;
      }
    }
    if (source === "alf") expect(citationID).not.toBe("");
    // The accepted MIMIC workspace does not invent ALF-style local row IDs.
    citationFile ||= inventory.find((f: { path: string }) =>
      f.path.endsWith(".csv"),
    ).path;
    const ck = "CK-0123456789abcdef0123";
    // Exercise the real drawer with a deliberately long public-safe evidence response.
    await page.route("**/operations/review_payload", async (route) => {
      const response = await route.fetch();
      const value = await response.json();
      value.report.blocks.find(
        (b: { kind: string }) => b.kind === "task",
      ).markdown +=
        `\n\n[${ck}] Read \`${citationFile}\`, ${citationID ? `id ${citationID}` : ""}.`;
      await route.fulfill({ response, json: value });
    });
    await page.route("**/operations/knowledge_passage", (route) =>
      route.fulfill({
        json: {
          passage_id: ck,
          document_title: "Reference guideline",
          section_path: ["Blood culture", "Review"],
          document_id: "reference",
          document_version: "1",
          text: "Evidence paragraph.\n\n".repeat(250),
          source_url: "https://example.org/guideline",
        },
      }),
    );
    await page.goto(`/#/analyses/${id}`);
    await expect(page.locator(".task-section")).toHaveCount(24);
    const nav = (task: string) =>
      page.getByRole("button", { name: task, exact: true });
    const annotate = (task: string) =>
      page.getByRole("button", { name: `Assess ${task}`, exact: true });
    const width = page.getByRole("separator", {
      name: "Patient Context and Report width",
    });
    const box = (await width.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + 80);
    await page.mouse.down();
    await page.mouse.move(box.x + 100, box.y + 80);
    await page.mouse.up();
    expect(Number(await width.getAttribute("aria-valuenow"))).toBeGreaterThan(
      38,
    );
    await nav("M2").click();
    await expect(page.locator("#task-M2")).toHaveClass(/active-task/);
    await page.locator("#task-M2 h3").click();
    await page.getByRole("button", { name: "Next", exact: true }).click();
    await expect(nav("M3")).toHaveAttribute("aria-pressed", "true");
    await page.getByRole("button", { name: "Previous", exact: true }).click();
    await expect(nav("M2")).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".annotation-form")).toHaveCount(0);
    await page
      .getByLabel("Reviewer ID", { exact: true })
      .fill(`browser-${source}`);
    await page.getByRole("button", { name: "Use reviewer ID" }).click();
    await annotate("M2").click();
    await expect(
      page.getByRole("region", { name: "Clinical Assessment for M2" }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "Save and Leave", exact: true })
      .click();
    await expect(nav("M2")).toHaveClass(/untouched/);
    await annotate("M2").click();
    await page
      .getByRole("button", { name: "Submit Assessment", exact: true })
      .click();
    await expect(
      page.getByText("Complete the required fields before submitting."),
    ).toBeVisible();
    await page.getByLabel("Fully sufficient", { exact: true }).check();
    await page.getByLabel("5 — Fully correct", { exact: true }).check();
    await page
      .getByLabel("Optional comment or correction", { exact: true })
      .fill("Retained review draft");
    await expect(page.getByText("Draft saved", { exact: true })).toBeVisible();
    await page.screenshot({
      path: path.join(
        process.env.AMSAGENT_E2E_ROOT!,
        `${source}-annotation.png`,
      ),
    });
    await expect(nav("M2")).toHaveClass(/draft/);
    await expect(nav("M2")).toHaveClass(/annotating-task/);
    await nav("F8").click();
    await expect(nav("F8")).toHaveAttribute("aria-pressed", "true");
    await expect(annotate("F8")).toBeDisabled();
    await expect(
      page.getByRole("region", { name: "Clinical Assessment for M2" }),
    ).toHaveCount(1);
    await page.reload();
    await expect(page.locator(".annotation-form")).toHaveCount(0);
    await nav("M2").click();
    await annotate("M2").click();
    await expect(
      page.getByLabel("Optional comment or correction", { exact: true }),
    ).toHaveValue("Retained review draft");
    await page
      .getByRole("button", { name: "Save and Leave", exact: true })
      .click();
    await expect(page.locator(".annotation-form")).toHaveCount(0);
    await expect(nav("M2")).toHaveClass(/draft/);
    await annotate("M2").click();
    await page
      .getByRole("button", { name: "Submit Assessment", exact: true })
      .click();
    await expect(nav("M2")).toHaveClass(/submitted/);
    await expect(page.locator(".annotation-form")).toHaveCount(0);
    await annotate("M2").click();
    await page
      .getByRole("button", { name: "Save and Leave", exact: true })
      .click();
    await expect(nav("M2")).toHaveClass(/submitted/);
    await annotate("M2").click();
    await page
      .getByLabel("Optional comment or correction", { exact: true })
      .fill("Edited submitted answer");
    await expect(page.getByText("Draft saved", { exact: true })).toBeVisible();
    await page
      .getByRole("button", { name: "Save and Leave", exact: true })
      .click();
    await expect(nav("M2")).toHaveClass(/draft/);

    const files = await (
      await request.post("/operations/workspace_inventory", {
        data: { identifier: id },
      })
    ).json();
    const csv = files.find((f: { path: string }) => f.path.endsWith(".csv"));
    const scroll = await page
      .locator(".report-pane")
      .evaluate((e) => e.scrollTop);
    await page
      .getByRole("button", { name: "Source Data", exact: true })
      .click();
    const drawer = page.getByRole("dialog", {
      name: "Source Data",
      exact: true,
    });
    await drawer.getByRole("button", { name: csv.path, exact: true }).click();
    await expect(page.locator(".source-table table")).toBeVisible();
    await page.getByLabel("CSV ID or range").fill("999999999");
    await page.getByRole("button", { name: "Jump to ID" }).click();
    await expect(page.getByText(/Unresolved ID/)).toBeVisible();
    expect(
      (
        await request.get(
          `/analyses/${id}/source-download?path=${encodeURIComponent(csv.path)}`,
        )
      ).ok(),
    ).toBeTruthy();
    await page.getByLabel("Close dialog").click();
    expect(
      await page.locator(".report-pane").evaluate((e) => e.scrollTop),
    ).toBe(scroll);

    await nav("M1").click();
    await page
      .locator("#task-M1")
      .getByRole("button", {
        name: `${citationFile}${citationID ? ` · id ${citationID}` : ""}`,
        exact: true,
      })
      .click();
    await expect(
      page
        .getByRole("navigation", { name: "Source files" })
        .getByRole("button", { name: citationFile, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    if (citationID) {
      await expect(page.getByLabel("CSV ID or range")).toHaveValue(citationID);
      await expect(page.locator(".cited-row")).toHaveCount(1);
    }
    await page.getByLabel("Close dialog").click();
    await page
      .locator("#task-M1")
      .getByRole("button", { name: ck, exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Reference guideline", exact: true }),
    ).toBeVisible();
    const evidenceBody = page.locator(".evidence-body");
    await expect(evidenceBody).toHaveCSS("color", "rgb(32, 50, 53)");
    const drawerBox = (await page.locator(".evidence-drawer").boundingBox())!;
    const workspaceBox = (await page.locator(".review-layout").boundingBox())!;
    expect(drawerBox.y + drawerBox.height).toBeLessThanOrEqual(
      workspaceBox.y + workspaceBox.height + 1,
    );

    const beforeScroll = await page
      .locator(".report-pane")
      .evaluate((e) => e.scrollTop);
    expect(
      await evidenceBody.evaluate((e) => e.scrollHeight > e.clientHeight),
    ).toBe(true);
    await evidenceBody.evaluate((e) => {
      e.scrollTop = e.scrollHeight;
    });
    expect(
      await page.locator(".report-pane").evaluate((e) => e.scrollTop),
    ).toBe(beforeScroll);
    await page.screenshot({
      path: path.join(
        process.env.AMSAGENT_E2E_ROOT!,
        `${source}-knowledge.png`,
      ),
    });
    await page.getByLabel("Close dialog").click();

    await page
      .getByRole("button", { name: "Diagnostics", exact: true })
      .click();
    await expect(page.getByTestId("llm-trace")).toBeVisible();
    await page.screenshot({
      path: path.join(
        process.env.AMSAGENT_E2E_ROOT!,
        `${source}-llm-diagnostics.png`,
      ),
    });
    for (const heading of [
      "Preliminary Assessment",
      "Relevance filtering",
      "Final Generation",
    ])
      await expect(
        page.getByRole("heading", { name: heading, exact: true }),
      ).toBeVisible();
    const split = page.getByRole("separator", {
      name: "Report and diagnostics height",
    });
    const h = (await split.boundingBox())!;
    await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2);
    await page.mouse.down();
    await page.mouse.move(h.x + h.width / 2, h.y - 70);
    await page.mouse.up();
    expect(await split.getAttribute("aria-valuenow")).not.toBe("55");
    await nav("E3").click();
    await expect(
      page.getByRole("heading", { name: "Diagnostics · E3", exact: true }),
    ).toBeVisible();
    await page
      .getByLabel("Same-case Analysis")
      .selectOption(ids[`${source}-agentic`]);
    await expect(page.getByText("Retained opening summary.")).toBeVisible();
    await page
      .getByRole("button", { name: "Diagnostics", exact: true })
      .click();
    const filters = page.getByRole("navigation", { name: "Event type" });
    await filters.getByRole("button", { name: "Model", exact: true }).click();
    await expect(
      page.getByText("Retained provider reasoning.", { exact: true }),
    ).toBeVisible();
    await filters.getByRole("button", { name: "Tool", exact: true }).click();
    await expect(
      page.getByRole("heading", { name: "Tool output", exact: true }),
    ).toBeVisible();
    await page.locator(".trace-event .trajectory-links button").first().click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByLabel("Close dialog").click();
    await filters.getByRole("button", { name: "Error", exact: true }).click();
    await expect(page.locator(".trace-event")).toHaveCount(2);
    await page.screenshot({
      path: path.join(
        process.env.AMSAGENT_E2E_ROOT!,
        `${source}-agent-diagnostics.png`,
      ),
    });
    await expect(
      page.getByText("Error · return 2", { exact: true }),
    ).toBeVisible();
    await filters.getByRole("button", { name: "Search", exact: true }).click();
    await expect(page.locator(".trace-event")).toHaveCount(1);
    await page.getByLabel("Search trajectory").fill("no matching event");
    await expect(page.locator(".trace-event")).toHaveCount(0);
    await page.getByRole("button", { name: "Review", exact: true }).click();
    await expect(page.getByText("Provider-returned reasoning")).toHaveCount(0);
    await page.screenshot({
      path: path.join(process.env.AMSAGENT_E2E_ROOT!, `${source}-review.png`),
    });
  });
