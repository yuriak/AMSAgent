"""Clinical context rendering."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment, FileSystemLoader


class ContextRenderer:
    def _template_environment(self) -> Environment:
        template_dir = Path(__file__).resolve().parent / "templates"
        return Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=False,
            trim_blocks=False,
            lstrip_blocks=False,
        )

    def _build_report_context(self, *, max_table_rows: int = 50) -> dict[str, Any]:
        admission_ref, admission_ref_source = self._resolve_reference(
            ("final", self._anchor_value("final")),
            ("prelim", self._anchor_value("prelim")),
            ("collect", self._anchor_value("collect")),
        )
        abx_ref, abx_ref_source = self._resolve_reference(
            ("final", self._anchor_value("final")),
            ("prelim", self._anchor_value("prelim")),
            ("collect", self._anchor_value("collect")),
        )

        def render_kv(items: list[tuple[str, Any]]) -> str:
            return "\n".join(self._render_kv_lines(items))

        prev_7d_ids: list[Any] = []
        df_prev7 = self._raw.get("micro_prev_bcx_7d")
        if df_prev7 is not None and (not df_prev7.empty):
            for sid, g in df_prev7.groupby("micro_specimen_id"):
                status, _ = self._derive_specimen_status(g)
                if status == "positive":
                    prev_7d_ids.append(sid)
        prev_6m_ids = [
            row.get("micro_specimen_id") for row in self.history.prev_pos_6months_list or []
        ]
        severity_ref, severity_ref_source = self._resolve_reference(
            ("final", self._anchor_value("final")),
            ("prelim", self._anchor_value("prelim")),
            ("collect", self._anchor_value("collect")),
        )
        severity = self._compute_unwellness_signals()
        context = {
            "subject_id": self.subject_id,
            "hadm_id": self.hadm_id,
            "micro_specimen_id": self.micro_specimen_id,
            "anchor_intro": "This report is anchored at a single blood-culture specimen review event. In MIMIC, `charttime/chartdate` are used as sample-time proxies and `storetime` is treated as the last known result-update time, not a guaranteed real-world notification time.",
            "anchor_kv": render_kv(
                [
                    ("Collection time", self.anchor.collect),
                    ("Preliminary time", self.anchor.prelim),
                    ("Final time", self.anchor.final),
                ]
            ),
            "patient_kv": render_kv(
                [
                    ("Reference time", admission_ref),
                    ("Reference time source", self._reference_source_label(admission_ref_source)),
                    ("Patient admitted at reference time", self.patient.is_admitted),
                    ("Admission time", self.patient.admittime),
                    ("Admission type", self.patient.admission_type),
                    ("Admission location", self.patient.admission_location),
                    ("Current careunit", self.patient.current_careunit),
                    ("Current ward", self.patient.current_ward),
                    ("Current transfer ID", self.patient.current_transfer_id),
                    ("Year of Birth", self.patient.dob_year_estimated),
                    ("Age", self.patient.age),
                    ("Gender", self.patient.gender),
                    ("MRN", self.patient.mrn),
                    ("Name", self.patient.name),
                ]
            ),
            "bcx_kv": render_kv(
                [
                    ("Specimen type", self.bcx.spec_type_desc),
                    ("Specimen item ID", self.bcx.spec_itemid),
                    ("Accession-style identifier (Specimen ID)", self.bcx.accession_number),
                    ("Blood draw source", self.bcx.blood_drawn),
                    ("Test names observed", self.bcx.test_name_list),
                    ("Comments observed", self.bcx.comments_list),
                    ("Growth summary", self.bcx.growth),
                    ("Growth detail", self.bcx.growth_detail),
                    ("Gram-stain detail", self.bcx.stain_detail),
                    ("Organism list", self.bcx.organism_list),
                    ("Number of distinct species", self.bcx.num_species),
                    ("Polymicrobial", self.bcx.is_polymicrobial),
                    ("Commensal flag", self.bcx.commensal_flag),
                    ("Specimen collection time", self.bcx.collection_time),
                    ("Specimen preliminary time proxy", self.bcx.prelim_time),
                    ("Specimen final time proxy", self.bcx.final_time),
                    ("Collection to preliminary flag proxy (hours)", self.bcx.coll_to_flag_hours),
                    ("Has preliminary result", self.bcx.has_prelim_result),
                    ("Has final result", self.bcx.has_final_result),
                    ("Has susceptibility rows", self.bcx.has_susceptibility),
                ]
            ),
            "current_specimen_table_md": self._summarize_bcx_result_rows(
                max_rows=max(max_table_rows, 50)
            ),
            "history_kv": "\n".join(self._history_bullet_lines()),
            "prior_bcx_7d_md": self._summarize_prior_bcx_7days(max_rows=max_table_rows),
            "prior_bcx_7d_ast_md": self._summarize_ast_rows_for_specimens(
                self.history.prev_pos_7days_ast_rows, prev_7d_ids, max_rows=max_table_rows
            ),
            "has_other_pos_7d": bool(self.history.prev_pos_diff_source_list_7days),
            "other_pos_7d_md": self._render_dataframe_table(
                pd.DataFrame(self.history.prev_pos_diff_source_list_7days).sort_values(
                    "collection_time", ascending=False, na_position="last"
                ),
                max_rows=max_table_rows,
            )
            if self.history.prev_pos_diff_source_list_7days
            else "",
            "has_pos_6m": bool(self.history.prev_pos_6months_list),
            "pos_6m_md": self._summarize_prev_pos_6months(max_rows=max_table_rows),
            "pos_6m_ast_md": self._summarize_ast_rows_for_specimens(
                self.history.prev_pos_6months_ast_rows, prev_6m_ids, max_rows=max_table_rows
            ),
            "abx_kv": render_kv(
                [
                    ("Reference time", abx_ref),
                    ("Reference time source", self._reference_source_label(abx_ref_source)),
                    ("Current antibiotic count", self.antibiotics.current_count),
                    ("Prior antibiotic row count", self.antibiotics.prior_count),
                    ("Merged prior antibiotic course count", self.antibiotics.prior_courses_count),
                ]
            ),
            "active_abx_md": self._summarize_current_antibiotics(max_rows=max_table_rows),
            "prior_abx_courses_md": self._summarize_prior_antibiotic_courses(
                max_rows=max_table_rows
            ),
            "allergy_kv": render_kv([("Allergy note ID", self.allergy.note_id)]),
            "allergy_text": self.allergy.allergies_text
            if self.allergy.allergies_text is not None
            else "Unknown",
            "vitals_kv": render_kv(
                [
                    ("Reference time", self.vitals.reference_time),
                    (
                        "Reference time source",
                        self._reference_source_label(
                            "final"
                            if self.vitals.reference_time == self._anchor_value("final")
                            and self.vitals.reference_time is not None
                            else None
                        ),
                    ),
                    ("Lookback hours", self.vitals.lookback_hours),
                    ("Has ICU stay", self.vitals.has_icu_stay),
                    ("Has ICU-derived vital-sign data", self.vitals.has_data),
                ]
            ),
            "vitals_md": self._summarize_vitals(max_rows=max_table_rows),
            "labs_kv": render_kv(
                [
                    ("Reference time", self.labs.reference_time),
                    (
                        "Reference time source",
                        self._reference_source_label(
                            "final"
                            if self.labs.reference_time == self._anchor_value("final")
                            and self.labs.reference_time is not None
                            else None
                        ),
                    ),
                    ("Lookback hours", self.labs.lookback_hours),
                    ("Has lab data", self.labs.has_data),
                ]
            ),
            "labs_md": self._summarize_labs(max_rows=max_table_rows),
            "severity_kv": render_kv(
                [
                    ("Reference time", severity_ref),
                    ("Reference time source", self._reference_source_label(severity_ref_source)),
                    *severity["summary_items"],
                ]
            ),
            "severity_latest_vitals_md": severity["latest_vitals_table"],
            "severity_latest_labs_md": severity["latest_labs_table"],
            "radiology_kv": render_kv(
                [
                    ("Reference time", self.radiology.reference_time),
                    (
                        "Reference time source",
                        self._reference_source_label(
                            "final"
                            if self.radiology.reference_time == self._anchor_value("final")
                            and self.radiology.reference_time is not None
                            else None
                        ),
                    ),
                    ("Lookback days", self.radiology.lookback_days),
                    ("Has radiology data", self.radiology.has_data),
                ]
            ),
            "radiology_md": self._summarize_radiology(max_rows=max_table_rows, text_chars=0),
        }
        return context

    def to_report(
        self,
        *,
        max_table_rows: int = 50,
    ) -> str:
        """
        Render the currently loaded context into a human-readable Markdown report.

        The report is intended to be readable both by clinicians/researchers and by
        downstream LLM steps. It stays factual and avoids treatment recommendations.
        """
        env = self._template_environment()
        template = env.get_template("bcx_report.md.j2")
        context = self._build_report_context(max_table_rows=max_table_rows)
        rendered = template.render(**context)
        return rendered.strip() + "\n"
