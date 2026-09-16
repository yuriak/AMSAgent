"""Medications clinical display."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .formatting import (
    _kv,
    _markdown_table,
)


class Medications:
    def _antibiotic_context(self) -> dict[str, Any]:
        abx = self.tables["antibiotics"].copy()
        active = abx[abx["active_at_rast"].fillna(False).astype(bool)].copy()
        regimen_columns = ["antibiotic_name", "dose", "dose_unit", "route", "frequency"]
        if not active.empty:
            active = (
                active.sort_values(["administered_at", "_source_row_number"], kind="stable")
                .groupby(regimen_columns, dropna=False, sort=True, as_index=False)
                .tail(1)
            )
        recent_start = self.reference_time - pd.Timedelta(hours=24)
        recent = abx[abx["administered_at"].between(recent_start, self.reference_time)].copy()
        earlier = abx[abx["administered_at"].lt(recent_start)].copy()
        admin_columns = [
            ("administered_at", "Administered"),
            ("ordered_at", "Ordered"),
            ("antibiotic_name", "Antibiotic"),
            ("dose", "Dose"),
            ("dose_unit", "Unit"),
            ("route", "Route"),
            ("frequency", "Frequency"),
            ("active_at_rast", "Active at Reference time"),
        ]
        return {
            "abx_kv": _kv(
                [
                    ("Antibiotic administrations in the prior 24 hours", len(recent)),
                    ("Earlier antibiotic administrations", len(earlier)),
                    ("Antibiotic regimens active at Reference time", len(active)),
                ]
            ),
            "active_abx_md": _markdown_table(active, admin_columns),
            "recent_abx_md": _markdown_table(recent, admin_columns),
            "earlier_abx_md": _markdown_table(earlier, admin_columns),
        }

    def _allergy_context(self) -> dict[str, Any]:
        allergies = self.tables["allergies"]
        return {
            "allergy_kv": _kv([("Allergy records", len(allergies))]),
            "allergy_md": (
                "No known allergies"
                if allergies.empty
                else _markdown_table(
                    allergies,
                    [
                        ("noted_at", "Noted"),
                        ("allergy_name", "Allergy"),
                        ("severity", "Severity"),
                        ("reaction_notes", "Reaction notes"),
                    ],
                )
            ),
        }
