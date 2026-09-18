"""Nest a generated answer's headings below its enclosing clinical question."""

import re

from markdown_it import MarkdownIt


def nest_answer_headings(markdown: str) -> str:
    """Change heading markers only; retain prose, lists, tables and fenced code.

    Standalone answers may use h1/h2 headings. When placed below an h2 question,
    those headings must be nested so they cannot terminate the question's body.
    Task-like heading text is not removed: the shared validator still detects
    duplicated/unknown task identities.
    """
    tokens = MarkdownIt("commonmark").parse(markdown)
    headings = [
        (i, t)
        for i, t in enumerate(tokens)
        if t.type == "heading_open" and t.level == 0 and t.map is not None
    ]
    shift = max(0, 3 - min((int(t.tag[1:]) for _, t in headings), default=3))
    if not shift:
        return markdown
    lines = markdown.splitlines(keepends=True)
    for index, token in reversed(headings):
        start, end = token.map
        depth = min(6, int(token.tag[1:]) + shift)
        line = lines[start]
        if re.match(r"^ {0,3}#{1,6}(?:\s|$)", line):
            lines[start] = re.sub(
                r"^( {0,3})#{1,6}(?=\s|$)", lambda m, depth=depth: m[1] + "#" * depth, line, count=1
            )
        else:
            # Setext headings become nested ATX headings; inline wording survives.
            title = tokens[index + 1].content.replace("\n", " ")
            newline = "\n" if lines[end - 1].endswith("\n") else ""
            lines[start:end] = ["#" * depth + " " + title + newline]
    return "".join(lines)
