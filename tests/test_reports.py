import pytest

from amsagent.reports import ClinicalReviewReport, validate_report


def report_text(tasks, *, omit=(), empty=()):
    return (
        "# Clinical Review Report\n\n"
        + "\n\n".join(
            f"## {t.id}. {t.question}\n\n" + ("" if t.id in empty else f"Synthetic body {t.id}.")
            for t in tasks.tasks
            if t.id not in omit
        )
        + "\n"
    )


def codes(result):
    return {issue.code for issue in result.issues if issue.severity == "error"}


def test_complete_report_retains_prose_and_line_spans(tasks):
    text = report_text(tasks).replace("Synthetic body M1.", "A paragraph.\n\n- One item\n- β item")
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert result.valid
    assert len(result.sections) == len(result.covered_tasks) == 24
    assert not result.issues
    assert result.report.markdown == text
    for section in result.sections:
        original = text.splitlines(keepends=True)[section.start_line : section.end_line - 1]
        assert "".join(original) == section.body


@pytest.mark.parametrize("task_id", ["M1", "E10", "F8"])
def test_missing_task_fails(tasks, task_id):
    result = validate_report(ClinicalReviewReport(report_text(tasks, omit=(task_id,))), tasks)
    assert not result.valid
    assert "missing_task" in codes(result)
    assert task_id not in result.covered_tasks


def test_duplicate_fails_without_losing_duplicate_sections(tasks):
    text = report_text(tasks) + "\n## M1. Duplicate\n\nOther answer.\n"
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert not result.valid
    assert "duplicate_task" in codes(result)
    assert len([s for s in result.sections if s.task_id == "M1"]) == 2


@pytest.mark.parametrize("body", ["", " \n\t", "<!-- comment only -->", "### Evidence\n\n---"])
def test_empty_body_cannot_be_replaced_by_title_or_markup(tasks, body):
    text = report_text(tasks).replace("Synthetic body E5.", body)
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert not result.valid
    assert any(i.code == "empty_task" and i.task_id == "E5" for i in result.issues)


def test_non_task_group_heading_does_not_fill_empty_task(tasks):
    text = report_text(tasks, empty=("M6",)).replace(
        "## E1.",
        "## EMR group\n\nGroup introduction is not an M6 answer.\n\n## E1.",
    )
    assert "empty_task" in codes(validate_report(ClinicalReviewReport(text), tasks))


@pytest.mark.parametrize(
    "hidden",
    [
        "```markdown\n## M1. Example\nSome text\n```",
        "~~~\n## M1. Example\nSome text\n~~~",
        "> ## M1. Example\n> Some text",
        "    ## M1. Example\n    Some text",
        "- ## M1. Example\n  Some text",
        "<!--\n## M1. Example\nSome text\n-->",
        "Plain prose mentions M1 but is not its section.",
    ],
)
def test_non_section_mentions_do_not_count(tasks, hidden):
    text = hidden + "\n\n" + report_text(tasks, omit=("M1",))
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert not result.valid
    assert "M1" not in result.covered_tasks


def test_task_order_is_checked(tasks):
    text = "\n\n".join(f"## {t.id}. {t.question}\n\nBody" for t in reversed(tasks.tasks))
    assert codes(validate_report(ClinicalReviewReport(text), tasks)) == {"task_order"}


@pytest.mark.parametrize("heading", ["## M99. Unknown", "## Q1. Old question"])
def test_unknown_ids_fail(tasks, heading):
    text = report_text(tasks) + f"\n{heading}\n\nBody\n"
    assert "unknown_task" in codes(validate_report(ClinicalReviewReport(text), tasks))


def test_heading_variants_and_drift_are_diagnostic(tasks):
    text = "\n\n".join(
        f"{'#' * (i % 6 + 1)} Question {t.id}: Short title\n\nBody"
        for i, t in enumerate(tasks.tasks)
    )
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert result.valid
    assert len(result.issues) == 24
    assert all(i.code == "heading_drift" and i.severity == "warning" for i in result.issues)


@pytest.mark.parametrize("text", ["", "Not a report", "##M1\nNo space", "M1. Title\n===\nBody"])
def test_unparseable_or_unsupported_structure_fails(tasks, text):
    result = validate_report(ClinicalReviewReport(text), tasks)
    assert not result.valid
    assert "missing_task" in codes(result)
