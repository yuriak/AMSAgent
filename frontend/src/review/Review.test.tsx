import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { AnalysisDetail } from "./AnalysisDetail";
import { Markdown, linkCitations } from "./Markdown";
const tasks = [
  ...Array.from({ length: 6 }, (_, i) => `M${i + 1}`),
  ...Array.from({ length: 10 }, (_, i) => `E${i + 1}`),
  ...Array.from({ length: 8 }, (_, i) => `F${i + 1}`),
];
export const payload = {
  analysis: {
    id: "a",
    engine: "llm",
    endpoint_name: "Local",
    model: "model",
    status: "completed",
  },
  case: {
    id: "c",
    source: "mimic",
    locator: { micro_specimen_id: "301" },
    review_time: "2026-01-01",
  },
  context: "# Patient record\n\nAvailable records.",
  tasks: tasks.map((id) => ({ id, question: `Question ${id}` })),
  related: [
    { id: "a", engine: "llm", model: "model" },
    { id: "b", engine: "agentic", model: "model" },
  ],
  reviewable: true,
  report: {
    valid: true,
    blocks: [
      { kind: "markdown", markdown: "# Summary\n\nCase summary." },
      ...tasks.map((id) => ({
        kind: "task",
        task_id: id,
        title: `Question ${id}`,
        markdown: `Answer for ${id}.`,
      })),
    ],
  },
};
export function mockReview(
  extra?: (op: string, body: Record<string, unknown>) => unknown,
) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const op = url.split("/").at(-1)!;
      calls.push(op);
      const body = JSON.parse(String(init?.body || "{}"));
      const value =
        extra?.(op, body) ??
        (op === "review_payload"
          ? payload
          : op === "workspace_inventory"
            ? [
                {
                  path: "data/table.csv",
                  size: 40,
                  content_type: "text/csv",
                  digest: "d",
                  is_dictionary: false,
                },
              ]
            : {});
      return { ok: true, json: async () => value };
    }),
  );
  return calls;
}
test("one complete report, explicit navigation and same-case switching", async () => {
  mockReview();
  const scroll = vi.fn();
  Element.prototype.scrollIntoView = scroll;
  render(<AnalysisDetail id="a" />);
  await screen.findByText("Case summary.");
  expect(document.querySelectorAll(".task-section")).toHaveLength(24);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "F6" }));
  expect(document.querySelector("#task-F6")).toHaveClass("active-task");
  expect(scroll).toHaveBeenCalled();
  await user.selectOptions(screen.getByLabelText("Same-case Analysis"), "b");
  expect(location.hash).toBe("#/analyses/b");
});
test("recognized source and exact knowledge citations; unsafe HTML stays inert", async () => {
  const source = vi.fn(),
    knowledge = vi.fn();
  render(
    <Markdown
      text={
        "Read `data/table.csv`, ids 7–9. [CK-0123456789abcdef0123]. <script>alert(1)</script>"
      }
      files={[
        {
          path: "data/table.csv",
          size: 10,
          digest: "d",
          content_type: "text/csv",
          is_dictionary: false,
        },
      ]}
      onSource={source}
      onKnowledge={knowledge}
    />,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: /table.csv/ }));
  expect(source).toHaveBeenCalledWith({
    path: "data/table.csv",
    start: "7",
    end: "9",
  });
  await user.click(
    screen.getByRole("button", { name: "CK-0123456789abcdef0123" }),
  );
  expect(knowledge).toHaveBeenCalledWith("CK-0123456789abcdef0123");
  expect(document.querySelector("script")).toBeNull();
  expect(linkCitations("unknown.csv id 1", [])).toBe("unknown.csv id 1");
});
test("source drawer shows unresolved IDs and closes without replacing report", async () => {
  mockReview((op) =>
    op === "workspace_page"
      ? {
          kind: "csv",
          path: "data/table.csv",
          columns: ["id"],
          rows: [{ id: "7" }],
          total: 1,
          page: 0,
          limit: 30,
          resolved: false,
          highlight_ids: [],
        }
      : undefined,
  );
  render(<AnalysisDetail id="a" />);
  await screen.findByText("Case summary.");
  const user = userEvent.setup();
  await user.click(screen.getByText("Source Data"));
  await screen.findByText(/Unresolved ID/);
  await user.click(screen.getByLabelText("Close dialog"));
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(document.querySelectorAll(".task-section")).toHaveLength(24);
});

const rubric = {
  id: "clinical_review_v1",
  version: "1",
  title: "Clinical review",
  fields: [
    {
      id: "quality",
      type: "radio",
      label: "Quality",
      required: true,
      options: [
        { value: "2", label: "2 — Incorrect" },
        { value: "5", label: "5 — Fully correct" },
      ],
    },
    {
      id: "problems",
      type: "checkbox",
      label: "Problems",
      required: true,
      visible_when: { field: "quality", in: ["2"] },
      options: [{ value: "omission", label: "Evidence omitted" }],
    },
    { id: "comment", type: "textarea", label: "Comment" },
  ],
};
function annotationMock(fail = false) {
  const records: Record<string, Record<string, unknown>> = {};
  const saves: Record<string, unknown>[] = [];
  let failed = fail;
  const traces: string[] = [];
  mockReview((op, body) => {
    const task = String(body.task_id || "M1");
    if (op === "annotation_get")
      return (
        records[task] || {
          task_id: task,
          annotator_id: "reviewer",
          schema: rubric,
          schema_digest: "digest",
          response: {},
          status: "untouched",
          updated_at: null,
        }
      );
    if (op === "annotation_statuses")
      return Object.fromEntries(
        Object.entries(records).map(([k, r]) => [k, r.status]),
      );
    if (op === "annotation_save") {
      if (failed) throw new Error("network");
      saves.push(body);
      records[task] = {
        task_id: task,
        annotator_id: "reviewer",
        schema: rubric,
        schema_digest: "digest",
        response: body.response,
        status: body.submit ? "submitted" : "draft",
        updated_at: String(saves.length),
      };
      return records[task];
    }
    if (op === "diagnostics_index")
      return { engine: "llm", attempts: [{ attempt: 1, status: "completed" }] };
    if (op === "diagnostics_trace") {
      traces.push(task);
      return {
        engine: "llm",
        available: true,
        metadata: { status: "completed", integrity: "Trace files unsealed" },
        trace: {
          task_id: task,
          final_answer: `Diagnostic answer ${task}`,
          model_calls: [{ reasoning_content: "Retained reasoning" }],
        },
      };
    }
    return undefined;
  });
  return {
    saves,
    traces,
    recover: () => {
      failed = false;
    },
  };
}

test("reading stays independent of annotation; leaving preserves a draft and submitting is explicit", async () => {
  localStorage.setItem("amsagent.annotator", "reviewer");
  const mock = annotationMock();
  render(<AnalysisDetail id="a" />);
  const user = userEvent.setup();
  await screen.findByText("Case summary.");
  await user.click(screen.getByRole("button", { name: "Assess M1" }));
  await user.click(await screen.findByLabelText("2 — Incorrect"));
  await user.click(screen.getByLabelText("Evidence omitted"));
  await user.click(screen.getByLabelText("5 — Fully correct"));
  expect(screen.queryByLabelText("Evidence omitted")).toBeNull();
  await user.type(screen.getByLabelText("Comment"), "old task draft");
  await user.click(screen.getByRole("button", { name: "M2" }));
  expect(document.querySelector("#task-M2")).toHaveClass("active-task");
  expect(
    screen.getByRole("region", { name: "Clinical Assessment for M1" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Assess M2" })).toBeDisabled();
  await user.click(screen.getByText("Save and Leave"));
  expect(mock.saves.at(-1)?.response).toEqual({
    quality: "5",
    comment: "old task draft",
  });
  await waitFor(() =>
    expect(screen.queryByRole("region", { name: /Clinical Assessment for/ })).toBeNull(),
  );
  expect(screen.getByRole("button", { name: "M1" })).toHaveClass("draft");
  await user.click(screen.getByRole("button", { name: "Assess M1" }));
  expect(await screen.findByLabelText("Comment")).toHaveValue("old task draft");
  await user.click(screen.getByText("Submit Assessment"));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "M1" })).toHaveClass("submitted"),
  );
  expect(mock.saves.at(-1)?.submit).toBe(true);
  expect(document.querySelectorAll(".task-section")).toHaveLength(24);
  localStorage.clear();
});

test("save failure allows reading but preserves the form until leave succeeds", async () => {
  localStorage.setItem("amsagent.annotator", "reviewer");
  const mock = annotationMock(true);
  render(<AnalysisDetail id="a" />);
  const user = userEvent.setup();
  await screen.findByText("Case summary.");
  await user.click(screen.getByRole("button", { name: "Assess M1" }));
  await user.type(await screen.findByLabelText("Comment"), "retain me");
  await user.click(screen.getByText("Save and Leave"));
  await screen.findByText(/Save failed/);
  await user.click(screen.getByRole("button", { name: "M2" }));
  expect(document.querySelector("#task-M2")).toHaveClass("active-task");
  expect(screen.getByLabelText("Comment")).toHaveValue("retain me");
  mock.recover();
  await user.click(screen.getByText("Retry save"));
  await screen.findByText("Draft saved");
  await user.click(screen.getByText("Save and Leave"));
  await user.click(screen.getByRole("button", { name: "Assess M2" }));
  await screen.findByRole("region", { name: "Clinical Assessment for M2" });
  expect(mock.saves[0].response).toEqual({ comment: "retain me" });
  localStorage.clear();
});

test("section focus and footer navigation only highlight; leaving does not create an empty draft", async () => {
  localStorage.setItem("amsagent.annotator", "reviewer");
  const mock = annotationMock();
  render(<AnalysisDetail id="a" />);
  const user = userEvent.setup();
  await screen.findByText("Case summary.");
  await user.click(screen.getByText("Answer for E3."));
  expect(screen.getByRole("button", { name: "E3" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await user.click(screen.getByText("Next", { exact: true }));
  expect(screen.getByRole("button", { name: "E4" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.queryByRole("region", { name: /Clinical Assessment for/ })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Assess E4" }));
  await screen.findByLabelText("Comment");
  await user.click(screen.getByText("Save and Leave", { exact: true }));
  expect(mock.saves).toHaveLength(0);
  localStorage.clear();
});

test("diagnostics saves and leaves annotation, blocks failed saves, and restores review controls", async () => {
  localStorage.setItem("amsagent.annotator", "reviewer");
  const mock = annotationMock(true);
  render(<AnalysisDetail id="a" />);
  const user = userEvent.setup();
  await screen.findByText("Case summary.");
  expect(mock.traces).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Assess M1" }));
  await user.type(await screen.findByLabelText("Comment"), "keep draft");
  expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Diagnostics" }));
  await screen.findByText(/Save failed/);
  expect(mock.traces).toEqual([]);
  expect(screen.getByLabelText("Comment")).toHaveValue("keep draft");
  mock.recover();
  await user.click(screen.getByRole("button", { name: "Diagnostics" }));
  await screen.findByTestId("llm-trace");
  expect(mock.traces).toEqual(["M1"]);
  expect(mock.saves.at(-1)?.response).toEqual({ comment: "keep draft" });
  expect(screen.queryByRole("button", { name: /^Assess / })).toBeNull();
  expect(screen.queryByRole("region", { name: /Clinical Assessment for/ })).toBeNull();
  expect(screen.getByRole("button", { name: "M1" })).toHaveClass("draft");
  expect(screen.getByText("Provider-returned reasoning")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "F8" }));
  await waitFor(() => expect(mock.traces).toEqual(["M1", "F8"]));
  expect(screen.getAllByTestId("llm-trace")).toHaveLength(1);
  expect(document.querySelectorAll(".task-section")).toHaveLength(24);
  await user.click(screen.getByRole("button", { name: "Review" }));
  expect(screen.queryByText("Provider-returned reasoning")).toBeNull();
  expect(screen.getAllByRole("button", { name: /^Assess / })).toHaveLength(
    24,
  );
  expect(screen.queryByRole("region", { name: /Clinical Assessment for/ })).toBeNull();
  expect(screen.getByRole("button", { name: "M1" })).toHaveClass("draft");
  localStorage.clear();
});

test("a citation in an inactive task opens on its first click", async () => {
  const ck = "CK-0123456789abcdef0123";
  mockReview((op) =>
    op === "review_payload"
      ? {
          ...payload,
          report: {
            ...payload.report,
            blocks: payload.report.blocks.map((b) =>
              b.kind === "task" && "task_id" in b && b.task_id === "F4"
                ? { ...b, markdown: `Evidence [${ck}].` }
                : b,
            ),
          },
        }
      : op === "knowledge_passage"
        ? {
            passage_id: ck,
            document_title: "Current reference",
            section_path: [],
            text: "Evidence text",
          }
        : undefined,
  );
  render(<AnalysisDetail id="a" />);
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: ck }));
  expect(
    await screen.findByRole("dialog", { name: "External Clinical Evidence" }),
  ).toBeVisible();
  expect(await screen.findByText("Evidence text")).toBeVisible();
});

test("safe review failure remains visible when source inventory is unavailable", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: !url.endsWith("workspace_inventory"),
      json: async () => ({
        ...payload,
        reviewable: false,
        report: null,
        review_status: {
          code: "integrity_failure",
          message: "Report or input identity could not be verified.",
        },
      }),
    })),
  );
  render(<AnalysisDetail id="a" />);
  expect(await screen.findByRole("status")).toHaveTextContent(
    "Report or input identity could not be verified.",
  );
  expect(screen.getByRole("button", { name: "Source Data" })).toBeDisabled();
  expect(
    screen.queryByRole("button", { name: "Assess M1" }),
  ).not.toBeInTheDocument();
});
