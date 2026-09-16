"""Radiology clinical display."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .fields import (
    NOT_AVAILABLE,
    RADIOLOGY_DETAIL_LOOKBACK_DAYS,
)
from .formatting import (
    _clean,
    _fmt,
    _kv,
    _markdown_table,
)


class Radiology:
    def _radiology_context(self) -> dict[str, Any]:
        radiology = self.tables["radiology"].copy()
        available = radiology[
            radiology["report_available_at_reference"].fillna(False).astype(bool)
        ].copy()
        detailed = available[
            available["performed_at"].ge(
                self.reference_time - pd.Timedelta(days=RADIOLOGY_DETAIL_LOOKBACK_DAYS)
            )
        ].copy()
        metadata = radiology.copy()
        metadata["availability"] = metadata["report_available_at_reference"].map(
            {
                True: "Report available at Reference time",
                False: "Report not available at Reference time",
            }
        )
        reports = [
            {
                "number": index,
                "type": _fmt(row.get("report_type")),
                "performed": _fmt(row.get("performed_at")),
                "verified": _fmt(row.get("verified_at")),
                "text": _clean(row.get("report_text")) or NOT_AVAILABLE,
            }
            for index, (_, row) in enumerate(detailed.iterrows(), start=1)
        ]
        return {
            "radiology_kv": _kv(
                [
                    ("Examinations performed by Reference time", len(radiology)),
                    ("Reports available by Reference time", len(available)),
                ]
            ),
            "radiology_metadata_md": _markdown_table(
                metadata,
                [
                    ("performed_at", "Performed"),
                    ("report_type", "Type"),
                    ("availability", "Availability"),
                    ("verified_at", "Verified (only if available)"),
                ],
            ),
            "radiology_reports": reports,
        }
