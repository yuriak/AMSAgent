"""PatientAdmission domain preparation."""

from __future__ import annotations

import numpy as np
import pandas as pd


class PatientAdmission:
    def _location_reference_time(self):
        return self._reference_time_for("patient_admission", "final", "prelim", "collect")

    def populate_patient_identity(self):
        df = self._raw["patients"]
        if df is None:
            raise ValueError("patients is empty. Call fetch_patient_admission_rows() first.")

        self.patient.name = None
        self.patient.mrn = None
        self.patient.dob = None
        self.patient.age = None
        self.patient.gender = None
        self.patient.dob_year_estimated = None

        if df.empty:
            return

        row = df.iloc[0]
        anchor_year = row["anchor_year"] if "anchor_year" in row.index else np.nan
        anchor_age = row["anchor_age"] if "anchor_age" in row.index else np.nan

        dob_year_est = None
        if pd.notna(anchor_year) and pd.notna(anchor_age):
            try:
                dob_year_est = int(anchor_year) - int(anchor_age)
            except Exception:  # noqa: BLE001 - preserve source missing-value behavior
                dob_year_est = None
        self.patient.dob_year_estimated = dob_year_est
        self.patient.dob = dob_year_est
        self.patient.age = anchor_age
        self.patient.gender = row["gender"] if "gender" in row.index else None

    def populate_admission_status(self):
        df = self._raw["admissions"]
        if df is None:
            raise ValueError("admissions is empty. Call fetch_patient_admission_rows() first.")

        ref_time = self._location_reference_time()
        self.patient.location_reference_time = ref_time

        if df.empty:
            return

        row = df.iloc[0]
        self.patient.admittime = row["admittime"] if "admittime" in row.index else None
        self.patient.dischtime = row["dischtime"] if "dischtime" in row.index else None
        self.patient.deathtime = row["deathtime"] if "deathtime" in row.index else None
        self.patient.admission_type = (
            row["admission_type"] if "admission_type" in row.index else None
        )
        self.patient.admission_location = (
            row["admission_location"] if "admission_location" in row.index else None
        )
        self.patient.discharge_location = (
            row["discharge_location"] if "discharge_location" in row.index else None
        )

        if ref_time is None:
            self.patient.is_admitted = None
            return

        admittime = pd.to_datetime(self.patient.admittime, errors="coerce")
        dischtime = pd.to_datetime(self.patient.dischtime, errors="coerce")
        if pd.isna(admittime):
            self.patient.is_admitted = None
        elif pd.notna(dischtime):
            self.patient.is_admitted = bool(admittime <= ref_time <= dischtime)
        else:
            self.patient.is_admitted = bool(admittime <= ref_time)

    def populate_current_location(self):
        df = self._raw["transfers"]
        if df is None:
            raise ValueError("transfers is empty. Call fetch_patient_admission_rows() first.")

        ref_time = self._location_reference_time()
        self.patient.location_reference_time = ref_time
        self.patient.current_unit = None
        self.patient.current_ward = None
        self.patient.current_careunit = None
        self.patient.current_transfer_id = None

        if ref_time is None or df.empty or "intime" not in df.columns:
            return

        active_mask = (
            df["intime"].notna()
            & (df["intime"] <= ref_time)
            & (df["outtime"].isna() | (ref_time <= df["outtime"]))
        )
        df_active = df[active_mask].sort_values("intime")
        if df_active.empty:
            return

        row = df_active.iloc[-1]
        self.patient.current_transfer_id = (
            row["transfer_id"] if "transfer_id" in row.index else None
        )
        self.patient.current_careunit = row["careunit"] if "careunit" in row.index else None
        self.patient.current_unit = self.patient.current_careunit
        self.patient.current_ward = row["wardid"] if "wardid" in row.index else None

    def load_patient_admission_context(self, run_sql):
        self.fetch_patient_admission_rows(run_sql)
        self.populate_patient_identity()
        self.populate_admission_status()
        self.populate_current_location()
        return self
