"""Document-first report parsing and structural validation; no clinical judgments."""

import re
from collections import Counter
from dataclasses import dataclass

from markdown_it import MarkdownIt

from .tasks import TaskPackage

_TASK_HEADING = re.compile(
    r"^(?:Question\s+)?(?P<id>[A-Z]\d+)(?=$|[\s.:—)\-])"
    r"[\s.:—)\-]*(?P<title>.*)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ClinicalReviewReport:
    markdown: str


@dataclass(frozen=True)
class ReportSection:
    task_id: str
    title: str
    body: str
    start_line: int
    end_line: int
    has_content: bool


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    task_id: str | None = None
    line: int | None = None
    severity: str = "error"


@dataclass(frozen=True)
class ReportValidation:
    report: ClinicalReviewReport
    sections: tuple[ReportSection, ...]
    issues: tuple[ValidationIssue, ...]
    covered_tasks: tuple[str, ...]

    @property
    def valid(self) -> bool:
        return not any(issue.severity == "error" for issue in self.issues)


def _has_content(markdown: str) -> bool:
    tokens = MarkdownIt("commonmark").parse(markdown)
    for index, token in enumerate(tokens):
        if token.type in {"fence", "code_block"} and token.content.strip():
            return True
        if (
            token.type == "inline"
            and (not index or tokens[index - 1].type != "heading_open")
            and any(
                child.type in {"text", "code_inline", "image"} and child.content.strip()
                for child in token.children or []
            )
        ):
            return True
    return False


def validate_report(report: ClinicalReviewReport, package: TaskPackage) -> ReportValidation:
    """Index real Markdown headings, ignoring headings inside quotes, lists and code.

    Task sections may use ATX heading levels 1–6. A non-task heading at the same
    or shallower depth terminates a section. Line spans are one-based, end-exclusive.
    Original Markdown and section bodies are retained without rewriting.
    """
    text = report.markdown
    lines = text.splitlines(keepends=True)
    tokens = MarkdownIt("commonmark").parse(text)
    headings = []
    issues: list[ValidationIssue] = []
    for index, token in enumerate(tokens):
        if token.type != "heading_open" or token.level != 0 or token.map is None:
            continue
        title = tokens[index + 1].content
        match = _TASK_HEADING.fullmatch(title)
        # Setext task headings are outside the small supported report grammar.
        if match and not lines[token.map[0]].lstrip().startswith("#"):
            issues.append(
                ValidationIssue(
                    "malformed_heading",
                    "Use an ATX (#) task heading",
                    match["id"].upper(),
                    token.map[0] + 1,
                )
            )
            match = None
        headings.append((token.map[0], token.map[1], int(token.tag[1:]), match))

    sections: list[ReportSection] = []
    for index, (start, body_start, depth, match) in enumerate(headings):
        if match is None:
            continue
        end = len(lines)
        for next_start, _, next_depth, next_match in headings[index + 1 :]:
            if next_match is not None or next_depth <= depth:
                end = next_start
                break
        body = "".join(lines[body_start:end])
        sections.append(
            ReportSection(
                match["id"].upper(),
                match["title"],
                body,
                start + 1,
                end + 1,
                _has_content(body),
            )
        )

    expected = tuple(task.id for task in package.tasks)
    canonical = {task.id: task.question for task in package.tasks}
    counts = Counter(section.task_id for section in sections)
    if not sections:
        issues.append(ValidationIssue("unparseable", "No supported task headings found"))
    for task_id in expected:
        if not counts[task_id]:
            issues.append(
                ValidationIssue("missing_task", "Required task section is missing", task_id)
            )
        elif counts[task_id] > 1:
            issues.append(ValidationIssue("duplicate_task", "Task appears more than once", task_id))
    for section in sections:
        if section.task_id not in canonical:
            issues.append(
                ValidationIssue(
                    "unknown_task",
                    "Unknown task identity",
                    section.task_id,
                    section.start_line,
                )
            )
        elif section.title != canonical[section.task_id]:
            issues.append(
                ValidationIssue(
                    "heading_drift",
                    "Heading differs from canonical question; identity retained",
                    section.task_id,
                    section.start_line,
                    "warning",
                )
            )
        if not section.has_content:
            issues.append(
                ValidationIssue(
                    "empty_task",
                    "Task has no answer body",
                    section.task_id,
                    section.start_line,
                )
            )
    found = tuple(section.task_id for section in sections)
    if set(found) == set(expected) and all(counts[t] == 1 for t in expected) and found != expected:
        issues.append(ValidationIssue("task_order", "Task sections are not in canonical order"))
    covered = tuple(t for t in expected if any(s.task_id == t and s.has_content for s in sections))
    return ReportValidation(report, tuple(sections), tuple(issues), covered)
