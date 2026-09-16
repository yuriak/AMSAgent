"""MIMIC table retrieval. Queries retain source-specific clinical selection."""

from __future__ import annotations

import pandas as pd


class SourceQueries:
    def fetch_microbiology_rows(self, run_sql):
        sql = f"""
        SELECT *
        FROM `physionet-data.mimiciv_3_1_hosp.microbiologyevents`
        WHERE subject_id = {self.subject_id}
        AND hadm_id = {self.hadm_id}
        """
        df = self._query(run_sql, sql)

        if not df.empty:
            df["_sampletime"] = self._sample_time(df)
            df["_storetime"] = self._store_time(df)
        else:
            df["_sampletime"] = pd.Series(dtype="datetime64[ns]")
            df["_storetime"] = pd.Series(dtype="datetime64[ns]")

        self._set_frame("micro_all", df)

        if "spec_type_desc" in df.columns:
            spec_upper = df["spec_type_desc"].fillna("").astype(str).str.upper()
            self._set_frame("micro_bcx", df[spec_upper.eq("BLOOD CULTURE")].copy())
            self._set_frame("micro_non_bcx", df[~spec_upper.eq("BLOOD CULTURE")].copy())
        else:
            self._set_frame("micro_bcx", pd.DataFrame(columns=df.columns))
            self._set_frame("micro_non_bcx", df.copy())
        return self._raw["micro_all"]

    def fetch_patient_admission_rows(self, run_sql):
        patients = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.patients`
            WHERE subject_id = {self.subject_id}
            """,
        )
        admissions = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.admissions`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )
        transfers = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.transfers`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )

        if not transfers.empty:
            for col in ["intime", "outtime"]:
                if col in transfers.columns:
                    transfers[col] = pd.to_datetime(transfers[col], errors="coerce")
        if not admissions.empty:
            for col in ["admittime", "dischtime", "deathtime"]:
                if col in admissions.columns:
                    admissions[col] = pd.to_datetime(admissions[col], errors="coerce")

        self._set_frame("patients", patients)
        self._set_frame("admissions", admissions)
        self._set_frame("transfers", transfers)

    def fetch_prescription_rows(self, run_sql):
        df = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.prescriptions`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )

        if not df.empty:
            for col in ["starttime", "stoptime"]:
                if col in df.columns:
                    df[col] = pd.to_datetime(df[col], errors="coerce")
            for col in ["drug", "route", "drug_type", "drug_name_generic", "formulary_drug_cd"]:
                if col in df.columns:
                    df[col] = df[col].astype(str).str.strip()

        self._set_frame("prescriptions", df)
        return df

    def fetch_discharge_note_rows(self, run_sql):
        """
        Pull discharge notes for this admission.
        If your local note table name differs, only this SQL needs to change.
        """
        df = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_note.discharge`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )

        if not df.empty:
            for col in ["charttime", "storetime"]:
                if col in df.columns:
                    df[col] = pd.to_datetime(df[col], errors="coerce")

        self._set_frame("discharge", df)
        return df

    def fetch_vital_sign_rows(self, run_sql):
        df_icu = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_icu.icustays`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )
        if not df_icu.empty:
            for col in ["intime", "outtime"]:
                if col in df_icu.columns:
                    df_icu[col] = pd.to_datetime(df_icu[col], errors="coerce")
        self._set_frame("icustays", df_icu)
        self.vitals.has_icu_stay = bool(not df_icu.empty)

        if df_icu.empty or "stay_id" not in df_icu.columns:
            self._set_frame("vitalsign", pd.DataFrame())
            self.vitals.has_data = False
            return

        stay_ids = df_icu["stay_id"].dropna().unique().tolist()
        if not stay_ids:
            self._set_frame("vitalsign", pd.DataFrame())
            self.vitals.has_data = False
            return

        stay_ids_sql = ", ".join(str(int(x)) for x in stay_ids)
        df_vs = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_derived.vitalsign`
            WHERE stay_id IN ({stay_ids_sql})
            """,
        )
        if not df_vs.empty and "charttime" in df_vs.columns:
            df_vs["charttime"] = pd.to_datetime(df_vs["charttime"], errors="coerce")
        self._set_frame("vitalsign", df_vs)
        self.vitals.has_data = bool(not df_vs.empty)

    def fetch_labevent_rows(self, run_sql):
        df = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_3_1_hosp.labevents`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )
        if not df.empty:
            if "charttime" in df.columns:
                df["charttime"] = pd.to_datetime(df["charttime"], errors="coerce")
            if "chartdate" in df.columns:
                df["chartdate"] = pd.to_datetime(df["chartdate"], errors="coerce")

            charttime = (
                pd.to_datetime(df["charttime"], errors="coerce")
                if "charttime" in df.columns
                else pd.Series(pd.NaT, index=df.index)
            )
            chartdate = (
                pd.to_datetime(df["chartdate"], errors="coerce")
                if "chartdate" in df.columns
                else pd.Series(pd.NaT, index=df.index)
            )
            df["_time"] = charttime.reindex(df.index).fillna(chartdate.reindex(df.index))
        else:
            df["_time"] = pd.Series(dtype="datetime64[ns]")

        self._set_frame("labevents", df)
        self.labs.has_data = bool(not df.empty)

    def fetch_radiology_rows(self, run_sql):
        df = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_note.radiology`
            WHERE subject_id = {self.subject_id}
            AND hadm_id = {self.hadm_id}
            """,
        )
        if not df.empty:
            for col in ["charttime", "storetime"]:
                if col in df.columns:
                    df[col] = pd.to_datetime(df[col], errors="coerce")
        self._set_frame("radiology", df)
        self.radiology.has_data = bool(not df.empty)

    def fetch_radiology_detail_rows(self, run_sql):
        df_rad = self._raw["radiology"]
        if df_rad is None:
            raise ValueError("radiology is empty. Call fetch_radiology_rows() first.")

        if df_rad.empty or "note_id" not in df_rad.columns:
            self._set_frame("radiology_detail", pd.DataFrame())
            return

        note_ids = df_rad["note_id"].dropna().astype(str).unique().tolist()
        if not note_ids:
            self._set_frame("radiology_detail", pd.DataFrame())
            return

        note_ids_sql = ", ".join("'{}'".format(x.replace('"', '""')) for x in note_ids)
        df_detail = self._query(
            run_sql,
            f"""
            SELECT *
            FROM `physionet-data.mimiciv_note.radiology_detail`
            WHERE note_id IN ({note_ids_sql})
            """,
        )
        self._set_frame("radiology_detail", df_detail)

    def _query(self, run_sql, sql: str) -> pd.DataFrame:
        return run_sql(sql).copy()
