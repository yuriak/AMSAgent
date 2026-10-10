import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test, vi } from "vitest";
import { AnnotationCompletion } from "./AnnotationCompletion";
import { AnalysisTable } from "./AnalysisTable";
import type { Analysis } from "./api";

test("completion export tracks exact analysis, annotator and submitted revision", async () => {
  vi.stubGlobal("fetch", vi.fn(async (_url, init) => {
    const p = JSON.parse(init.body);
    return {ok:true, json: async () => ({saved:24, submitted:p.annotator_id === "A" ? 24 : 23,total:24,complete:p.annotator_id === "A"})};
  }));
  const view = render(<AnnotationCompletion analysis="analysis-1" annotator="B" />);
  await screen.findByText(/23\/24 submitted/);
  expect(screen.queryByRole("link")).toBeNull();
  view.rerender(<AnnotationCompletion analysis="analysis-1" annotator="A" revision="submitted" />);
  const link = await screen.findByRole("link",{name:"Export annotations"});
  expect(link).toHaveAttribute("href","/analyses/analysis-1/annotation-export?format=csv&annotator_id=A");
  await userEvent.selectOptions(screen.getByRole("combobox"),"jsonl");
  expect(link.getAttribute("href")).toContain("format=jsonl");
});

test("case groups retain every repeated engine and endpoint row and actions", async () => {
  localStorage.removeItem("amsagent.annotator");
  const rows = ["llm","agentic","llm"].map((engine,i) => ({id:`analysis-${i}`,case_id:"case",engine,endpoint_name:`endpoint-${i}`,model:"model",status:"completed",jobs:[],can_retry:true} as unknown as Analysis));
  render(<AnalysisTable rows={rows} caseName={() => "Case example"} openDetail={vi.fn()} busy={false} cancel={vi.fn()} retry={vi.fn()} runAgain={vi.fn()} />);
  expect(screen.getAllByText("Open analysis")).toHaveLength(3);
  expect(screen.getAllByText("Run Again")).toHaveLength(3);
  const group = screen.getByRole("button",{name:"Case example · 3 analyses"});
  await userEvent.click(group);
  await waitFor(() => expect(screen.queryAllByText("Open analysis")).toHaveLength(0));
  await userEvent.click(group);
  expect(screen.getAllByText("Retry")).toHaveLength(3);
});
