from __future__ import annotations

import re
from typing import Any

import pandas as pd

from .fields import DATETIME_COLUMNS, NOT_AVAILABLE, SAFE_TABLE_COLUMNS


def _clean(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).replace("\r\n", "\n").replace("\r", "\n").strip()


def _fmt(value: Any) -> str:
    if value is None:
        return NOT_AVAILABLE
    try:
        if pd.isna(value):
            return NOT_AVAILABLE
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = _clean(value)
    return text or NOT_AVAILABLE


def _has_value(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return bool(_clean(value)) if isinstance(value, str) else True


def _md_cell(value: Any) -> str:
    if not _has_value(value):
        return ""
    return _fmt(value).replace("|", "\\|").replace("\n", "<br>")


def _markdown_table(frame: pd.DataFrame, columns: list[tuple[str, str]]) -> str:
    if frame.empty:
        return "_No records._"
    header = "| " + " | ".join(label for _, label in columns) + " |"
    divider = "| " + " | ".join("---" for _ in columns) + " |"
    rows = [header, divider]
    for _, row in frame.iterrows():
        rows.append("| " + " | ".join(_md_cell(row.get(column)) for column, _ in columns) + " |")
    return "\n".join(rows)


def _kv(items: list[tuple[str, Any]]) -> str:
    return "\n".join(f"- **{label}:** {_fmt(value)}" for label, value in items)


def _as_frame(name: str, records: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(records, columns=SAFE_TABLE_COLUMNS[name] if not records else None)
    for column in DATETIME_COLUMNS.intersection(frame.columns):
        frame[column] = pd.to_datetime(frame[column], errors="coerce", format="mixed")
    return frame


def _joined_values(series: pd.Series) -> str:
    values = sorted({_clean(value) for value in series if _clean(value)})
    return "; ".join(values)


def _format_bcx_blob_for_display(value: Any) -> str:
    """Preserve source wording while making explicit source separators visible."""
    text = _clean(value)
    if not text:
        return NOT_AVAILABLE
    parts = [
        re.sub(r"[ \t]+", " ", part).strip() for part in re.split(r"\s+\.\s+", text) if part.strip()
    ]
    if len(parts) <= 1:
        return text
    return "\n".join(f"- {part}" for part in parts)
