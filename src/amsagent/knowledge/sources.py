"""Extension-driven UTF-8 source ingestion, without source-specific interpretation."""

import csv
import io
import re
from collections.abc import Callable
from dataclasses import dataclass

from ..preparation import canonical_json, digest_bytes
from .contracts import Passage
from .ingestion import passages_for, read_document


@dataclass(frozen=True)
class IngestedSource:
    metadata: dict
    passages: list[Passage]
    diagnostics: dict


@dataclass(frozen=True)
class SourceHandler:
    name: str
    version: str
    ingest: Callable


def _text(raw):
    text = raw.decode("utf-8-sig")
    if not text.strip() or re.fullmatch(
        r"[\s_#*`-]*(?:CONTENT_PLACEHOLDER|PLACEHOLDER|TODO|TBD|COMING SOON)[\s_#*`.!-]*",
        text,
        re.IGNORECASE,
    ):
        raise ValueError("Empty or placeholder document")
    return text


def _lossless_parts(text, prefix, limit, count):
    """Prefer paragraph/line/word boundaries; concatenate parts to recover exact text."""
    if count(prefix) >= limit:
        raise ValueError("Title exceeds passage budget")
    parts = []
    while text:
        if count(prefix + text) <= limit:
            parts.append(text)
            break
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if count(prefix + text[:mid]) <= limit:
                lo = mid
            else:
                hi = mid - 1
        if not lo:
            raise ValueError("Cannot fit a source character within passage budget")
        cut = lo
        for boundary in ("\n\n", "\n", " "):
            pos = text.rfind(boundary, 0, lo)
            if pos >= lo // 2:
                candidate = pos + len(boundary)
                if count(prefix + text[:candidate]) <= limit:
                    cut = candidate
                    break
        parts.append(text[:cut])
        text = text[cut:]
    return parts


def _passages(path, text, identity, *, config, count_tokens):
    title = path.rsplit("/", 1)[-1]
    doc_id = "DOC-" + digest_bytes(path.encode())[:16]
    prefix = title + "\n\n"
    parts = _lossless_parts(text, prefix, config.max_tokens, count_tokens)
    result = []
    for index, part in enumerate(parts):
        # Row identity includes exact ordered fields, independent of source row position.
        key = [doc_id, identity] if len(parts) == 1 else [doc_id, identity, index, part]
        result.append(
            Passage(
                "CK-" + digest_bytes(canonical_json(key).encode())[:20],
                doc_id,
                title,
                None,
                None,
                None,
                path,
                (),
                part,
                prefix + part,
            )
        )
    return result


def markdown(path, raw, *, config, count_tokens):
    metadata, body = read_document(raw)
    return IngestedSource(
        metadata, passages_for(path, metadata, body, config=config, count_tokens=count_tokens), {}
    )


def plain_text(path, raw, *, config, count_tokens):
    text = _text(raw)
    # Stable text-fragment identity, without treating markup-like text as headings.
    title = path.rsplit("/", 1)[-1]
    parts = _lossless_parts(text, title + "\n\n", config.max_tokens, count_tokens)
    passages = []
    for part in parts:
        passages.extend(
            _passages(path, part, ["text-1", part], config=config, count_tokens=count_tokens)
        )
    return IngestedSource({}, passages, {})


def delimited_table(path, raw, *, config, count_tokens):
    text = _text(raw)
    delimiter = "\t" if path.rsplit(".", 1)[-1].casefold() == "tsv" else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        header = next(reader)
        names = [name.strip() for name in header]
        if not header or not all(names) or len(set(names)) != len(names):
            raise ValueError("Table header must have nonempty, unique column names")
        passages = []
        records = set()
        row_count = blank_rows = oversized_rows = 0
        for row in reader:
            if not row:  # Empty physical lines are not logical records; ['', ''] is a record.
                blank_rows += 1
                continue
            if len(row) != len(header):
                raise ValueError(
                    f"Table row ending at line {reader.line_num} has wrong column count"
                )
            row_count += 1
            identity = ["table-1", list(zip(header, row))]
            records.add(canonical_json(identity))
            rendered = "\n".join(
                f"{name}:" + (f" {value}" if value else "") for name, value in zip(header, row)
            )
            extracted = _passages(
                path, rendered, identity, config=config, count_tokens=count_tokens
            )
            oversized_rows += len(extracted) > 1
            passages.extend(extracted)
        if not row_count:
            raise ValueError("Table contains no data records")
    except (csv.Error, StopIteration) as exc:
        raise ValueError("Malformed delimited table") from exc
    return IngestedSource(
        {},
        passages,
        {
            "raw_row_count": row_count,
            "unique_record_count": len(records),
            "unique_row_passage_count": len({p.passage_id for p in passages}),
            "oversized_row_count": oversized_rows,
            "blank_line_count": blank_rows,
        },
    )


MARKDOWN = SourceHandler("markdown", "headings-blocks-1", markdown)
TABLE = SourceHandler("delimited-table", "ordered-records-1", delimited_table)
TEXT = SourceHandler("plain-text", "lossless-blocks-1", plain_text)
SOURCE_HANDLERS = {
    **dict.fromkeys((".md", ".markdown"), MARKDOWN),
    **dict.fromkeys((".csv", ".tsv"), TABLE),
    **dict.fromkeys((".txt", ".text", ".rst", ".yaml", ".yml", ".toml", ".json"), TEXT),
}
