"""Patient clinical display."""

from __future__ import annotations

from typing import Any

import pandas as pd

from .fields import (
    NOT_AVAILABLE,
)
from .formatting import (
    _kv,
)


class Patient:
    def _patient_context(self) -> dict[str, Any]:
        start = pd.Timestamp(self.cohort["health_service_start_datetime"])
        end = pd.Timestamp(self.cohort["health_service_end_datetime"])
        admitted = bool(start <= self.reference_time <= end)
        return {
            "patient_kv": _kv(
                [
                    ("Patient ID", self.cohort.get("patient_id")),
                    ("Health service journey ID", self.cohort.get("health_service_journey_id")),
                    ("Episode ID", self.cohort.get("episode_id")),
                    ("Name", NOT_AVAILABLE),
                    ("Date of birth", NOT_AVAILABLE),
                    ("MRN", NOT_AVAILABLE),
                    ("Patient admitted at Reference time", "Yes" if admitted else "No"),
                    ("Episode type", self.cohort.get("episode_type")),
                    ("Current unit at Reference time", None),
                    ("Current ward at Reference time", None),
                    ("Blood culture collection unit", self.cohort.get("collection_unit")),
                    ("Blood culture collection ward", self.cohort.get("collection_ward")),
                ]
            )
        }
