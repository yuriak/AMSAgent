"""Microbiology clinical display."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .formatting import (
    _clean,
    _fmt,
    _format_bcx_blob_for_display,
    _kv,
    _markdown_table,
)


class Microbiology:
    def _anchor_context(self) -> dict[str, Any]:
        reports = self.tables["anchor_reports"].sort_values(
            ["document_datetime", "_source_row_number"], kind="stable"
        )
        selected = reports[reports["is_selected_rast"].fillna(False).astype(bool)]
        if (
            len(selected) != 1
            or pd.Timestamp(selected.iloc[0]["document_datetime"]) != self.reference_time
        ):
            raise AssertionError("Selected RAST row is missing or differs from Reference time")
        gram = reports[reports["is_gram_stain"].fillna(False).astype(bool)]
        first_gram = gram.iloc[0] if not gram.empty else None
        gram_hours = (
            (pd.Timestamp(first_gram["document_datetime"]) - self.anchor_cult).total_seconds()
            / 3600
            if first_gram is not None
            else None
        )
        report_bodies = [
            {
                "number": index,
                "selected": bool(row.get("is_selected_rast", False)),
                "accession": _fmt(row.get("report_accession")),
                "document_time": _fmt(row.get("document_datetime")),
                "text": _format_bcx_blob_for_display(row.get("report_text")),
            }
            for index, (_, row) in enumerate(reports.iterrows(), start=1)
        ]
        selected_accession = selected.iloc[0].get("report_accession")
        mismatch_note = ""
        if _clean(selected_accession) and str(selected_accession) != str(
            self.bundle["cohort_accession"]
        ):
            mismatch_note = (
                f"The selected rapid-result report uses related accession "
                f"{selected_accession}; the case accession is "
                f"{self.bundle['cohort_accession']}."
            )
        return {
            "anchor_kv": _kv(
                [
                    ("Accession number", self.bundle["cohort_accession"]),
                    ("Blood culture collection time", self.anchor_cult),
                    ("Reference time", self.reference_time),
                ]
            ),
            "mismatch_note": mismatch_note,
            "bcx_kv": _kv(
                [
                    ("Blood culture collection time", self.anchor_cult),
                    ("Blood specimen/source value", None),
                    (
                        "First Gram-stain report document time",
                        first_gram["document_datetime"] if first_gram is not None else None,
                    ),
                    (
                        "Collection to first Gram-stain report (hours; report-time proxy)",
                        round(gram_hours, 2) if gram_hours is not None else None,
                    ),
                ]
            ),
            "anchor_report_bodies": report_bodies,
        }

    def _microbiology_context(self) -> dict[str, Any]:
        micro = self.tables["microbiology"].copy()
        blood = micro[micro["culture_type"].eq("Blood Cult")].copy()
        prior_24 = blood[
            blood["collected_at"].between(
                self.anchor_cult - pd.Timedelta(hours=24), self.anchor_cult
            )
        ].copy()
        prior_7 = blood[
            blood["collected_at"].between(self.anchor_cult - pd.Timedelta(days=7), self.anchor_cult)
        ].copy()
        other_7 = micro[
            ~micro["culture_type"].eq("Blood Cult")
            & micro["collected_at"].between(
                self.anchor_cult - pd.Timedelta(days=7), self.anchor_cult
            )
        ].copy()
        history_columns = [
            ("culture_accession", "Accession"),
            ("collected_at", "Collected"),
            ("verified_at", "Verified"),
            ("culture_type", "Culture type"),
            ("specimen", "Specimen/source"),
            ("organism", "Organism"),
        ]
        susceptibilities = self.tables["susceptibilities"].copy()
        susceptibility_columns = [
            ("susceptibility_accession", "Historical accession"),
            ("collected_at", "Collected"),
            ("valid_from", "Result available"),
            ("organism", "Organism"),
            ("antibiotic", "Antibiotic"),
            ("outcome", "Outcome"),
        ]
        return {
            "history_kv": _kv(
                [
                    (
                        "Other positive blood-culture accessions in prior 24 hours",
                        prior_24["culture_accession"].nunique(),
                    ),
                    ("Previous positive blood-culture records in prior 7 days", len(prior_7)),
                    ("Other-source positive-culture records in prior 7 days", len(other_7)),
                    ("Positive microbiology records in prior 6 months", len(micro)),
                    ("Historical susceptibility results", len(susceptibilities)),
                ]
            ),
            "prior_24h_bcx_md": _markdown_table(prior_24, history_columns),
            "prior_bcx_md": _markdown_table(prior_7, history_columns),
            "other_positive_md": _markdown_table(other_7, history_columns),
            "positive_6m_md": _markdown_table(micro, history_columns),
            "historical_ast_md": _markdown_table(susceptibilities, susceptibility_columns),
        }
