"""Observations clinical display."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .fields import (
    COLLECTION_VITAL_TOLERANCE_HOURS,
    CORE_VITAL_LOOKBACK_HOURS,
    CORE_VITAL_TYPES,
    FOCUSED_LAB_TYPES,
    HEMODYNAMIC_VITAL_TYPES,
    LAB_RESULT_TYPES,
    RESPIRATORY_TEMPERATURE_VITAL_TYPES,
)
from .formatting import (
    _clean,
    _fmt,
    _has_value,
    _kv,
    _markdown_table,
)


class Observations:
    def _result_cell(self, row: pd.Series) -> str:
        result = row.get("result_value")
        if not _has_value(result):
            return ""
        limits = ""
        lower = row.get("lower_limit")
        upper = row.get("upper_limit")
        if _has_value(lower) and _has_value(upper):
            limits = f" [{_fmt(lower)}–{_fmt(upper)}]"
        elif _has_value(lower):
            limits = f" [{_fmt(lower)}]"
        elif _has_value(upper):
            limits = f" [{_fmt(upper)}]"
        normalcy = _clean(row.get("normalcy"))
        return f"{_fmt(result)}{limits}" + (f" ({normalcy})" if normalcy else "")

    def _wide_results(self, frame: pd.DataFrame, types: list[str]) -> str:
        if frame.empty or not types:
            return "_No records._"
        work = frame[frame["result_type"].isin(types)].copy()
        if work.empty:
            return "_No records._"
        work["display"] = work.apply(self._result_cell, axis=1)
        grouped = (
            work.sort_values(["observed_at", "_source_row_number"], kind="stable")
            .groupby(["observed_at", "result_type"], dropna=False, sort=True)["display"]
            .agg("; ".join)
            .unstack("result_type")
            .reset_index()
        )
        ordered = ["observed_at"] + [name for name in types if name in grouped.columns]
        return _markdown_table(
            grouped[ordered],
            [(name, "Observed" if name == "observed_at" else name) for name in ordered],
        )

    def _results_context(self) -> dict[str, Any]:
        results = self.tables["results"].copy()
        labs = results[results["result_type"].isin(LAB_RESULT_TYPES)].copy()
        vitals = results[~results["result_type"].isin(LAB_RESULT_TYPES)].copy()
        lookback_start = self.reference_time - pd.Timedelta(hours=CORE_VITAL_LOOKBACK_HOURS)
        recent_vitals = vitals[vitals["observed_at"].ge(lookback_start)].copy()
        core = recent_vitals[recent_vitals["result_type"].isin(CORE_VITAL_TYPES)].copy()
        other = recent_vitals[~recent_vitals["result_type"].isin(CORE_VITAL_TYPES)].copy()
        candidates = core[
            core["observed_at"].between(
                self.anchor_cult - pd.Timedelta(hours=COLLECTION_VITAL_TOLERANCE_HOURS),
                self.anchor_cult + pd.Timedelta(hours=COLLECTION_VITAL_TOLERANCE_HOURS),
            )
        ].copy()
        if not candidates.empty:
            candidates["hours_from_collection"] = (
                candidates["observed_at"] - self.anchor_cult
            ).dt.total_seconds() / 3600
            candidates["_absolute_delta"] = candidates["hours_from_collection"].abs()
            collection_nearest = (
                candidates.sort_values(
                    ["result_type", "_absolute_delta", "observed_at", "_source_row_number"],
                    kind="stable",
                )
                .groupby("result_type", as_index=False, sort=True)
                .head(1)
                .drop(columns=["_absolute_delta"])
            )
        else:
            collection_nearest = candidates
        latest_labs = (
            labs.sort_values(["observed_at", "_source_row_number"], kind="stable")
            .groupby("result_type", as_index=False, sort=True)
            .tail(1)
            .sort_values(["result_type", "observed_at"], kind="stable")
        )
        latest_columns = [
            ("observed_at", "Observed"),
            ("result_type", "Result"),
            ("result_value", "Value"),
            ("lower_limit", "Lower limit"),
            ("upper_limit", "Upper limit"),
            ("normalcy", "Normalcy"),
        ]
        collection_display = collection_nearest.copy()
        if not collection_display.empty:
            collection_display["result_value"] = collection_display.apply(self._result_cell, axis=1)
            collection_display["hours_from_collection"] = collection_display[
                "hours_from_collection"
            ].map(lambda value: f"{value:+.2f}")
        return {
            "vitals_kv": _kv(
                [
                    (
                        "Observation period",
                        f"{_fmt(results['observed_at'].min())} to {_fmt(results['observed_at'].max())}"
                        if not results.empty
                        else None,
                    ),
                    (
                        "Core vital-sign period",
                        f"{_fmt(lookback_start)} to {_fmt(self.reference_time)}",
                    ),
                    ("Core observations closest to collection", len(collection_nearest)),
                    ("Other bedside observations", len(other)),
                ]
            ),
            "collection_vitals_md": _markdown_table(
                collection_display,
                [
                    ("observed_at", "Observed"),
                    (
                        "hours_from_collection",
                        "Hours relative to BCx collection (before − / after +)",
                    ),
                    ("result_type", "Vital"),
                    ("result_value", "Value [limits] (normalcy)"),
                ],
            ),
            "hemodynamic_vitals_wide_md": self._wide_results(core, list(HEMODYNAMIC_VITAL_TYPES)),
            "respiratory_temperature_vitals_wide_md": self._wide_results(
                core, list(RESPIRATORY_TEMPERATURE_VITAL_TYPES)
            ),
            "other_results_wide_md": self._wide_results(
                other, sorted(other["result_type"].dropna().astype(str).unique())
            ),
            "labs_kv": _kv(
                [
                    ("Laboratory result rows", len(labs)),
                    ("Laboratory result types", labs["result_type"].nunique()),
                    (
                        "Latest WBC",
                        _fmt(
                            latest_labs.loc[
                                latest_labs["result_type"].eq("WBC"), "result_value"
                            ].iloc[0]
                        )
                        if latest_labs["result_type"].eq("WBC").any()
                        else None,
                    ),
                    (
                        "Latest creatinine",
                        _fmt(
                            latest_labs.loc[
                                latest_labs["result_type"].eq("Creatinine"), "result_value"
                            ].iloc[0]
                        )
                        if latest_labs["result_type"].eq("Creatinine").any()
                        else None,
                    ),
                    (
                        "Latest eGFR",
                        _fmt(
                            latest_labs.loc[
                                latest_labs["result_type"].eq("eGFR"), "result_value"
                            ].iloc[0]
                        )
                        if latest_labs["result_type"].eq("eGFR").any()
                        else None,
                    ),
                ]
            ),
            "latest_labs_md": _markdown_table(latest_labs, latest_columns),
            "focused_labs_wide_md": self._wide_results(labs, sorted(FOCUSED_LAB_TYPES)),
        }
