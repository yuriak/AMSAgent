"""Generic Markdown sections, preserving text instead of reconstructing Markdown."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise

import yaml
from markdown_it import MarkdownIt

from ..preparation import canonical_json, digest_bytes
from .contracts import Passage

PARSER = MarkdownIt("commonmark")


@dataclass(frozen=True)
class SegmentationConfig:
    max_tokens: int = 384
    version: str = "headings-blocks-1"

    def __post_init__(self):
        if self.max_tokens < 16:
            raise ValueError("max_tokens must be at least 16")


def read_document(raw: bytes):
    content = raw.decode("utf-8-sig")
    lines = content.splitlines(keepends=True)
    metadata = {}
    body = content
    if lines and lines[0].strip() == "---":
        end = next((i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."}), None)
        if end is None:
            raise ValueError("Unclosed front matter")
        metadata = yaml.safe_load("".join(lines[1:end])) or {}
        if not isinstance(metadata, dict):
            raise ValueError("Front matter must be a mapping")
        body = "".join(lines[end + 1 :])
    # These are explicit placeholder conventions, not a content-quality classifier.
    usable = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    usable = re.sub(r"(?m)^\s*#{1,6}\s+.*$", "", usable).strip()
    if not usable or re.fullmatch(
        r"[\s_#*`-]*(?:CONTENT_PLACEHOLDER|PLACEHOLDER|TODO|TBD|COMING SOON)[\s_#*`.!-]*",
        usable,
        re.IGNORECASE,
    ):
        raise ValueError("Empty or placeholder document")
    if not any(
        t.type in {"paragraph_open", "fence", "code_block", "html_block"}
        for t in PARSER.parse(usable)
    ):
        raise ValueError("No usable body content")
    return metadata, body


def _bounded(text: str, prefix: str, limit: int, count: Callable[[str], int]):
    """Pack source blocks, then split a too-large block without dropping characters."""
    if count(prefix + text) <= limit:
        return [text]
    lines = text.splitlines(keepends=True)
    starts = {0, len(lines)}
    for token in PARSER.parse(text):
        if token.level == 0 and token.map:
            starts.update(token.map)
    points = sorted(starts)
    blocks = ["".join(lines[a:b]) for a, b in pairwise(points)]
    chunks = []
    current = ""
    for block in blocks:
        if count(prefix + current + block) <= limit:
            current += block
            continue
        if current.strip():
            chunks.append(current.strip())
        current = ""
        while block and count(prefix + block) > limit:
            lo, hi = 1, len(block)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if count(prefix + block[:mid]) <= limit:
                    lo = mid
                else:
                    hi = mid - 1
            if count(prefix + block[:lo]) > limit:
                raise ValueError("Heading/title exceeds passage budget")
            boundary = max(block.rfind(" ", 0, lo), block.rfind("\n", 0, lo))
            cut = boundary + 1 if boundary > lo // 2 else lo
            if block[:cut].strip():
                chunks.append(block[:cut].strip())
            block = block[cut:]
        current = block
    if current.strip():
        chunks.append(current.strip())
    return chunks


def passages_for(path, metadata, body, *, config, count_tokens):
    lines = body.splitlines(keepends=True)
    tokens = PARSER.parse(body)
    headings = []
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            headings.append((token.map[0], int(token.tag[1:]), tokens[i + 1].content))
    title = str(metadata.get("title") or (headings[0][2] if headings else path.rsplit("/", 1)[-1]))
    doc_id = "DOC-" + digest_bytes(path.encode())[:16]
    boundaries = [(0, 0, "")] if not headings or headings[0][0] > 0 else []
    boundaries += headings
    stack = []
    result = []
    for i, (start, level, heading) in enumerate(boundaries):
        if level:
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
        section_path = tuple(value for _, value in stack)
        end = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(lines)
        text = "".join(lines[start:end]).strip()
        # Headings alone carry context to children but are not standalone passages.
        if not text or not any(
            t.type not in {"heading_open", "inline", "heading_close"} for t in PARSER.parse(text)
        ):
            continue
        prefix = title + "\n" + " > ".join(section_path) + "\n\n"
        if count_tokens(prefix) >= config.max_tokens:
            raise ValueError("Heading/title exceeds passage budget")
        for part in _bounded(text, prefix, config.max_tokens, count_tokens):
            identity = canonical_json([doc_id, section_path, re.sub(r"\s+", " ", part).strip()])
            result.append(
                Passage(
                    "CK-" + digest_bytes(identity.encode())[:20],
                    doc_id,
                    title,
                    str(metadata["version"]) if metadata.get("version") is not None else None,
                    str(metadata["date"]) if metadata.get("date") is not None else None,
                    str(metadata["source_url"]) if metadata.get("source_url") is not None else None,
                    path,
                    section_path,
                    part,
                    prefix + part,
                )
            )
    return result
