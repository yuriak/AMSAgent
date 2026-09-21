import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi, test, expect } from "vitest";
import App from "./App";
import type { Snapshot } from "./api";

function setup(page = "overview", mutate?: (data: Snapshot) => void) {
  location.hash = page;
  const data: Snapshot = {
    cases: [
      {
        id: "a",
        source: "mimic",
        locator: { specimen: "101" },
        review_time: "2026-01-01",
        created_at: "2026-01-01",
      },
      {
        id: "b",
        source: "alf",
        locator: { accession: "202" },
        review_time: "2026-01-01",
        created_at: "2026-01-01",
      },
    ],
    endpoints: [
      {
        id: "ep",
        name: "Local",
        base_url: "http://localhost/v1",
        profile: { model: "model", temperature: 0.8 },
        enabled: true,
        max_active_runs: 2,
        has_api_key: true,
      },
    ],
    analyses: [],
    settings: { max_active_runs: 2 },
  };
  mutate?.(data);
  const calls: { url: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, body });
      let result: unknown = data;
      if (url.endsWith("/import"))
        result = {
          failed: 1,
          outcomes: [
            { index: 0, status: "imported" },
            { index: 1, status: "failed", failure_code: "import_invalid" },
          ],
        };
      if (url.endsWith("/bulk_analysis"))
        result = {
          submitted: 2,
          failed: 0,
          outcomes: [
            { case_id: "a", status: "submitted" },
            { case_id: "b", status: "submitted" },
          ],
        };
      if (url.endsWith("/endpoint_check")) result = { available: true };
      if (url === "/cases/a/management")
        result = {
          ...data.cases[0],
          adapter: { name: "mimic", version: "1.0.0" },
          prepared_id: "prepared",
          package_sha256: "digest",
        };
      return { ok: true, json: async () => result };
    }),
  );
  render(<App />);
  return { data, calls, user: userEvent.setup() };
}
test("overview loads without automatic endpoint probes", async () => {
  const { calls } = setup();
  await screen.findByText("Recent analysis activity");
  expect(screen.getByRole("navigation")).toHaveTextContent(
    "OverviewCasesAnalysesSettings",
  );
  expect(calls.some((c) => c.url.includes("endpoint_check"))).toBe(false);
});
test("multiple upload preserves per-input partial outcomes", async () => {
  const { user } = setup("cases");
  await screen.findByText("MIMIC · 101");
  await user.upload(screen.getByLabelText("Case packages"), [
    new File(["zip"], "one.zip", { type: "application/zip" }),
    new File(["bad"], "two.zip", { type: "application/zip" }),
  ]);
  expect(
    await screen.findByText("1 imported / 0 reused / 1 failed"),
  ).toBeInTheDocument();
  expect(screen.getByText("two.zip")).toBeInTheDocument();
});
test("case filtering, selection, bulk submission and metadata drawer", async () => {
  const { user, calls } = setup("cases");
  await screen.findByText("MIMIC · 101");
  await user.type(screen.getByLabelText("Find cases"), "101");
  expect(screen.queryByText("ALF · 202")).not.toBeInTheDocument();
  await user.clear(screen.getByLabelText("Find cases"));
  await user.click(screen.getByLabelText("Select all visible cases"));
  await user.click(screen.getByRole("button", { name: "Run Analysis (2)" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getAllByRole("combobox")).toHaveLength(2);
  await user.click(within(dialog).getByText("Submit analyses"));
  await screen.findByText("2 submitted / 0 failed");
  expect(calls.find((c) => c.url.endsWith("/bulk_analysis"))?.body).toEqual({
    case_ids: ["a", "b"],
    engine: "llm",
    endpoint_id: "ep",
  });
  await user.click(screen.getByText("Done"));
  await user.click(screen.getByText("MIMIC · 101"));
  await screen.findByText("prepared");
  expect(location.hash).toBe("#cases");
  expect(screen.queryByText("Patient Context")).not.toBeInTheDocument();
});
test("status, cancel, retry capability and run again", async () => {
  const { user, calls } = setup("analyses", (d) => {
    d.analyses = ["queued", "running", "completed", "failed"].map(
      (status, i) => ({
        id: String(i),
        case_id: "a",
        endpoint_id: "ep",
        endpoint_name: "Local",
        engine: "llm",
        model: "model",
        created_at: "2026-01-01",
        status,
        active_job: i < 2 ? "job" : null,
        can_retry: i === 3,
        failure_code: null,
        run_path: "runs/x",
        knowledge_build: null,
        task_package: {},
        jobs: [],
      }),
    );
  });
  await screen.findAllByText("MIMIC · 101");
  for (const status of ["queued", "running", "completed", "failed"])
    expect(screen.getAllByText(status).length).toBeGreaterThan(0);
  expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(1);
  await user.click(
    screen.getAllByRole("button", { name: "Cancel Analysis" })[0],
  );
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/cancel_analysis"))).toBe(true),
  );
  await user.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/retry_analysis"))).toBe(true),
  );
  await user.click(screen.getAllByRole("button", { name: "Run Again" })[0]);
  expect(screen.getByRole("dialog")).toHaveTextContent("1 selected case");
});
test("endpoint editing preserves secret and hidden profile; capacity patches", async () => {
  const { user, calls } = setup("settings");
  await screen.findByText("Local");
  await user.click(screen.getByText("Edit"));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByLabelText("API Key")).toHaveValue("");
  await user.clear(screen.getByLabelText("Name"));
  await user.type(screen.getByLabelText("Name"), "Updated");
  await user.click(screen.getByText("Save endpoint"));
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/endpoint_patch"))).toBe(true),
  );
  const patch = calls.find((c) => c.url.endsWith("/endpoint_patch"))!.body
    .changes as Record<string, unknown>;
  expect(patch).not.toHaveProperty("api_key");
  expect(patch.profile).toEqual({ model: "model" });
  await user.clear(screen.getByLabelText("Max active analyses"));
  await user.type(screen.getByLabelText("Max active analyses"), "4");
  await user.click(screen.getByText("Save capacity"));
  await waitFor(() =>
    expect(calls.find((c) => c.url.endsWith("/settings_update"))?.body).toEqual(
      { max_active_runs: 4 },
    ),
  );
  await user.click(screen.getByText("Check connection"));
  expect(await screen.findByText(/Available ·/)).toBeInTheDocument();
  await user.click(screen.getByText("Add endpoint"));
  expect(screen.getByRole("dialog")).toHaveAccessibleName("Add Model Endpoint");
});

test("endpoint creation sends only intentionally entered credentials", async () => {
  const { user, calls } = setup("settings");
  await screen.findByText("Local");
  await user.click(screen.getByText("Add endpoint"));
  await user.type(screen.getByLabelText("Name"), "Second");
  await user.type(
    screen.getByLabelText("Base URL"),
    "http://localhost:9999/v1",
  );
  await user.type(
    screen.getByLabelText("Model", { exact: true }),
    "second-model",
  );
  await user.type(screen.getByLabelText("API Key"), "new-test-key");
  expect(screen.getByLabelText("API Key")).toHaveAttribute("type", "password");
  await user.click(screen.getByText("Save endpoint"));
  await waitFor(() =>
    expect(calls.some((c) => c.url.endsWith("/endpoint_put"))).toBe(true),
  );
  expect(
    calls.find((c) => c.url.endsWith("/endpoint_put"))?.body.config,
  ).toMatchObject({
    name: "Second",
    api_key: "new-test-key",
    profile: { model: "second-model" },
  });
  expect(screen.queryByDisplayValue("new-test-key")).not.toBeInTheDocument();
});
