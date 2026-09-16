"""CultureHistory clinical derivation."""

from __future__ import annotations

import pandas as pd


class CultureHistory:
    def populate_bcx_sets_within_24h(self):
        df = self._raw["micro_bcx"]
        if df is None:
            raise ValueError("micro_bcx is empty. Call fetch_microbiology_rows() first.")

        ref_time = self._reference_time_for("micro_history_24h", "collect", "prelim", "final")
        if ref_time is None or pd.isna(ref_time):
            self.history.sets_within_24h = None
            self.history.set_specimen_ids_24h = None
            return

        df_window = self._time_window(
            df, "_sampletime", ref_time, pd.Timedelta(hours=24), ascending=True
        )
        if df_window.empty:
            self.history.sets_within_24h = 0
            self.history.set_specimen_ids_24h = []
            return

        specimens = (
            df_window[["micro_specimen_id", "_sampletime"]]
            .drop_duplicates(subset=["micro_specimen_id"])
            .sort_values("_sampletime")
        )
        self.history.sets_within_24h = len(specimens)
        self.history.set_specimen_ids_24h = specimens["micro_specimen_id"].tolist()

    def populate_bcx_previous_positive_7days(self):
        df = self._raw["micro_bcx"]
        if df is None:
            raise ValueError("micro_bcx is empty. Call fetch_microbiology_rows() first.")

        ref_time = self._reference_time_for("micro_history_7d", "collect", "prelim", "final")
        if ref_time is None or pd.isna(ref_time):
            self.history.prev_pos_7days = None
            self.history.prev_pos_7days_count = None
            self.history.prev_pos_7days_species = None
            self.history.prev_pos_7days_same_species = None
            self.history.prev_pos_7days_ast_rows = None
            self._raw["micro_prev_bcx_7d"] = None
            return

        df_prev = self._time_window(
            df[df["micro_specimen_id"] != self.micro_specimen_id].copy(),
            "_sampletime",
            ref_time,
            pd.Timedelta(days=7),
            include_end=False,
            ascending=True,
        )
        self._set_frame("micro_prev_bcx_7d", df_prev)

        if df_prev.empty:
            self.history.prev_pos_7days = False
            self.history.prev_pos_7days_count = 0
            self.history.prev_pos_7days_species = []
            self.history.prev_pos_7days_same_species = False if self.bcx.organism_list else None
            self.history.prev_pos_7days_ast_rows = pd.DataFrame(columns=df_prev.columns)
            return

        prev_specs = []
        for sid, g in df_prev.groupby("micro_specimen_id"):
            status, _ = self._derive_specimen_status(g)
            species = self._safe_unique_str_list(g["org_name"]) if "org_name" in g.columns else []
            prev_specs.append(
                {
                    "micro_specimen_id": sid,
                    "collection_time": g["_sampletime"].min()
                    if g["_sampletime"].notna().any()
                    else pd.NaT,
                    "status": status,
                    "species": species,
                }
            )

        df_prev_specs = (
            pd.DataFrame(prev_specs).sort_values("collection_time", na_position="last")
            if prev_specs
            else pd.DataFrame()
        )
        prev_pos = (
            df_prev_specs[df_prev_specs["status"] == "positive"].copy()
            if not df_prev_specs.empty
            else pd.DataFrame()
        )
        if not prev_pos.empty and "ab_name" in df_prev.columns:
            pos_ids = prev_pos["micro_specimen_id"].tolist()
            self.history.prev_pos_7days_ast_rows = df_prev[
                df_prev["micro_specimen_id"].isin(pos_ids) & df_prev["ab_name"].notna()
            ].copy()
        else:
            self.history.prev_pos_7days_ast_rows = pd.DataFrame(columns=df_prev.columns)

        if prev_pos.empty:
            self.history.prev_pos_7days = False
            self.history.prev_pos_7days_count = 0
            self.history.prev_pos_7days_species = []
            self.history.prev_pos_7days_same_species = False if self.bcx.organism_list else None
            self.history.prev_pos_7days_ast_rows = pd.DataFrame(columns=df_prev.columns)
            return

        prev_species_union: set[str] = set()
        for sp_list in prev_pos["species"].tolist():
            if isinstance(sp_list, list):
                prev_species_union.update(sp_list)

        cur_species = set(self.bcx.organism_list or [])
        self.history.prev_pos_7days = True
        self.history.prev_pos_7days_count = len(prev_pos)
        self.history.prev_pos_7days_species = sorted(prev_species_union)
        self.history.prev_pos_7days_same_species = (
            len(cur_species.intersection(prev_species_union)) > 0
            if (cur_species and prev_species_union)
            else None
        )

    def populate_other_positive_cultures_7days(self):
        df = self._raw["micro_all"]
        if df is None:
            raise ValueError("micro_all is empty. Call fetch_microbiology_rows() first.")

        ref_time = self._reference_time_for("micro_history_7d", "collect", "prelim", "final")
        if ref_time is None or pd.isna(ref_time):
            self.history.prev_pos_diff_source_7days = None
            self.history.prev_pos_diff_source_count_7days = None
            self.history.prev_pos_diff_source_list_7days = None
            self._raw["micro_prev_other_pos_7d"] = None
            return

        df_window = self._time_window(
            df, "_sampletime", ref_time, pd.Timedelta(days=7), include_end=False, ascending=True
        )
        if df_window.empty:
            self.history.prev_pos_diff_source_7days = False
            self.history.prev_pos_diff_source_count_7days = 0
            self.history.prev_pos_diff_source_list_7days = []
            self._set_frame("micro_prev_other_pos_7d", pd.DataFrame(columns=df.columns))
            return

        if "spec_type_desc" in df_window.columns:
            non_blood_mask = (
                df_window["spec_type_desc"].fillna("").astype(str).str.upper().ne("BLOOD CULTURE")
            )
        else:
            non_blood_mask = pd.Series(True, index=df_window.index)
        df_other = df_window[non_blood_mask].copy()

        detail_rows = []
        positive_ids = []
        for sid, g in df_other.groupby("micro_specimen_id"):
            status, _ = self._derive_specimen_status(g)
            if status != "positive":
                continue
            positive_ids.append(sid)
            detail_rows.append(
                {
                    "micro_specimen_id": sid,
                    "collection_time": g["_sampletime"].min()
                    if g["_sampletime"].notna().any()
                    else pd.NaT,
                    "spec_type_desc": self._first_nonnull(g["spec_type_desc"])
                    if "spec_type_desc" in g.columns
                    else None,
                    "species": self._safe_unique_str_list(g["org_name"])
                    if "org_name" in g.columns
                    else [],
                }
            )

        if positive_ids:
            self._set_frame(
                "micro_prev_other_pos_7d",
                df_other[df_other["micro_specimen_id"].isin(positive_ids)].copy(),
            )
        else:
            self._set_frame("micro_prev_other_pos_7d", pd.DataFrame(columns=df.columns))

        if not detail_rows:
            self.history.prev_pos_diff_source_7days = False
            self.history.prev_pos_diff_source_count_7days = 0
            self.history.prev_pos_diff_source_list_7days = []
            return

        df_detail = pd.DataFrame(detail_rows).sort_values("collection_time", na_position="last")
        self.history.prev_pos_diff_source_7days = True
        self.history.prev_pos_diff_source_count_7days = int(df_detail.shape[0])
        self.history.prev_pos_diff_source_list_7days = df_detail.to_dict(orient="records")

    def populate_positive_microbiology_6months(self):
        df = self._raw["micro_all"]
        if df is None:
            raise ValueError("micro_all is empty. Call fetch_microbiology_rows() first.")

        ref_time = self._reference_time_for("micro_history_6m", "collect", "prelim", "final")
        if ref_time is None or pd.isna(ref_time):
            self.history.prev_pos_6months = None
            self.history.prev_pos_6months_count = None
            self.history.prev_pos_6months_list = None
            self.history.prev_pos_6months_ast_rows = None
            self._raw["micro_prev_pos_6m"] = None
            return

        df_window = self._time_window(
            df, "_sampletime", ref_time, pd.Timedelta(days=183), include_end=False, ascending=True
        )
        if df_window.empty:
            self.history.prev_pos_6months = False
            self.history.prev_pos_6months_count = 0
            self.history.prev_pos_6months_list = []
            self.history.prev_pos_6months_ast_rows = pd.DataFrame(columns=df.columns)
            self._set_frame("micro_prev_pos_6m", pd.DataFrame(columns=df.columns))
            return

        has_org_mask = (
            df_window["org_name"].notna()
            if "org_name" in df_window.columns
            else pd.Series(False, index=df_window.index)
        )
        df_pos = df_window[has_org_mask].copy()
        self._set_frame("micro_prev_pos_6m", df_pos)

        if df_pos.empty:
            self.history.prev_pos_6months = False
            self.history.prev_pos_6months_count = 0
            self.history.prev_pos_6months_list = []
            self.history.prev_pos_6months_ast_rows = pd.DataFrame(columns=df_pos.columns)
            return

        detail_rows = []
        for sid, g in df_pos.groupby("micro_specimen_id"):
            detail_rows.append(
                {
                    "micro_specimen_id": sid,
                    "collection_time": g["_sampletime"].min()
                    if g["_sampletime"].notna().any()
                    else pd.NaT,
                    "spec_type_desc": self._first_nonnull(g["spec_type_desc"])
                    if "spec_type_desc" in g.columns
                    else None,
                    "species": self._safe_unique_str_list(g["org_name"])
                    if "org_name" in g.columns
                    else [],
                    "has_susceptibility": bool(
                        "ab_name" in g.columns and g["ab_name"].notna().any()
                    ),
                    # "ast_antibiotics": ast_names,
                    # "ast_interpretations": interp_values,
                }
            )

        df_detail = pd.DataFrame(detail_rows).sort_values("collection_time", na_position="last")
        self.history.prev_pos_6months = True
        self.history.prev_pos_6months_count = int(df_detail.shape[0])
        self.history.prev_pos_6months_list = df_detail.to_dict(orient="records")
        self.history.prev_pos_6months_ast_rows = (
            df_pos[df_pos["ab_name"].notna()].copy()
            if "ab_name" in df_pos.columns
            else pd.DataFrame(columns=df_pos.columns)
        )
