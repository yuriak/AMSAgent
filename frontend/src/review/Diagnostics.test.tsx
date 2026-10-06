import { render, screen, within } from "@testing-library/react";
import { test, expect, vi } from "vitest";
import { Diagnostics, eventMatches } from "./Diagnostics";

test("tool errors remain available under both Tool and Error filters", () => {
  for (const returncode of [2, "1", -9]) {
    const event = {
      role: "tool",
      content: "search_clinical_knowledge",
      extra: { returncode },
    };
    expect(eventMatches(event, "Tool")).toBe(true);
    expect(eventMatches(event, "Error")).toBe(true);
    expect(eventMatches(event, "Search")).toBe(true);
  }
  expect(
    eventMatches({ role: "tool", extra: { returncode: 0 } }, "Error"),
  ).toBe(false);
  expect(
    eventMatches({ role: "assistant", extra: { has_error: true } }, "Error"),
  ).toBe(true);
});

test("retained retrieval judgments, nested passages and call metadata have dedicated sections", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => ({
      ok: true,
      json: async () =>
        url.endsWith("diagnostics_index")
          ? { attempts: [{ attempt: 1, status: "completed" }] }
          : {
              available: true,
              engine: "llm",
              metadata: { status: "completed", elapsed_seconds: 20 },
              trace: {
                preliminary_assessment: "Initial assessment",
                retrieval: {
                  requested: true,
                  queries: ["culture review"],
                  filter: {
                    status: "completed",
                    judgments: [
                      {
                        passage_id: "CK-one",
                        useful: true,
                        reason: "Addresses the question",
                      },
                    ],
                  },
                  results: [
                    {
                      passage: {
                        passage_id: "CK-one",
                        document_title: "Reference title",
                        section_path: ["Review"],
                        text: "Accepted reference text",
                      },
                    },
                  ],
                },
                final_answer: "Final recommendation",
                model_calls: [
                  {
                    elapsed_seconds: 5,
                    finish_reason: "stop",
                    usage: { input_tokens: 20, output_tokens: 10 },
                    reasoning_content: "Diagnostic reasoning",
                  },
                ],
              },
            },
    })),
  );
  render(
    <Diagnostics
      id="a"
      task="F1"
      engine="llm"
      files={[]}
      onSource={vi.fn()}
      onKnowledge={vi.fn()}
    />,
  );
  const trace = await screen.findByTestId("llm-trace");
  expect(within(trace).getByText("Accepted reference text")).toBeVisible();
  expect(within(trace).getByText("Reference title")).toBeVisible();
  expect(within(trace).getByText("Diagnostic reasoning")).toBeVisible();
  expect(within(trace).getByText("stop")).toBeVisible();
  expect(
    within(trace).getByText(/Addresses the question/, {
      selector: ".diagnostic-code",
    }),
  ).toBeVisible();
});

test("linked failed execution can be inspected without leaving the selected report", async () => {
  const user = (await import("@testing-library/user-event")).default.setup();
  const fetcher = vi.fn(async (url: string, options: RequestInit) => {
    const body = JSON.parse(String(options.body));
    return {
      ok: true,
      json: async () =>
        url.endsWith("diagnostics_index")
          ? {
              attempts: [
                {
                  attempt: 1,
                  status:
                    body.identifier === "current" ? "completed" : "failed",
                },
              ],
              previous_analyses:
                body.identifier === "current"
                  ? [{ id: "previous", status: "failed" }]
                  : [],
            }
          : {
              engine: "agentic",
              available: false,
              metadata: {
                status: body.identifier === "current" ? "completed" : "failed",
                usage: null,
              },
            },
    };
  });
  vi.stubGlobal("fetch", fetcher);
  render(
    <Diagnostics
      id="current"
      task="M1"
      engine="agentic"
      files={[]}
      onSource={vi.fn()}
      onKnowledge={vi.fn()}
    />,
  );
  await user.selectOptions(
    await screen.findByLabelText("Execution"),
    "previous",
  );
  await screen.findByRole("option", { name: "1 · failed" });
  expect(
    fetcher.mock.calls.some(
      ([url, options]) =>
        url.endsWith("diagnostics_trace") &&
        JSON.parse(String(options.body)).identifier === "previous",
    ),
  ).toBe(true);
});
