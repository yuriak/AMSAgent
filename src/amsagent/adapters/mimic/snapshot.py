"""One loaded MIMIC clinical snapshot shared by both views."""

from __future__ import annotations

from typing import Any, ClassVar

import pandas as pd

from .allergy import Allergy
from .antibiotics import Antibiotics
from .formatting import ClinicalFormatting
from .helpers import ContextHelpers
from .microbiology import Microbiology
from .observations import Observations
from .patient import PatientAdmission
from .radiology import Radiology
from .render import ContextRenderer
from .severity import Severity
from .source import SourceQueries
from .state import (
    AllergyContext,
    AnchorTimes,
    AntibioticContext,
    BCxCoreContext,
    BCxHistoryContext,
    LabsContext,
    PatientAdmissionContext,
    RadiologyContext,
    VitalSignsContext,
)


class MimicSnapshot(
    SourceQueries,
    ContextHelpers,
    Microbiology,
    PatientAdmission,
    Antibiotics,
    Allergy,
    Observations,
    Radiology,
    ClinicalFormatting,
    Severity,
    ContextRenderer,
):
    DEFAULT_ANCHOR_POLICY: ClassVar = {
        "patient_admission": "final",
        "antibiotics": "final",
        "vitals": "final",
        "labs": "final",
        "radiology": "final",
        "micro_history_24h": "collect",
        "micro_history_7d": "collect",
        "micro_history_6m": "collect",
    }

    def __init__(self, subject_id: int, hadm_id: int, micro_specimen_id: int) -> None:
        self.subject_id = int(subject_id)
        self.hadm_id = int(hadm_id)
        self.micro_specimen_id = int(micro_specimen_id)

        self.study_id: Any | None = None
        self.event_id: Any | None = None

        self.anchor = AnchorTimes()
        self.bcx = BCxCoreContext()
        self.history = BCxHistoryContext()
        self.patient = PatientAdmissionContext()
        self.antibiotics = AntibioticContext()
        self.allergy = AllergyContext()
        self.vitals = VitalSignsContext()
        self.labs = LabsContext()
        self.radiology = RadiologyContext()

        self.anchor_policy = dict(self.DEFAULT_ANCHOR_POLICY)

        self._raw: dict[str, pd.DataFrame | None] = {
            "micro_all": None,
            "micro_bcx": None,
            "micro_non_bcx": None,
            "micro_specimen": None,
            "micro_prev_bcx_7d": None,
            "micro_prev_other_pos_7d": None,
            "micro_prev_pos_6m": None,
            "patients": None,
            "admissions": None,
            "transfers": None,
            "prescriptions": None,
            "abx": None,
            "icustays": None,
            "vitalsign": None,
            "labevents": None,
            "d_labitems": None,
            "radiology": None,
            "radiology_detail": None,
            "discharge": None,
            "discharge_detail": None,
        }

    def load_all(
        self,
        run_sql,
        *,
        vitals_lookback_hours: float = 48,
        labs_lookback_hours: float = 48,
        radiology_lookback_days: float = 7,
    ):
        self.load_bcx_core(run_sql)
        self.load_patient_admission_context(run_sql)
        self.load_antibiotic_context(run_sql)
        self.load_allergy_context(run_sql)
        self.load_vital_sign_context(run_sql, lookback_hours=vitals_lookback_hours)
        self.load_blood_test_context(run_sql, lookback_hours=labs_lookback_hours)
        self.load_radiology_context(run_sql, lookback_days=radiology_lookback_days)
        return self
