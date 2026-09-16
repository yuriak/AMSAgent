"""Case linkage, report versions and clinical time windows."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from .source import CASE_KEY_COLUMNS, json_value


def _case_rows(frame: pd.DataFrame, cohort_row: pd.Series) -> pd.DataFrame:
    mask = pd.Series(True, index=frame.index)
    for column in CASE_KEY_COLUMNS:
        mask &= frame[column].eq(cohort_row[column])
    return frame.loc[mask].copy()


def _normalise_report_text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _report_status_rank(value: Any) -> int:
    text = re.sub(r"[^a-z]+", " ", str(value).lower()).strip()
    if "auth" in text and "verified" in text:
        return 3
    if "verified" in text:
        return 2
    if "modified" in text:
        return 1
    return 0


def _canonical_rast_candidates(
    reports: pd.DataFrame,
) -> tuple[pd.DataFrame, int]:
    flagged = reports[reports["is_anchor_rast"].fillna(False)].copy()
    if flagged.empty:
        return flagged, 0

    flagged["_normalised_report_text"] = flagged["report_text"].map(_normalise_report_text)
    fingerprint = [
        "report_accession",
        "document_datetime",
        "_normalised_report_text",
    ]
    flagged["_status_rank"] = flagged["report_status"].map(_report_status_rank)
    flagged = flagged.sort_values(
        fingerprint + ["_status_rank", "_source_row_number"],
        na_position="first",
    )
    canonical = flagged.groupby(fingerprint, dropna=False, sort=False, as_index=False).tail(1)
    canonical = canonical.sort_values(
        ["document_datetime", "_source_row_number"], na_position="first"
    )
    duplicate_versions = int(len(flagged) - len(canonical))
    return canonical.drop(columns=["_status_rank"]), duplicate_versions


def _window_mask(
    frame: pd.DataFrame,
    column: str,
    start: pd.Timestamp | None,
    end: pd.Timestamp,
) -> pd.Series:
    mask = frame[column].notna() & frame[column].le(end)
    if start is not None:
        mask &= frame[column].ge(start)
    return mask


def _microbiology_safe_mask(
    frame: pd.DataFrame,
    cohort_row: pd.Series,
    reference_time: pd.Timestamp,
) -> pd.Series:
    anchor_cult = pd.Timestamp(cohort_row["anchor_cult"])
    collection_mask = _window_mask(
        frame,
        "collected_at",
        pd.Timestamp(anchor_cult - pd.DateOffset(months=6)),
        reference_time,
    )
    availability_mask = frame["verified_at"].notna() & frame["verified_at"].le(reference_time)
    return collection_mask & availability_mask


def _susceptibility_safe_mask(
    frame: pd.DataFrame,
    cohort_row: pd.Series,
    reference_time: pd.Timestamp,
) -> pd.Series:
    anchor_cult = pd.Timestamp(cohort_row["anchor_cult"])
    collection_mask = _window_mask(
        frame,
        "collected_at",
        pd.Timestamp(anchor_cult - pd.DateOffset(months=6)),
        reference_time,
    )
    availability_mask = frame["valid_from"].notna() & frame["valid_from"].le(reference_time)
    validity_mask = frame["valid_until"].notna() & frame["valid_until"].ge(reference_time)
    return collection_mask & availability_mask & validity_mask


def _case_id(row: pd.Series) -> str:
    return "::".join(str(row[column]) for column in CASE_KEY_COLUMNS + ["cohort_accession"])


def _frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [
        {column: json_value(value) for column, value in row.items()}
        for row in frame.to_dict(orient="records")
    ]


def _sort_rows(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    available = [column for column in columns if column in frame.columns]
    return frame.sort_values(available, kind="stable", na_position="last")


def _canonical_anchor_reports(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame.copy()
    canonical = frame.copy()
    canonical["_normalised_report_text"] = canonical["report_text"].map(_normalise_report_text)
    canonical["_status_rank"] = canonical["report_status"].map(_report_status_rank)
    fingerprint = [
        "report_accession",
        "document_datetime",
        "_normalised_report_text",
    ]
    canonical = canonical.sort_values(
        fingerprint + ["_status_rank", "_source_row_number"],
        kind="stable",
        na_position="first",
    )
    canonical = canonical.groupby(fingerprint, dropna=False, sort=False, as_index=False).tail(1)
    return _sort_rows(
        canonical.drop(columns=["_normalised_report_text", "_status_rank"]),
        ["document_datetime", "_source_row_number"],
    )


def _canonical_susceptibility_versions(
    frame: pd.DataFrame,
) -> tuple[pd.DataFrame, int]:
    """Select the latest source version for any overlapping logical AST row."""
    if frame.empty:
        return frame.copy(), 0
    logical_key = [
        "susceptibility_accession",
        "collected_at",
        "organism",
        "antibiotic",
    ]
    canonical = frame.sort_values(
        logical_key + ["valid_from", "valid_until", "update_count", "_source_row_number"],
        kind="stable",
        na_position="first",
    )
    canonical = canonical.groupby(logical_key, dropna=False, sort=False, as_index=False).tail(1)
    removed = int(len(frame) - len(canonical))
    return canonical, removed
