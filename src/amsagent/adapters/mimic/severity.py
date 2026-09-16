"""Severity domain preparation."""

from __future__ import annotations

from typing import Any

import pandas as pd


class Severity:
    @staticmethod
    def _is_above(value: Any, threshold: float) -> bool | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except Exception:  # noqa: BLE001, S110 - preserve source missing-value behavior
            pass
        try:
            return float(value) > float(threshold)
        except Exception:  # noqa: BLE001 - preserve source missing-value behavior
            return None

    @staticmethod
    def _is_below(value: Any, threshold: float) -> bool | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except Exception:  # noqa: BLE001, S110 - preserve source missing-value behavior
            pass
        try:
            return float(value) < float(threshold)
        except Exception:  # noqa: BLE001 - preserve source missing-value behavior
            return None

    @staticmethod
    def _is_ge(value: Any, threshold: float) -> bool | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except Exception:  # noqa: BLE001, S110 - preserve source missing-value behavior
            pass
        try:
            return float(value) >= float(threshold)
        except Exception:  # noqa: BLE001 - preserve source missing-value behavior
            return None

    @staticmethod
    def _is_le(value: Any, threshold: float) -> bool | None:
        if value is None:
            return None
        try:
            if pd.isna(value):
                return None
        except Exception:  # noqa: BLE001, S110 - preserve source missing-value behavior
            pass
        try:
            return float(value) <= float(threshold)
        except Exception:  # noqa: BLE001 - preserve source missing-value behavior
            return None

    def _latest_nonnull_measurement(
        self,
        df: pd.DataFrame | None,
        *,
        time_col: str,
        value_col: str,
    ) -> dict[str, Any]:
        if df is None or df.empty or time_col not in df.columns or value_col not in df.columns:
            return {"value": None, "time": None}

        sub = df[[time_col, value_col]].copy()
        sub = sub[sub[value_col].notna()].copy()
        if sub.empty:
            return {"value": None, "time": None}

        sub = sub.sort_values(time_col, ascending=True, na_position="last")
        row = sub.iloc[-1]
        return {
            "value": row[value_col],
            "time": row[time_col],
        }

    def _latest_group_measurement(
        self,
        df: pd.DataFrame | None,
        *,
        time_col: str,
        group_col: str,
        value_col: str,
        group_value: str,
    ) -> dict[str, Any]:
        if (
            df is None
            or df.empty
            or time_col not in df.columns
            or group_col not in df.columns
            or value_col not in df.columns
        ):
            return {"value": None, "time": None}

        sub = df[df[group_col] == group_value].copy()
        sub = sub[sub[value_col].notna()].copy()
        if sub.empty:
            return {"value": None, "time": None}

        sub = sub.sort_values(time_col, ascending=True, na_position="last")
        row = sub.iloc[-1]
        return {
            "value": row[value_col],
            "time": row[time_col],
        }

    def _latest_clinical_measurements(self) -> dict[str, dict[str, Any]]:
        df_vitals = self.vitals.window_48h
        df_labs = self.labs.wcc_renal_window_48h

        measurements = {
            "heart_rate": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="heart_rate"
            ),
            "sbp": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="sbp"
            ),
            "dbp": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="dbp"
            ),
            "mbp": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="mbp"
            ),
            "resp_rate": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="resp_rate"
            ),
            "temperature": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="temperature"
            ),
            "spo2": self._latest_nonnull_measurement(
                df_vitals, time_col="charttime", value_col="spo2"
            ),
            "wbc": self._latest_group_measurement(
                df_labs,
                time_col="_time",
                group_col="lab_group",
                value_col="valuenum",
                group_value="wbc",
            ),
            "creatinine": self._latest_group_measurement(
                df_labs,
                time_col="_time",
                group_col="lab_group",
                value_col="valuenum",
                group_value="creatinine",
            ),
            "bun": self._latest_group_measurement(
                df_labs,
                time_col="_time",
                group_col="lab_group",
                value_col="valuenum",
                group_value="bun",
            ),
            "egfr": self._latest_group_measurement(
                df_labs,
                time_col="_time",
                group_col="lab_group",
                value_col="valuenum",
                group_value="egfr",
            ),
        }
        return measurements

    def _measurement_value(self, measurements: dict[str, dict[str, Any]], key: str) -> Any:
        return measurements.get(key, {}).get("value")

    def _measurement_time(self, measurements: dict[str, dict[str, Any]], key: str) -> Any:
        return measurements.get(key, {}).get("time")

    def _measurement_value_with_time(
        self, measurements: dict[str, dict[str, Any]], key: str
    ) -> str:
        value = self._measurement_value(measurements, key)
        time = self._measurement_time(measurements, key)
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return "NA"
        if time is None or (isinstance(time, pd.Timestamp) and pd.isna(time)):
            return self._fmt_scalar(value)
        return f"{self._fmt_scalar(value)} @ {self._fmt_scalar(time)}"

    def _build_measurement_evidence_table(
        self,
        rows: list[dict[str, Any]],
        *,
        max_rows: int = 20,
    ) -> str:
        if not rows:
            return "_No data available._"
        df = pd.DataFrame(rows)
        return self._render_dataframe_table(df, max_rows=max_rows)

    def _compute_unwellness_signals(self) -> dict[str, Any]:
        """
        Build a lightweight, programmatic clinical-severity block using the data
        already present in the report. This is not a diagnosis; it is a structured
        evidence summary for downstream reasoning.
        """
        measurements = self._latest_clinical_measurements()

        hr = self._measurement_value(measurements, "heart_rate")
        sbp = self._measurement_value(measurements, "sbp")
        mbp = self._measurement_value(measurements, "mbp")
        rr = self._measurement_value(measurements, "resp_rate")
        temp = self._measurement_value(measurements, "temperature")
        spo2 = self._measurement_value(measurements, "spo2")
        wbc = self._measurement_value(measurements, "wbc")
        creat = self._measurement_value(measurements, "creatinine")
        bun = self._measurement_value(measurements, "bun")
        egfr = self._measurement_value(measurements, "egfr")

        # -----------------------------
        # SIRS
        # temp > 38 or < 36
        # HR > 90
        # RR > 20
        # WBC > 12 or < 4
        # -----------------------------
        sirs_components: list[str] = []
        sirs_missing: list[str] = []
        sirs_score = 0
        sirs_denominator = 4

        temp_high = self._is_above(temp, 38.0)
        temp_low = self._is_below(temp, 36.0)
        if temp_high is None or temp_low is None:
            sirs_missing.append("temperature")
        elif temp_high or temp_low:
            sirs_score += 1
            sirs_components.append("temperature abnormal")

        hr_high = self._is_above(hr, 90.0)
        if hr_high is None:
            sirs_missing.append("heart_rate")
        elif hr_high:
            sirs_score += 1
            sirs_components.append("heart rate > 90/min")

        rr_sirs = self._is_above(rr, 20.0)
        if rr_sirs is None:
            sirs_missing.append("resp_rate")
        elif rr_sirs:
            sirs_score += 1
            sirs_components.append("respiratory rate > 20/min")

        wbc_high = self._is_above(wbc, 12.0)
        wbc_low = self._is_below(wbc, 4.0)
        if wbc_high is None or wbc_low is None:
            sirs_missing.append("wbc")
        elif wbc_high or wbc_low:
            sirs_score += 1
            sirs_components.append("WBC abnormal")

        # -----------------------------
        # qSOFA (partial)
        # RR >= 22
        # SBP <= 100
        # altered mentation (not currently available)
        # -----------------------------
        qsofa_components_met: list[str] = []
        qsofa_missing: list[str] = ["mentation / GCS"]
        qsofa_score_partial = 0
        qsofa_available_components = 2

        rr_qsofa = self._is_ge(rr, 22.0)
        if rr_qsofa:
            qsofa_score_partial += 1
            qsofa_components_met.append("respiratory rate >= 22/min")

        sbp_qsofa = self._is_le(sbp, 100.0)
        if sbp_qsofa:
            qsofa_score_partial += 1
            qsofa_components_met.append("SBP <= 100 mmHg")

        qsofa_status = f"{qsofa_score_partial} / {qsofa_available_components} available components"
        qsofa_complete = False

        # -----------------------------
        # Additional lightweight flags
        # -----------------------------
        hypotension_sbp = self._is_le(sbp, 100.0)
        hypotension_mbp = self._is_below(mbp, 65.0)
        hypotension_flag = None
        if hypotension_sbp is not None or hypotension_mbp is not None:
            hypotension_flag = bool(hypotension_sbp or hypotension_mbp)

        tachypnea_flag = rr_qsofa
        fever_flag = temp_high
        hypothermia_flag = temp_low
        tachycardia_flag = hr_high
        hypoxemia_flag = self._is_below(spo2, 92.0)

        leukocytosis_flag = wbc_high
        leukopenia_flag = wbc_low

        creat_high = self._is_ge(creat, 2.0)
        bun_high = self._is_above(bun, 20.0)
        egfr_low = self._is_below(egfr, 60.0)

        renal_flag = None
        if creat_high is not None or bun_high is not None or egfr_low is not None:
            renal_flag = bool(creat_high or bun_high or egfr_low)

        vitals_rows = [
            {
                "metric": "heart_rate",
                "value": self._measurement_value(measurements, "heart_rate"),
                "time_used": self._measurement_time(measurements, "heart_rate"),
            },
            {
                "metric": "sbp",
                "value": self._measurement_value(measurements, "sbp"),
                "time_used": self._measurement_time(measurements, "sbp"),
            },
            {
                "metric": "dbp",
                "value": self._measurement_value(measurements, "dbp"),
                "time_used": self._measurement_time(measurements, "dbp"),
            },
            {
                "metric": "mbp",
                "value": self._measurement_value(measurements, "mbp"),
                "time_used": self._measurement_time(measurements, "mbp"),
            },
            {
                "metric": "resp_rate",
                "value": self._measurement_value(measurements, "resp_rate"),
                "time_used": self._measurement_time(measurements, "resp_rate"),
            },
            {
                "metric": "temperature",
                "value": self._measurement_value(measurements, "temperature"),
                "time_used": self._measurement_time(measurements, "temperature"),
            },
            {
                "metric": "spo2",
                "value": self._measurement_value(measurements, "spo2"),
                "time_used": self._measurement_time(measurements, "spo2"),
            },
        ]

        labs_rows = [
            {
                "metric": "wbc",
                "value": self._measurement_value(measurements, "wbc"),
                "time_used": self._measurement_time(measurements, "wbc"),
            },
            {
                "metric": "creatinine",
                "value": self._measurement_value(measurements, "creatinine"),
                "time_used": self._measurement_time(measurements, "creatinine"),
            },
            {
                "metric": "bun",
                "value": self._measurement_value(measurements, "bun"),
                "time_used": self._measurement_time(measurements, "bun"),
            },
            {
                "metric": "egfr",
                "value": self._measurement_value(measurements, "egfr"),
                "time_used": self._measurement_time(measurements, "egfr"),
            },
        ]

        return {
            "measurements": measurements,
            "summary_items": [
                ("SIRS score", f"{sirs_score} / {sirs_denominator}"),
                ("SIRS components met", sirs_components if sirs_components else None),
                ("SIRS missing inputs", sirs_missing if sirs_missing else None),
                ("qSOFA status", qsofa_status),
                ("qSOFA complete", qsofa_complete),
                ("qSOFA components met", qsofa_components_met if qsofa_components_met else None),
                ("qSOFA missing inputs", qsofa_missing if qsofa_missing else None),
                ("Hypotension evidence", hypotension_flag),
                ("Tachypnea evidence", tachypnea_flag),
                ("Fever evidence", fever_flag),
                ("Hypothermia evidence", hypothermia_flag),
                ("Tachycardia evidence", tachycardia_flag),
                ("Hypoxemia evidence (SpO2 < 92)", hypoxemia_flag),
                ("Leukocytosis evidence", leukocytosis_flag),
                ("Leukopenia evidence", leukopenia_flag),
                ("Renal dysfunction evidence", renal_flag),
            ],
            "latest_vitals_table": self._build_measurement_evidence_table(vitals_rows, max_rows=20),
            "latest_labs_table": self._build_measurement_evidence_table(labs_rows, max_rows=20),
        }
