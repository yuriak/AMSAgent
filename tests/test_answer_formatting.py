import json

import pytest

from amsagent.engines.answer_formatting import nest_answer_headings
from amsagent.engines.llm import LLMReasoningEngine, TaskResponse
from amsagent.execution import RunExecutor


@pytest.mark.parametrize(
    "answer,expected",
    [
        (
            "## Observations\n\nFinding.\n### Detail\nEvidence.",
            "### Observations\n\nFinding.\n#### Detail\nEvidence.",
        ),
        (
            "# Interpretation\n\nEvidence.\n## Action\nPlan.",
            "### Interpretation\n\nEvidence.\n#### Action\nPlan.",
        ),
        ("Observations\n============\n\nEvidence.", "### Observations\n\nEvidence."),
        ("Observations\n------------\n\nEvidence.", "### Observations\n\nEvidence."),
    ],
)
def test_nested_answer_preserves_content(answer, expected):
    assert nest_answer_headings(answer) == expected


def test_code_quotes_lists_and_already_nested_headings_unchanged():
    text = "### Findings\n\nEvidence.\n```markdown\n## Literal heading\n```\n\n> ## Quoted\n\n- ## List\n"
    assert nest_answer_headings(text) == text


async def test_real_heading_failure_shape_has_full_task_coverage(prepared, tasks, tmp_path):
    class Backend:
        identity = "heading-answer-fixture"

        async def complete(self, request):
            return TaskResponse(
                "## Observations\n\nPatient evidence.\n\n## Interpretation\n\nClinical interpretation."
            )

    engine = LLMReasoningEngine(Backend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "completed" and len(result.validation.covered_tasks) == 24
    assert all(
        "Patient evidence." in s.body and "Clinical interpretation." in s.body
        for s in result.validation.sections
    )
    trace = json.loads(
        (tmp_path / "runs" / run.id / "attempts/0001/task_traces/M1.json").read_text()
    )
    assert trace["final_answer"].startswith("## Observations")
    assert trace["answer_heading_adjusted"] is True


async def test_task_like_generated_heading_still_fails_validation(prepared, tasks, tmp_path):
    class Backend:
        identity = "duplicate-task-fixture"

        async def complete(self, request):
            return TaskResponse("## M1. unexpected task heading\n\nEvidence.")

    engine = LLMReasoningEngine(Backend())
    executor = RunExecutor(tmp_path / "runs")
    run = executor.create_run(prepared, engine, tasks)
    result = await executor.execute(run, prepared, engine, tasks)
    assert result.status == "failed" and result.failure_code == "invalid_report"
    assert any(i.code == "duplicate_task" for i in result.validation.issues)
