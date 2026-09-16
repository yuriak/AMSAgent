"""Radiology domain preparation."""

from __future__ import annotations

import pandas as pd


class Radiology:
    def _radiology_reference_time(self):
        return self._reference_time_for("radiology", "final", "prelim", "collect")

    def populate_radiology_window(self, lookback_days: float = 7):
        df = self._raw["radiology"]
        if df is None:
            raise ValueError("radiology is empty. Call fetch_radiology_rows() first.")

        t_ref = self._radiology_reference_time()
        self.radiology.reference_time = t_ref
        self.radiology.lookback_days = float(lookback_days)
        self.radiology.window = self._time_window(
            df,
            "charttime",
            t_ref,
            pd.Timedelta(days=float(lookback_days)),
            ascending=False,
        )

    def populate_radiology_detail_window(self):
        df_window = self.radiology.window
        df_detail = self._raw["radiology_detail"]
        if df_window is None:
            raise ValueError("radiology window is empty. Call populate_radiology_window() first.")
        if df_detail is None:
            raise ValueError("radiology_detail is empty. Call fetch_radiology_detail_rows() first.")

        if (
            df_window.empty
            or df_detail.empty
            or "note_id" not in df_window.columns
            or "note_id" not in df_detail.columns
        ):
            self.radiology.detail_window = pd.DataFrame(columns=df_detail.columns)
            return

        note_ids = df_window["note_id"].dropna().astype(str).unique().tolist()
        if not note_ids:
            self.radiology.detail_window = pd.DataFrame(columns=df_detail.columns)
            return

        df_detail_window = df_detail[df_detail["note_id"].astype(str).isin(note_ids)].copy()
        sort_cols = [c for c in ["note_id", "field_ordinal"] if c in df_detail_window.columns]
        if sort_cols and not df_detail_window.empty:
            df_detail_window = df_detail_window.sort_values(sort_cols)
        self.radiology.detail_window = df_detail_window

    def load_radiology_context(self, run_sql, lookback_days: float = 7):
        self.fetch_radiology_rows(run_sql)
        self.fetch_radiology_detail_rows(run_sql)
        self.populate_radiology_window(lookback_days=lookback_days)
        self.populate_radiology_detail_window()
        return self
