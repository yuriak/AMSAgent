"""Observations domain preparation."""

from __future__ import annotations

import numpy as np
import pandas as pd


class Observations:
    def _vitals_reference_time(self):
        return self._reference_time_for("vitals", "final", "prelim", "collect")

    def prepare_vital_sign_table(self):
        df_vs = self._raw["vitalsign"]
        if df_vs is None:
            raise ValueError("vitalsign is empty. Call fetch_vital_sign_rows() first.")

        t_ref = self._vitals_reference_time()
        self.vitals.reference_time = t_ref

        if df_vs.empty:
            self.vitals.has_data = False
            return

        vital_cols = [
            c
            for c in ["heart_rate", "sbp", "dbp", "mbp", "resp_rate", "temperature", "spo2"]
            if c in df_vs.columns
        ]
        if vital_cols:
            df_vs = df_vs[df_vs[vital_cols].notna().any(axis=1)].copy()
        if df_vs.empty:
            self._set_frame("vitalsign", df_vs)
            self.vitals.has_data = False
            return

        df_icu = self._raw["icustays"]
        if df_icu is not None and not df_icu.empty and "stay_id" in df_vs.columns:
            icu_cols = [c for c in ["stay_id", "intime", "outtime"] if c in df_icu.columns]
            if icu_cols:
                df_vs = df_vs.merge(df_icu[icu_cols].drop_duplicates(), on="stay_id", how="left")

        if "intime" not in df_vs.columns:
            df_vs["intime"] = pd.NaT
        if "outtime" not in df_vs.columns:
            df_vs["outtime"] = pd.NaT

        if t_ref is not None and pd.notna(t_ref):
            df_vs["hours_from_charttime_to_reference"] = (
                t_ref - df_vs["charttime"]
            ).dt.total_seconds() / 3600.0
            df_vs["abs_hours_from_reference"] = np.abs(df_vs["hours_from_charttime_to_reference"])
            df_vs["is_before_or_at_reference"] = df_vs["charttime"] <= t_ref
        else:
            df_vs["hours_from_charttime_to_reference"] = np.nan
            df_vs["abs_hours_from_reference"] = np.nan
            df_vs["is_before_or_at_reference"] = False

        sort_cols = [c for c in ["charttime", "stay_id"] if c in df_vs.columns]
        if sort_cols:
            df_vs = df_vs.sort_values(sort_cols).reset_index(drop=True)

        self._set_frame("vitalsign", df_vs)
        self.vitals.has_data = bool(not df_vs.empty)

    def populate_vital_sign_48h_window(self, lookback_hours: float = 48):
        df_vs = self._raw["vitalsign"]
        if df_vs is None:
            raise ValueError("vitalsign is empty. Call prepare_vital_sign_table() first.")

        t_ref = self._vitals_reference_time()
        self.vitals.reference_time = t_ref
        self.vitals.lookback_hours = float(lookback_hours)
        self.vitals.window_48h = self._time_window(
            df_vs,
            "charttime",
            t_ref,
            pd.Timedelta(hours=float(lookback_hours)),
            ascending=False,
        )

    def load_vital_sign_context(self, run_sql, lookback_hours: float = 48):
        self.fetch_vital_sign_rows(run_sql)
        self.prepare_vital_sign_table()
        self.populate_vital_sign_48h_window(lookback_hours=lookback_hours)
        return self

    def _labs_reference_time(self):
        return self._reference_time_for("labs", "final", "prelim", "collect")

    def populate_labs_48h_window(self, lookback_hours: float = 48):
        df = self._raw["labevents"]
        if df is None:
            raise ValueError("labevents is empty. Call fetch_labevent_rows() first.")

        t_ref = self._labs_reference_time()
        self.labs.reference_time = t_ref
        self.labs.lookback_hours = float(lookback_hours)
        self.labs.window_48h = self._time_window(
            df,
            "_time",
            t_ref,
            pd.Timedelta(hours=float(lookback_hours)),
            ascending=True,
        )

    def populate_labs_48h_window_with_labels(self, run_sql):
        df_window = self.labs.window_48h
        if df_window is None:
            raise ValueError("window_48h is empty. Call populate_labs_48h_window() first.")

        if df_window.empty or "itemid" not in df_window.columns:
            self._set_frame("d_labitems", pd.DataFrame())
            self.labs.window_48h_with_labels = df_window.copy()
            return

        itemids = df_window["itemid"].dropna().astype(int).unique().tolist()
        if not itemids:
            self._set_frame("d_labitems", pd.DataFrame())
            self.labs.window_48h_with_labels = df_window.copy()
            return

        df_dlab = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.d_labitems`
            WHERE itemid IN ({",".join(map(str, itemids))})
            """,
        )
        self._set_frame("d_labitems", df_dlab)
        self.labs.window_48h_with_labels = df_window.merge(
            df_dlab, on="itemid", how="left", suffixes=("", "_dlab")
        )

    def populate_wcc_renal_labs_48h_window(self):
        df = self.labs.window_48h_with_labels
        if df is None:
            raise ValueError(
                "window_48h_with_labels is empty. Call populate_labs_48h_window_with_labels() first."
            )

        if df.empty:
            self.labs.wcc_renal_window_48h = pd.DataFrame(columns=df.columns)
            return

        label_col = next(
            (cand for cand in ["label", "fluid", "category"] if cand in df.columns), None
        )
        if label_col is None:
            self.labs.wcc_renal_window_48h = pd.DataFrame(columns=df.columns)
            return

        df = df.copy()
        df["_label_lower"] = df[label_col].astype(str).str.lower()
        keywords = {
            "wbc": ["wbc", "white blood cell", "leukocyte"],
            "creatinine": ["creatinine", "creat"],
            "bun": ["bun", "urea nitrogen"],
            "urea": ["urea"],
            "egfr": ["egfr", "e-gfr", "estimated gfr"],
        }

        def _match_group(lbl: str):
            for group, patterns in keywords.items():
                for p in patterns:
                    if p in lbl:
                        return group
            return np.nan

        df["lab_group"] = df["_label_lower"].map(_match_group)
        df_focus = df[df["lab_group"].notna()].copy()
        if not df_focus.empty:
            df_focus = df_focus.sort_values("_time")
        self.labs.wcc_renal_window_48h = df_focus

    def load_blood_test_context(self, run_sql, lookback_hours: float = 48):
        self.fetch_labevent_rows(run_sql)
        self.populate_labs_48h_window(lookback_hours=lookback_hours)
        self.populate_labs_48h_window_with_labels(run_sql)
        self.populate_wcc_renal_labs_48h_window()
        return self
