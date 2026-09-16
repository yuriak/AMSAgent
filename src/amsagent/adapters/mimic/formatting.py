"""Clinical tables and deterministic display aggregation."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


class ClinicalFormatting:
    @staticmethod
    def _fmt_scalar(value: Any) -> str:
        na_token = "NA"

        if isinstance(value, bool):
            return "Yes" if value else "No"
        if isinstance(value, pd.Timestamp):
            return value.isoformat(sep=" ", timespec="seconds") if pd.notna(value) else na_token
        if value is pd.NaT:
            return na_token
        if isinstance(value, (np.floating, float)):
            if pd.isna(value):
                return na_token
            return f"{float(value):.2f}".rstrip("0").rstrip(".")
        if isinstance(value, (np.integer, int)):
            return str(int(value))
        if value is None:
            return na_token
        try:
            if pd.isna(value):
                return na_token
        except Exception:  # noqa: BLE001, S110 - preserve source missing-value behavior
            pass
        text = str(value).strip()
        return text if text else na_token

    @classmethod
    def _fmt_list(cls, values: Any, sep: str = "; ") -> str:
        if values is None:
            return "NA"
        if isinstance(values, (list, tuple, set)):
            if len(values) == 0:
                return "NA"
            return sep.join(cls._fmt_scalar(v) for v in values)
        return cls._fmt_scalar(values)

    @staticmethod
    def _coalesce_columns(df: pd.DataFrame, candidates: list[str]) -> list[str]:
        return [c for c in candidates if c in df.columns]

    def _render_kv_lines(self, items: list[tuple[str, Any]]) -> list[str]:
        return [f"- **{label}:** {self._fmt_list(value)}" for label, value in items]

    @staticmethod
    def _reference_source_label(source: str | None) -> str:
        mapping = {
            "collect": "collection time",
            "prelim": "preliminary time",
            "final": "final time",
            None: "unknown",
        }
        return mapping.get(source, str(source))

    def _resolve_reference(self, *candidates: tuple[str, Any]) -> tuple[Any, str | None]:
        for source, value in candidates:
            if value is not None and pd.notna(value):
                return pd.to_datetime(value), source
        return None, None

    def _render_dataframe_table(
        self,
        df: pd.DataFrame | None,
        *,
        columns: list[str] | None = None,
        rename: dict[str, str] | None = None,
        max_rows: int = 10,
    ) -> str:
        if df is None or df.empty:
            return "_No data available._"

        use_cols = columns or df.columns.tolist()
        use_cols = [c for c in use_cols if c in df.columns]
        if not use_cols:
            use_cols = df.columns.tolist()[: min(8, len(df.columns))]

        out = df[use_cols].copy().head(max_rows)
        rename = rename or {}
        out = out.rename(columns=rename)
        for col in out.columns:
            out[col] = out[col].map(self._fmt_scalar)
        return out.to_markdown(index=False)

    def _summarize_bcx_result_rows(self, max_rows: int = 50) -> str:
        """
        Default clinician/prompt-facing compact table.
        Keep key microbiology information, but avoid redundant identifiers/time columns.
        """
        df = self.bcx.result_rows
        if df is None or df.empty:
            return "_No blood-culture specimen rows available._"

        df_out = df.copy()

        sort_cols = [
            c for c in ["_storetime", "test_seq", "ab_name", "org_name"] if c in df_out.columns
        ]
        if sort_cols:
            df_out = df_out.sort_values(
                sort_cols, ascending=[True] * len(sort_cols), na_position="last"
            )

        keep = self._coalesce_columns(
            df_out,
            [
                "test_seq",
                "test_name",
                "_sampletime",
                "_storetime",
                "isolate_num",
                "org_name",
                "ab_name",
                "interpretation",
                "dilution_text",
                "dilution_value",
                "comments",
            ],
        )
        return self._render_dataframe_table(df_out[keep], max_rows=max_rows)

    def _summarize_bcx_result_rows_raw(self, max_rows: int = 50) -> str:
        """
        Raw/debug-facing table. Keep available for troubleshooting, but do not use by default in report.
        """
        df = self.bcx.result_rows
        if df is None or df.empty:
            return "_No blood-culture specimen rows available._"

        df_out = df.copy()
        sort_cols = [c for c in ["_storetime", "test_seq", "microevent_id"] if c in df_out.columns]
        if sort_cols:
            df_out = df_out.sort_values(
                sort_cols, ascending=[True] * len(sort_cols), na_position="last"
            )

        return self._render_dataframe_table(df_out, max_rows=max_rows)

    def _summarize_susceptibility_table(self, max_rows: int = 20) -> str:
        df = self.bcx.susceptibility_rows
        if df is None or df.empty:
            return "_No susceptibility rows available._"

        keep = self._coalesce_columns(
            df,
            [
                "test_seq",
                "test_name",
                "org_name",
                "ab_name",
                "interpretation",
                "dilution_text",
                "dilution_value",
                "comments",
            ],
        )
        df_out = df[keep].copy()
        if {"org_name", "ab_name", "interpretation"}.issubset(df_out.columns):
            df_out = df_out.sort_values(
                [c for c in ["org_name", "ab_name", "test_seq"] if c in df_out.columns]
            )
        return self._render_dataframe_table(df_out, max_rows=max_rows)

    def _summarize_current_antibiotics(self, max_rows: int = 15) -> str:
        df = self.antibiotics.current
        if df is None or df.empty:
            return "_No active antibiotic prescription identified at the reference time._"

        keep = self._coalesce_columns(
            df,
            [
                "drug",
                "dose_val_rx",
                "dose_unit_rx",
                "route",
                "doses_per_24_hrs",
                "starttime",
                "hours_from_start_to_reference",
                "regimen_summary",
            ],
        )
        return self._render_dataframe_table(
            df[keep].sort_values("starttime", ascending=False), max_rows=max_rows
        )

    def _summarize_prior_antibiotic_courses(self, max_rows: int = 15) -> str:
        df = self.antibiotics.prior_courses
        if df is None or df.empty:
            return "_No prior antibiotic courses available._"

        keep = self._coalesce_columns(
            df,
            [
                "drug",
                "route",
                "dose_val_rx",
                "dose_unit_rx",
                "doses_per_24_hrs",
                "course_starttime",
                "course_stoptime",
                "course_duration_days",
                "n_rows_merged",
                "is_active_at_reference_time",
            ],
        )
        return self._render_dataframe_table(
            df[keep].sort_values("course_starttime", ascending=False), max_rows=max_rows
        )

    def _get_collapsed_vitals_window(self, window_minutes: int = 10) -> pd.DataFrame:
        df = self.vitals.window_48h
        if df is None or df.empty:
            return pd.DataFrame(columns=[] if df is None else df.columns)
        return self._collapse_vitals_nearby_rows(df, window_minutes=window_minutes)

    def _collapse_vitals_nearby_rows(
        self,
        df: pd.DataFrame,
        *,
        window_minutes: int = 5,
    ) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame(columns=[] if df is None else df.columns)

        if "charttime" not in df.columns:
            return df.copy()

        vital_cols = [
            c
            for c in [
                "heart_rate",
                "sbp",
                "dbp",
                "mbp",
                "resp_rate",
                "temperature",
                "temperature_site",
                "spo2",
                "glucose",
            ]
            if c in df.columns
        ]
        meta_cols = [c for c in ["stay_id"] if c in df.columns]

        if not vital_cols:
            out = df.copy()
            out["n_rows_merged"] = 1
            return out

        df_work = df.copy().sort_values("charttime", ascending=True).reset_index(drop=True)

        merged_rows = []
        n = len(df_work)
        i = 0

        def _build_group_row(group_df: pd.DataFrame) -> dict[str, Any]:
            row_out: dict[str, Any] = {}
            row_out["charttime"] = group_df["charttime"].min()
            row_out["n_rows_merged"] = int(group_df.shape[0])

            if "charttime" in group_df.columns:
                span = (
                    group_df["charttime"].max() - group_df["charttime"].min()
                ).total_seconds() / 60.0
                row_out["time_span_mins"] = round(float(span), 2)

            for c in meta_cols:
                nonnull = group_df[c].dropna()
                row_out[c] = nonnull.iloc[0] if len(nonnull) > 0 else np.nan

            for c in vital_cols:
                nonnull = group_df[c].dropna()
                row_out[c] = nonnull.iloc[0] if len(nonnull) > 0 else np.nan

            return row_out

        while i < n:
            current_group_idx = [i]
            group_start_time = df_work.loc[i, "charttime"]
            nonnull_counts = {c: int(pd.notna(df_work.loc[i, c])) for c in vital_cols}

            j = i + 1
            while j < n:
                row_time = df_work.loc[j, "charttime"]
                if pd.isna(group_start_time) or pd.isna(row_time):
                    break

                if (row_time - group_start_time) > pd.Timedelta(minutes=window_minutes):
                    break

                proposed_counts = nonnull_counts.copy()
                valid_merge = True
                for c in vital_cols:
                    if pd.notna(df_work.loc[j, c]):
                        proposed_counts[c] += 1
                        if proposed_counts[c] > 1:
                            valid_merge = False
                            break

                if not valid_merge:
                    break

                current_group_idx.append(j)
                nonnull_counts = proposed_counts
                j += 1

            group_df = df_work.loc[current_group_idx].copy()
            merged_rows.append(_build_group_row(group_df))
            i = max(current_group_idx) + 1

        out = pd.DataFrame(merged_rows)

        desired_cols = ["charttime"] + vital_cols + meta_cols + ["n_rows_merged", "time_span_mins"]
        desired_cols = [c for c in desired_cols if c in out.columns]
        out = out[desired_cols]

        return out

    def _summarize_vitals(self, max_rows: int = 12) -> str:
        df = self.vitals.window_48h
        if df is None or df.empty:
            if self.vitals.has_icu_stay is False:
                return "_No ICU-derived vital-sign data available for this admission._"
            return "_No vital-sign rows available in the selected window._"

        df_collapsed = self._get_collapsed_vitals_window(window_minutes=5)
        if df_collapsed.empty:
            return "_No vital-sign rows available in the selected window._"

        keep = self._coalesce_columns(
            df_collapsed,
            [
                "charttime",
                "heart_rate",
                "sbp",
                "dbp",
                "mbp",
                "resp_rate",
                "temperature",
                "spo2",
                # "stay_id",
                # "n_rows_merged",
                # "time_span_mins",
            ],
        )

        df_out = (
            df_collapsed[keep].copy().sort_values("charttime", ascending=False, na_position="last")
        )
        return self._render_dataframe_table(df_out, max_rows=max_rows)

    def _summarize_labs(self, max_rows: int = 20) -> str:
        df = self.labs.wcc_renal_window_48h
        if df is None or df.empty:
            return "_No WCC/renal lab rows available in the selected window._"

        keep = self._coalesce_columns(
            df,
            [
                "_time",
                "label",
                "lab_group",
                "value",
                "valuenum",
                # "valueuom",
                "flag",
                "ref_range_lower",
                "ref_range_upper",
            ],
        )
        return self._render_dataframe_table(
            df[keep].sort_values("_time", ascending=False, na_position="last"),
            max_rows=max_rows,
        )

    def _summarize_radiology(self, max_rows: int = 10, text_chars: int = 0) -> str:
        df = self.radiology.window
        if df is None or df.empty:
            return "_No radiology note rows available in the selected window._"

        keep = self._coalesce_columns(
            df,
            ["charttime", "storetime", "note_id", "note_type", "description", "exam_name"],
        )
        lines = [
            "### Radiology Metadata",
            "",
            self._render_dataframe_table(df[keep], max_rows=max(max_rows, len(df))),
        ]

        text_col = next((c for c in ["text", "report", "note_text"] if c in df.columns), None)
        if text_col is not None:
            lines.extend(["", "### Radiology Reports", ""])
            df_reports = df.copy()
            if "charttime" in df_reports.columns:
                df_reports = df_reports.sort_values(
                    "charttime", ascending=False, na_position="last"
                )

            for idx, (_, row) in enumerate(df_reports.iterrows(), start=1):
                report_text = self._normalize_text_ws(row.get(text_col, ""))
                if not report_text.strip():
                    report_text = "_No report text available._"
                elif text_chars and len(report_text) > text_chars:
                    report_text = report_text[:text_chars].rstrip() + "..."

                meta_bits = []
                for col, label in [
                    ("charttime", "charttime"),
                    ("storetime", "storetime"),
                    ("note_id", "note_id"),
                    ("description", "description"),
                    ("exam_name", "exam_name"),
                ]:
                    if col in df_reports.columns and pd.notna(row.get(col)):
                        meta_bits.append(f"{label}={self._fmt_scalar(row.get(col))}")

                lines.append(f"#### Report {idx}")
                if meta_bits:
                    lines.append("")
                    lines.append(f"*{' | '.join(meta_bits)}*")
                lines.append("")
                lines.append("```text")
                lines.append(report_text)
                lines.append("```")
                lines.append("")
        return "\n".join(lines)

    def _summarize_ast_rows_for_specimens(
        self,
        df: pd.DataFrame | None,
        specimen_ids: list[Any],
        *,
        max_rows: int = 50,
    ) -> str:
        if df is None or df.empty or not specimen_ids:
            return "_No susceptibility rows available._"

        if "micro_specimen_id" not in df.columns or "ab_name" not in df.columns:
            return "_No susceptibility rows available._"

        df_ast = df[df["micro_specimen_id"].isin(specimen_ids)].copy()
        if df_ast.empty:
            return "_No susceptibility rows available._"

        keep = self._coalesce_columns(
            df_ast,
            [
                "micro_specimen_id",
                "_sampletime",
                "test_seq",
                "org_name",
                "ab_name",
                "interpretation",
            ],
        )
        sort_cols = [
            c
            for c in ["micro_specimen_id", "org_name", "ab_name", "test_seq"]
            if c in df_ast.columns
        ]
        if sort_cols:
            df_ast = df_ast.sort_values(sort_cols)
        return self._render_dataframe_table(df_ast[keep], max_rows=max_rows)

    def _summarize_prev_pos_6months(self, max_rows: int = 20) -> str:
        if not self.history.prev_pos_6months_list:
            return "_No positive microbiology rows available in the prior 6-month window._"
        df = pd.DataFrame(self.history.prev_pos_6months_list).sort_values(
            "collection_time", ascending=False, na_position="last"
        )
        return self._render_dataframe_table(df, max_rows=max_rows)

    def _history_bullet_lines(self) -> list[str]:
        lines = self._render_kv_lines(
            [
                (
                    "BCx sets collected within prior 24h (including this set)",
                    self.history.sets_within_24h,
                ),
                ("Specimen IDs in 24h window", self.history.set_specimen_ids_24h),
                ("Previous positive blood culture in prior 7 days", self.history.prev_pos_7days),
                (
                    "Previous positive blood culture count in prior 7 days",
                    self.history.prev_pos_7days_count,
                ),
                (
                    "Previous positive blood culture species in prior 7 days",
                    self.history.prev_pos_7days_species,
                ),
                ("Any species overlap with current BCx", self.history.prev_pos_7days_same_species),
                (
                    "Other-source positive microbiology in prior 7 days",
                    self.history.prev_pos_diff_source_7days,
                ),
                (
                    "Other-source positive microbiology count in prior 7 days",
                    self.history.prev_pos_diff_source_count_7days,
                ),
                ("Any positive microbiology in prior 6 months", self.history.prev_pos_6months),
                (
                    "Positive microbiology count in prior 6 months",
                    self.history.prev_pos_6months_count,
                ),
            ]
        )
        if self.history.prev_pos_diff_source_list_7days:
            lines.append(
                f"- **Other-source positive microbiology detail (7d):** {self._fmt_scalar(len(self.history.prev_pos_diff_source_list_7days))} specimen(s) listed below."
            )
        if self.history.prev_pos_6months_list:
            lines.append(
                f"- **Positive microbiology detail (6m):** {self._fmt_scalar(len(self.history.prev_pos_6months_list))} specimen(s) listed below."
            )
        return lines

    def _summarize_prior_bcx_7days(self, max_rows: int = 20) -> str:
        df = self._raw.get("micro_prev_bcx_7d")
        if df is None or df.empty:
            return "_No prior blood-culture rows available in the prior 7-day window._"

        detail_rows = []
        for sid, g in df.groupby("micro_specimen_id"):
            status, reason = self._derive_specimen_status(g)
            detail_rows.append(
                {
                    "micro_specimen_id": sid,
                    "collection_time": g["_sampletime"].min()
                    if "_sampletime" in g.columns and g["_sampletime"].notna().any()
                    else pd.NaT,
                    "spec_type_desc": self._first_nonnull(g["spec_type_desc"])
                    if "spec_type_desc" in g.columns
                    else None,
                    "status": status,
                    "status_reason": reason,
                    "species": self._safe_unique_str_list(g["org_name"])
                    if "org_name" in g.columns
                    else [],
                    "num_species": len(self._safe_unique_str_list(g["org_name"]))
                    if "org_name" in g.columns
                    else 0,
                    "has_susceptibility": bool(
                        "ab_name" in g.columns and g["ab_name"].notna().any()
                    ),
                    "test_names": self._safe_unique_str_list(g["test_name"])
                    if "test_name" in g.columns
                    else [],
                    "comments": self._safe_unique_str_list(g["comments"])
                    if "comments" in g.columns
                    else [],
                }
            )

        df_detail = pd.DataFrame(detail_rows)
        if not df_detail.empty:
            df_detail = df_detail.sort_values(
                "collection_time", ascending=False, na_position="last"
            )
        return self._render_dataframe_table(df_detail, max_rows=max_rows)

    def _markdown_bullet_list(self, items: list[str]) -> str:
        return "\n".join(f"- {item}" for item in items)
