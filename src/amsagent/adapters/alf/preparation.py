"""Prepare one caller-selected ALF case with the accepted source rules."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .selection import (
    _canonical_anchor_reports,
    _canonical_rast_candidates,
    _canonical_susceptibility_versions,
    _case_id,
    _case_rows,
    _frame_records,
    _microbiology_safe_mask,
    _sort_rows,
    _susceptibility_safe_mask,
    _window_mask,
)
from .source import json_value, stable_identifier


class IneligibleCaseError(ValueError):
    """The requested case has no unique report at its clinical reference time."""


def select_reference(frames, cohort_row):
    reports = _case_rows(frames["anchor_reports"], cohort_row)
    candidates, _ = _canonical_rast_candidates(reports)
    values = reports["anchor_rast"].dropna().drop_duplicates().sort_values()
    if len(candidates) != 1:
        raise IneligibleCaseError("Expected exactly one distinct flagged rapid report")
    selected = candidates.iloc[0]
    if pd.isna(selected["document_datetime"]) or len(values) != 1:
        raise IneligibleCaseError("Missing or ambiguous rapid report reference time")
    reference = pd.Timestamp(values.iloc[0])
    if pd.Timestamp(selected["document_datetime"]) != reference:
        raise IneligibleCaseError("Rapid report document time differs from report anchor")
    return {
        "reference_time": reference,
        "selected_rast_source_row": int(selected["_source_row_number"]),
    }


def prepare_case(
    frames: dict[str, pd.DataFrame],
    cohort_accession: str,
) -> dict[str, Any]:
    """Build one auditable raw/safe case view after the formal QC gate."""
    cohort_accession = stable_identifier(cohort_accession)
    cohort_matches = frames["cohort"][frames["cohort"]["cohort_accession"].eq(cohort_accession)]
    if len(cohort_matches) != 1:
        raise KeyError(
            f"Expected one cohort row for accession {cohort_accession!r}; "
            f"found {len(cohort_matches)}"
        )
    cohort_row = cohort_matches.iloc[0]
    qc_row = select_reference(frames, cohort_row)

    reference_time = pd.Timestamp(qc_row["reference_time"])
    anchor_cult = pd.Timestamp(cohort_row["anchor_cult"])
    service_start = pd.Timestamp(cohort_row["health_service_start_datetime"])
    selected_source_row = int(qc_row["selected_rast_source_row"])
    raw_tables = {
        name: _case_rows(frame, cohort_row) for name, frame in frames.items() if name != "cohort"
    }

    anchor_reports = raw_tables["anchor_reports"]
    anchor_reports = anchor_reports[
        _window_mask(anchor_reports, "document_datetime", anchor_cult, reference_time)
    ].copy()
    anchor_reports = _canonical_anchor_reports(anchor_reports)
    anchor_reports["is_selected_rast"] = anchor_reports["_source_row_number"].eq(
        selected_source_row
    )
    if int(anchor_reports["is_selected_rast"].sum()) != 1:
        raise AssertionError(
            f"Canonical anchor sequence for {cohort_accession} does not mark "
            "exactly one selected RAST row"
        )

    microbiology = raw_tables["microbiology"]
    microbiology = microbiology[
        _microbiology_safe_mask(microbiology, cohort_row, reference_time)
    ].copy()
    microbiology = _sort_rows(microbiology, ["collected_at", "verified_at", "_source_row_number"])
    if microbiology["culture_accession"].eq(cohort_accession).any():
        raise AssertionError(
            f"micro_all unexpectedly contains current cohort accession {cohort_accession}"
        )

    susceptibility_source = raw_tables["susceptibilities"]
    susceptibility_validity_safe = susceptibility_source[
        _susceptibility_safe_mask(susceptibility_source, cohort_row, reference_time)
    ].copy()
    susceptibility_current_versions, overlapping_versions_removed = (
        _canonical_susceptibility_versions(susceptibility_validity_safe)
    )
    safe_micro_accessions = set(microbiology["culture_accession"].dropna().astype(str))
    susceptibilities = susceptibility_current_versions[
        susceptibility_current_versions["susceptibility_accession"].isin(safe_micro_accessions)
    ].copy()
    susceptibilities = _sort_rows(
        susceptibilities,
        [
            "collected_at",
            "valid_from",
            "valid_until",
            "update_count",
            "susceptibility_accession",
            "antibiotic",
            "_source_row_number",
        ],
    )

    antibiotics = raw_tables["antibiotics"]
    antibiotics = antibiotics[
        _window_mask(antibiotics, "administered_at", service_start, reference_time)
    ].copy()
    antibiotic_value_columns = [
        column for column in antibiotics.columns if not column.startswith("_source_")
    ]
    antibiotics = antibiotics.drop_duplicates(antibiotic_value_columns, keep="last")
    antibiotics = _sort_rows(antibiotics, ["administered_at", "ordered_at", "_source_row_number"])

    allergies = raw_tables["allergies"]
    allergies = allergies[
        allergies["noted_at"].notna() & allergies["noted_at"].le(reference_time)
    ].copy()
    allergies = _sort_rows(allergies, ["noted_at", "_source_row_number"])

    results = raw_tables["results"]
    results = results[
        _window_mask(
            results,
            "observed_at",
            anchor_cult - pd.Timedelta(hours=24),
            reference_time,
        )
    ].copy()
    results = _sort_rows(results, ["observed_at", "_source_row_number"])

    radiology = raw_tables["radiology"]
    radiology = radiology[
        _window_mask(radiology, "performed_at", service_start, reference_time)
    ].copy()
    radiology["report_available_at_reference"] = radiology["verified_at"].notna() & radiology[
        "verified_at"
    ].le(reference_time)
    unavailable = ~radiology["report_available_at_reference"]
    radiology.loc[unavailable, "verified_at"] = pd.NaT
    radiology.loc[unavailable, "report_text"] = None
    radiology = _sort_rows(radiology, ["performed_at", "verified_at", "_source_row_number"])

    met_calls = raw_tables["met_calls"]
    met_calls = met_calls[
        _window_mask(met_calls, "documented_at", service_start, reference_time)
        & met_calls["verified_at"].notna()
        & met_calls["verified_at"].le(reference_time)
    ].copy()
    met_calls = _sort_rows(met_calls, ["documented_at", "verified_at", "_source_row_number"])

    safe_tables = {
        "anchor_reports": anchor_reports,
        "microbiology": microbiology,
        "susceptibilities": susceptibilities,
        "antibiotics": antibiotics,
        "allergies": allergies,
        "results": results,
        "radiology": radiology,
        "met_calls": met_calls,
    }
    raw_counts = {name: len(frame) for name, frame in raw_tables.items()}
    safe_counts = {name: len(frame) for name, frame in safe_tables.items()}
    source_safe_antibiotics = raw_tables["antibiotics"][
        _window_mask(
            raw_tables["antibiotics"],
            "administered_at",
            service_start,
            reference_time,
        )
    ]
    return {
        "case_id": _case_id(cohort_row),
        "cohort_accession": cohort_accession,
        "eligibility": "eligible",
        "reference_time": reference_time.isoformat(),
        "reference_time_source": "anchor_reports.anchor_rast",
        "selected_rast_source_row": selected_source_row,
        "cohort": {column: json_value(value) for column, value in cohort_row.items()},
        "raw_tables": {name: _frame_records(frame) for name, frame in raw_tables.items()},
        "safe_tables": {name: _frame_records(frame) for name, frame in safe_tables.items()},
        "audit": {
            "raw_row_counts": raw_counts,
            "safe_row_counts": safe_counts,
            "excluded_row_counts": {
                name: raw_counts[name] - safe_counts[name] for name in raw_counts
            },
            "susceptibilities_expired_before_reference_rows": int(
                (
                    _window_mask(
                        susceptibility_source,
                        "collected_at",
                        pd.Timestamp(anchor_cult - pd.DateOffset(months=6)),
                        reference_time,
                    )
                    & susceptibility_source["valid_from"].notna()
                    & susceptibility_source["valid_from"].le(reference_time)
                    & susceptibility_source["valid_until"].notna()
                    & susceptibility_source["valid_until"].lt(reference_time)
                ).sum()
            ),
            "susceptibilities_overlapping_versions_removed": overlapping_versions_removed,
            "susceptibilities_validity_safe_but_microbiology_unavailable_rows": int(
                len(susceptibility_current_versions) - len(susceptibilities)
            ),
            "antibiotic_exact_duplicate_excess_rows_removed": int(
                len(source_safe_antibiotics) - len(antibiotics)
            ),
            "radiology_reports_unavailable_at_reference": int(
                (~radiology["report_available_at_reference"]).sum()
            ),
        },
    }
