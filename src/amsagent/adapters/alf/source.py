"""ALF workbook schema and source normalization."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class TableSpec:
    source_sheet: str
    columns: dict[str, str]
    identifiers: tuple[str, ...] = ()
    datetimes: tuple[str, ...] = ()
    booleans: tuple[str, ...] = ()
    integers: tuple[str, ...] = ()


CASE_KEY_COLUMNS = ["patient_id", "health_service_journey_id", "episode_id"]
COMMON_SOURCE_COLUMNS = {
    "patient_id": "patient_id",
    "health_service_journey_id": "health_service_journey_id",
    "episode_id": "episode_id",
    "anchor_cult": "anchor_cult",
    "anchor_rast": "anchor_rast",
}
TABLE_SPECS: dict[str, TableSpec] = {
    "cohort": TableSpec(
        source_sheet="anchor_bsi_epi",
        columns={
            "patient_id": "patient_id",
            "health_service_journey_id": "health_service_journey_id",
            "health_service_start_datetime": "health_service_start_datetime",
            "health_service_end_datetime": "health_service_end_datetime",
            "episode_id": "episode_id",
            "episode_type": "episode_type",
            "episode_start_datetime": "episode_start_datetime",
            "episode_end_datetime": "episode_end_datetime",
            "episode_admit_datetime": "episode_admit_datetime",
            "positive_org": "positive_organism",
            "accession_number": "cohort_accession",
            "anchor_cult": "anchor_cult",
            "anchor_rast": "anchor_rast",
            "collect_unit": "collection_unit",
            "collect_ward": "collection_ward",
        },
        identifiers=(
            "patient_id",
            "health_service_journey_id",
            "episode_id",
            "cohort_accession",
        ),
        datetimes=(
            "health_service_start_datetime",
            "health_service_end_datetime",
            "episode_start_datetime",
            "episode_end_datetime",
            "episode_admit_datetime",
            "anchor_cult",
            "anchor_rast",
        ),
    ),
    "anchor_reports": TableSpec(
        source_sheet="anchor_reports",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "anchor_accession_number": "report_accession",
            "type": "report_type",
            "status": "report_status",
            "document_date": "document_datetime",
            "blob_text": "report_text",
            "anchor_rast_flag": "is_anchor_rast",
            "gram_stain_flag": "is_gram_stain",
            "contamination_flag": "is_contamination",
        },
        identifiers=(
            "patient_id",
            "health_service_journey_id",
            "episode_id",
            "report_accession",
        ),
        datetimes=("anchor_cult", "anchor_rast", "document_datetime"),
        booleans=("is_anchor_rast", "is_gram_stain", "is_contamination"),
    ),
    "microbiology": TableSpec(
        source_sheet="micro_all",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "cult_accession_number": "culture_accession",
            "cult_collect_datetime": "collected_at",
            "cult_verified_datetime": "verified_at",
            "cult_organism": "organism",
            "cult_type": "culture_type",
            "cult_specimen": "specimen",
        },
        identifiers=(
            "patient_id",
            "health_service_journey_id",
            "episode_id",
            "culture_accession",
        ),
        datetimes=("anchor_cult", "anchor_rast", "collected_at", "verified_at"),
    ),
    "susceptibilities": TableSpec(
        source_sheet="susceptibilities",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "accession_number": "susceptibility_accession",
            "collect_datetime": "collected_at",
            "organism": "organism",
            "abx": "antibiotic",
            "sus_outcome": "outcome",
            "VALID_FROM_DT_TM": "valid_from",
            "VALID_UNTIL_DT_TM": "valid_until",
            "UPDT_CNT": "update_count",
        },
        identifiers=(
            "patient_id",
            "health_service_journey_id",
            "episode_id",
            "susceptibility_accession",
        ),
        datetimes=(
            "anchor_cult",
            "anchor_rast",
            "collected_at",
            "valid_from",
            "valid_until",
        ),
        integers=("update_count",),
    ),
    "antibiotics": TableSpec(
        source_sheet="abx",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "abx_name": "antibiotic_name",
            "abx_admin_dt": "administered_at",
            "abx_ordered_dt": "ordered_at",
            "abx_dose": "dose",
            "abx_doseunit": "dose_unit",
            "abx_route": "route",
            "FREQUENCY": "frequency",
            "active_at_rast": "active_at_rast",
            "COMPLETE_DATETIME": "completed_at",
        },
        identifiers=("patient_id", "health_service_journey_id", "episode_id"),
        datetimes=(
            "anchor_cult",
            "anchor_rast",
            "administered_at",
            "ordered_at",
            "completed_at",
        ),
        booleans=("active_at_rast",),
    ),
    "allergies": TableSpec(
        source_sheet="allergies",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "allergy_name": "allergy_name",
            "allergy_noted_date": "noted_at",
            "allergy_severity": "severity",
            "allergy_reaction_notes": "reaction_notes",
        },
        identifiers=("patient_id", "health_service_journey_id", "episode_id"),
        datetimes=("anchor_cult", "anchor_rast", "noted_at"),
    ),
    "results": TableSpec(
        source_sheet="vital-results",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "results_datetime": "observed_at",
            "type": "result_type",
            "result": "result_value",
            "upperlimit": "upper_limit",
            "lowerlimit": "lower_limit",
            "normalcy": "normalcy",
        },
        identifiers=("patient_id", "health_service_journey_id", "episode_id"),
        datetimes=("anchor_cult", "anchor_rast", "observed_at"),
    ),
    "radiology": TableSpec(
        source_sheet="radiology",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "radiology_datetime": "performed_at",
            "radiology_verified_datetime": "verified_at",
            "TYPE": "report_type",
            "radiology_substring": "report_text",
        },
        identifiers=("patient_id", "health_service_journey_id", "episode_id"),
        datetimes=("anchor_cult", "anchor_rast", "performed_at", "verified_at"),
    ),
    "met_calls": TableSpec(
        source_sheet="met_call",
        columns={
            **COMMON_SOURCE_COLUMNS,
            "met_call_doc_datetime": "documented_at",
            "met_call_doc_verified_datetime": "verified_at",
            "doc_title": "document_title",
            "STATUS": "document_status",
            "met_call_sepsis_flag": "is_sepsis_likely",
        },
        identifiers=("patient_id", "health_service_journey_id", "episode_id"),
        datetimes=("anchor_cult", "anchor_rast", "documented_at", "verified_at"),
        booleans=("is_sepsis_likely",),
    ),
}


def stable_identifier(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].isdigit():
        return text[:-2]
    return text or None


def boolean_value(value: Any) -> Any:
    if value is None or pd.isna(value):
        return pd.NA
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        if float(value) == 1.0:
            return True
        if float(value) == 0.0:
            return False
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y"}:
        return True
    if text in {"0", "false", "no", "n"}:
        return False
    raise ValueError(f"Unsupported boolean value: {value!r}")


def json_value(value: Any) -> Any:
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and np.isnan(value):
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _validate_source_workbook(raw_frames: dict[str, pd.DataFrame]) -> None:
    missing_sheets = sorted(
        spec.source_sheet for spec in TABLE_SPECS.values() if spec.source_sheet not in raw_frames
    )
    if missing_sheets:
        raise ValueError(f"Missing required source sheets: {missing_sheets}")

    for canonical_name, spec in TABLE_SPECS.items():
        source = raw_frames[spec.source_sheet]
        missing_columns = sorted(set(spec.columns) - set(source.columns))
        if missing_columns:
            raise ValueError(
                f"Source sheet {spec.source_sheet!r} for {canonical_name!r} "
                f"is missing columns: {missing_columns}"
            )


def _canonicalize_table(
    canonical_name: str,
    source: pd.DataFrame,
    spec: TableSpec,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    selected = source.loc[:, list(spec.columns)].copy()
    selected = selected.rename(columns=spec.columns)
    selected.insert(0, "_source_row_number", np.arange(2, len(selected) + 2))
    selected.insert(0, "_source_sheet", spec.source_sheet)

    for column in spec.identifiers:
        selected[column] = selected[column].map(stable_identifier)

    datetime_failures: dict[str, int] = {}
    for column in spec.datetimes:
        raw_nonempty = selected[column].notna()
        parsed = pd.to_datetime(selected[column], errors="coerce")
        datetime_failures[column] = int((raw_nonempty & parsed.isna()).sum())
        selected[column] = parsed

    for column in spec.booleans:
        selected[column] = selected[column].map(boolean_value).astype("boolean")

    integer_failures: dict[str, int] = {}
    for column in spec.integers:
        raw_nonempty = selected[column].notna()
        parsed = pd.to_numeric(selected[column], errors="coerce")
        integer_failures[column] = int((raw_nonempty & parsed.isna()).sum())
        non_integer = parsed.notna() & parsed.mod(1).ne(0)
        if non_integer.any():
            raise ValueError(
                f"Source sheet {spec.source_sheet!r} has non-integer values in {column!r}"
            )
        selected[column] = parsed.astype("Int64")

    source_columns = list(selected.columns[2:])
    exact_duplicate_rows = int(selected.duplicated(source_columns, keep=False).sum())
    return selected, {
        "canonical_table": canonical_name,
        "source_sheet": spec.source_sheet,
        "row_count": len(selected),
        "datetime_parse_failures": datetime_failures,
        "integer_parse_failures": integer_failures,
        "rows_participating_in_exact_duplicates": exact_duplicate_rows,
    }


def load_canonical_workbook(
    input_path: str | Path,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    input_path = Path(input_path)
    raw_frames = pd.read_excel(input_path, sheet_name=None)
    _validate_source_workbook(raw_frames)

    frames: dict[str, pd.DataFrame] = {}
    table_audit: dict[str, Any] = {}
    for canonical_name, spec in TABLE_SPECS.items():
        frame, audit = _canonicalize_table(canonical_name, raw_frames[spec.source_sheet], spec)
        frames[canonical_name] = frame
        table_audit[canonical_name] = audit

    cohort = frames["cohort"]
    full_key = CASE_KEY_COLUMNS + ["cohort_accession"]
    if cohort[full_key + ["anchor_cult", "anchor_rast"]].isna().any().any():
        raise ValueError("Cohort contains a missing case key or anchor datetime")
    if cohort.duplicated(full_key, keep=False).any():
        raise ValueError("Cohort case key is not unique")
    if cohort.duplicated(CASE_KEY_COLUMNS, keep=False).any():
        raise ValueError("Cohort case triple is not unique; table linkage would be ambiguous")

    return frames, {
        "table_audit": table_audit,
        "source_sheet_names": list(raw_frames),
    }


class AlfSource(Protocol):
    def load(self) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]: ...


class WorkbookAlfSource:
    """Original workbook input, normalized once using the established mapping."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self):
        return load_canonical_workbook(self.path)
