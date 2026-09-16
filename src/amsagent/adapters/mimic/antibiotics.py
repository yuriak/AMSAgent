"""Antibiotics domain preparation."""

from __future__ import annotations

from typing import ClassVar

import numpy as np
import pandas as pd


class Antibiotics:
    ANTIBIOTIC_PATTERNS: ClassVar = [
        "adoxa",
        "ala-tet",
        "alodox",
        "amikacin",
        "amikin",
        "amoxicill",
        "amphotericin",
        "anidulafungin",
        "ancef",
        "clavulanate",
        "ampicillin",
        "augmentin",
        "avelox",
        "avidoxy",
        "azactam",
        "azithromycin",
        "aztreonam",
        "axetil",
        "bactocill",
        "bactrim",
        "bactroban",
        "bethkis",
        "biaxin",
        "bicillin l-a",
        "cayston",
        "cefazolin",
        "cedax",
        "cefoxitin",
        "ceftazidime",
        "cefaclor",
        "cefadroxil",
        "cefdinir",
        "cefditoren",
        "cefepime",
        "cefotan",
        "cefotetan",
        "cefotaxime",
        "ceftaroline",
        "cefpodoxime",
        "cefpirome",
        "cefprozil",
        "ceftibuten",
        "ceftin",
        "ceftriaxone",
        "cefuroxime",
        "cephalexin",
        "cephalothin",
        "cephapririn",
        "chloramphenicol",
        "cipro",
        "ciprofloxacin",
        "claforan",
        "clarithromycin",
        "cleocin",
        "clindamycin",
        "cubicin",
        "dicloxacillin",
        "dirithromycin",
        "doryx",
        "doxycy",
        "duricef",
        "dynacin",
        "ery-tab",
        "eryped",
        "eryc",
        "erythrocin",
        "erythromycin",
        "factive",
        "flagyl",
        "fortaz",
        "furadantin",
        "garamycin",
        "gentamicin",
        "kanamycin",
        "keflex",
        "kefzol",
        "ketek",
        "levaquin",
        "levofloxacin",
        "lincocin",
        "linezolid",
        "macrobid",
        "macrodantin",
        "maxipime",
        "mefoxin",
        "metronidazole",
        "meropenem",
        "methicillin",
        "minocin",
        "minocycline",
        "monodox",
        "monurol",
        "morgidox",
        "moxatag",
        "moxifloxacin",
        "mupirocin",
        "myrac",
        "nafcillin",
        "neomycin",
        "nicazel doxy 30",
        "nitrofurantoin",
        "norfloxacin",
        "noroxin",
        "ocudox",
        "ofloxacin",
        "omnicef",
        "oracea",
        "oraxyl",
        "oxacillin",
        "pc pen vk",
        "pce dispertab",
        "panixine",
        "pediazole",
        "penicillin",
        "periostat",
        "pfizerpen",
        "piperacillin",
        "tazobactam",
        "primsol",
        "proquin",
        "raniclor",
        "rifadin",
        "rifampin",
        "rocephin",
        "smz-tmp",
        "septra",
        "septra ds",
        "solodyn",
        "spectracef",
        "streptomycin",
        "sulfadiazine",
        "sulfamethoxazole",
        "trimethoprim",
        "sulfatrim",
        "sulfisoxazole",
        "suprax",
        "synercid",
        "tazicef",
        "tetracycline",
        "timentin",
        "tobramycin",
        "unasyn",
        "vancocin",
        "vancomycin",
        "vantin",
        "vibativ",
        "vibra-tabs",
        "vibramycin",
        "zinacef",
        "zithromax",
        "zosyn",
        "zyvox",
    ]

    EXCLUDED_ROUTES_EXACT: ClassVar = {"OU", "OS", "OD", "AU", "AS", "AD", "TP"}

    EXCLUDED_ROUTE_SUBSTRINGS: ClassVar = ["ear", "eye"]

    EXCLUDED_DRUG_SUBSTRINGS: ClassVar = ["cream", "desensitization", "ophth oint", "gel"]

    def _abx_reference_time(self):
        return self._reference_time_for("antibiotics", "final", "prelim", "collect")

    def populate_filtered_antibiotics(self):
        df_rx = self._raw["prescriptions"]
        if df_rx is None:
            raise ValueError("prescriptions is empty. Call fetch_prescription_rows() first.")

        if df_rx.empty or "starttime" not in df_rx.columns:
            self._set_frame("abx", pd.DataFrame(columns=df_rx.columns))
            return

        df_rx = df_rx[df_rx["starttime"].notna()].copy()
        if df_rx.empty:
            self._set_frame("abx", pd.DataFrame(columns=df_rx.columns))
            return

        drug_lower = (
            df_rx["drug"].astype(str).str.lower()
            if "drug" in df_rx.columns
            else pd.Series("", index=df_rx.index)
        )
        route_lower = (
            df_rx["route"].astype(str).str.lower()
            if "route" in df_rx.columns
            else pd.Series("", index=df_rx.index)
        )
        route_exact = (
            df_rx["route"].astype(str).str.upper()
            if "route" in df_rx.columns
            else pd.Series("", index=df_rx.index)
        )
        drug_type_upper = (
            df_rx["drug_type"].astype(str).str.upper()
            if "drug_type" in df_rx.columns
            else pd.Series("", index=df_rx.index)
        )

        is_antibiotic_name = drug_lower.apply(
            lambda x: any(p in x for p in self.ANTIBIOTIC_PATTERNS)
        )
        keep_drug_type = ~drug_type_upper.isin(["BASE"])
        keep_route = ~route_exact.isin(self.EXCLUDED_ROUTES_EXACT)
        keep_route &= ~route_lower.apply(
            lambda x: any(p in x for p in self.EXCLUDED_ROUTE_SUBSTRINGS)
        )
        keep_drug = ~drug_lower.apply(lambda x: any(p in x for p in self.EXCLUDED_DRUG_SUBSTRINGS))

        df_abx = df_rx[is_antibiotic_name & keep_drug_type & keep_route & keep_drug].copy()
        if not df_abx.empty:
            df_abx.insert(0, "is_antibiotic_by_rule", True)
            sort_cols = [
                c
                for c in ["starttime", "stoptime", "drug", "route", "pharmacy_id"]
                if c in df_abx.columns
            ]
            if sort_cols:
                df_abx = df_abx.sort_values(sort_cols)

        self._set_frame("abx", df_abx)

    def populate_current_antibiotics(self):
        df = self._raw["abx"]
        if df is None:
            raise ValueError("abx is empty. Call populate_filtered_antibiotics() first.")

        t_ref = self._abx_reference_time()
        self.antibiotics.reference_time = t_ref
        self.antibiotics.current = None
        self.antibiotics.current_count = None
        self.antibiotics.current_list = None

        if t_ref is None or pd.isna(t_ref):
            return
        if df.empty:
            self.antibiotics.current = pd.DataFrame(columns=df.columns)
            self.antibiotics.current_count = 0
            self.antibiotics.current_list = []
            return

        df_current = df[
            (df["starttime"] <= t_ref) & (df["stoptime"].isna() | (df["stoptime"] >= t_ref))
        ].copy()
        if df_current.empty:
            self.antibiotics.current = df_current
            self.antibiotics.current_count = 0
            self.antibiotics.current_list = []
            return

        df_current.insert(0, "as_of_time", t_ref)
        df_current.insert(1, "is_active_at_reference_time", True)
        df_current["hours_from_start_to_reference"] = (
            t_ref - df_current["starttime"]
        ).dt.total_seconds() / 3600.0
        df_current["hours_from_reference_to_stop"] = np.where(
            df_current["stoptime"].notna(),
            (df_current["stoptime"] - t_ref).dt.total_seconds() / 3600.0,
            np.nan,
        )

        if "drug" in df_current.columns:
            summary = df_current["drug"].astype(str)
            if "dose_val_rx" in df_current.columns:
                summary = summary + " " + df_current["dose_val_rx"].astype(str)
            if "dose_unit_rx" in df_current.columns:
                summary = summary + " " + df_current["dose_unit_rx"].astype(str)
            if "doses_per_24_hrs" in df_current.columns:
                summary = summary + " | freq_per_24h=" + df_current["doses_per_24_hrs"].astype(str)
            if "route" in df_current.columns:
                summary = summary + " | route=" + df_current["route"].astype(str)
            df_current["regimen_summary"] = summary

        self.antibiotics.current = df_current
        self.antibiotics.current_count = int(df_current.shape[0])
        self.antibiotics.current_list = df_current.to_dict(orient="records")

    def populate_prior_antibiotics_raw(self):
        df = self._raw["abx"]
        if df is None:
            raise ValueError("abx is empty. Call populate_filtered_antibiotics() first.")

        t_ref = self._abx_reference_time()
        self.antibiotics.reference_time = t_ref
        self.antibiotics.prior_raw = None
        self.antibiotics.prior_count = None
        self.antibiotics.prior_list = None

        if t_ref is None or pd.isna(t_ref):
            return
        if df.empty:
            self.antibiotics.prior_raw = pd.DataFrame(columns=df.columns)
            self.antibiotics.prior_count = 0
            self.antibiotics.prior_list = []
            return

        df_prior = df[df["starttime"] < t_ref].copy()
        if df_prior.empty:
            self.antibiotics.prior_raw = df_prior
            self.antibiotics.prior_count = 0
            self.antibiotics.prior_list = []
            return

        df_prior.insert(0, "as_of_time", t_ref)
        df_prior["is_active_at_reference_time"] = (df_prior["starttime"] <= t_ref) & (
            df_prior["stoptime"].isna() | (df_prior["stoptime"] >= t_ref)
        )
        df_prior["hours_before_reference_started"] = (
            t_ref - df_prior["starttime"]
        ).dt.total_seconds() / 3600.0
        df_prior["hours_before_reference_stopped"] = np.where(
            df_prior["stoptime"].notna(),
            (t_ref - df_prior["stoptime"]).dt.total_seconds() / 3600.0,
            np.nan,
        )

        self.antibiotics.prior_raw = df_prior
        self.antibiotics.prior_count = int(df_prior.shape[0])
        self.antibiotics.prior_list = df_prior.to_dict(orient="records")

    def populate_prior_antibiotic_courses(self, gap_threshold_hours: float = 0.1):
        df_prior = self.antibiotics.prior_raw
        if df_prior is None:
            raise ValueError("prior_raw is empty. Call populate_prior_antibiotics_raw() first.")

        t_ref = self._abx_reference_time()
        self.antibiotics.reference_time = t_ref
        self.antibiotics.prior_courses_negative_duration_count = 0
        self.antibiotics.prior_courses_negative_duration_indices = []

        if df_prior.empty:
            self.antibiotics.prior_courses = pd.DataFrame()
            self.antibiotics.prior_courses_count = 0
            self.antibiotics.prior_courses_list = []
            return

        key_cols = [
            c
            for c in ["drug", "route", "dose_val_rx", "dose_unit_rx", "doses_per_24_hrs"]
            if c in df_prior.columns
        ]
        if not key_cols:
            self.antibiotics.prior_courses = pd.DataFrame()
            self.antibiotics.prior_courses_count = 0
            self.antibiotics.prior_courses_list = []
            return

        gap_threshold = pd.Timedelta(hours=float(gap_threshold_hours))
        df_tmp = df_prior.copy()
        for c in key_cols:
            df_tmp[c] = df_tmp[c].where(df_tmp[c].notna(), np.nan)
            if c in ["drug", "route", "dose_unit_rx"]:
                df_tmp[c] = df_tmp[c].astype(str)

        course_rows = []
        for _, g in df_tmp.groupby(key_cols, dropna=False):
            g = g.sort_values("starttime")
            cur_start = None
            cur_end = None
            first_row = None
            rows_merged = 0

            for _, row in g.iterrows():
                s = row["starttime"]
                e = row["stoptime"] if pd.notna(row["stoptime"]) else pd.NaT

                if cur_start is None:
                    cur_start, cur_end, first_row, rows_merged = s, e, row, 1
                    continue

                if pd.isna(cur_end):
                    gap = pd.Timedelta(0)
                else:
                    gap = s - cur_end

                if gap <= gap_threshold:
                    if pd.isna(cur_end) or (pd.notna(e) and e > cur_end):
                        cur_end = e
                    rows_merged += 1
                    continue

                course_rows.append(
                    self._build_course_row(
                        first_row, key_cols, cur_start, cur_end, rows_merged, t_ref
                    )
                )
                cur_start, cur_end, first_row, rows_merged = s, e, row, 1

            if cur_start is not None:
                course_rows.append(
                    self._build_course_row(
                        first_row, key_cols, cur_start, cur_end, rows_merged, t_ref
                    )
                )

        df_courses = pd.DataFrame(course_rows)
        if not df_courses.empty:
            neg_mask = df_courses["course_duration_days"].notna() & (
                df_courses["course_duration_days"] < 0
            )
            self.antibiotics.prior_courses_negative_duration_count = int(neg_mask.sum())
            self.antibiotics.prior_courses_negative_duration_indices = df_courses.index[
                neg_mask
            ].tolist()
            if neg_mask.any():
                df_courses.loc[neg_mask, "course_duration_days"] = 0.0

            df_courses.insert(0, "as_of_time", t_ref)
            if pd.notna(t_ref):
                df_courses["hours_before_reference_course_started"] = (
                    t_ref - df_courses["course_starttime"]
                ).dt.total_seconds() / 3600.0
                df_courses["hours_before_reference_course_stopped"] = np.where(
                    df_courses["course_stoptime"].notna(),
                    (t_ref - df_courses["course_stoptime"]).dt.total_seconds() / 3600.0,
                    np.nan,
                )
            sort_cols = [
                c for c in ["course_starttime", "drug", "route"] if c in df_courses.columns
            ]
            if sort_cols:
                df_courses = df_courses.sort_values(sort_cols)

        self.antibiotics.prior_courses = df_courses
        self.antibiotics.prior_courses_count = (
            int(df_courses.shape[0]) if not df_courses.empty else 0
        )
        self.antibiotics.prior_courses_list = (
            df_courses.to_dict(orient="records") if not df_courses.empty else []
        )

    @staticmethod
    def _build_course_row(first_row, key_cols, cur_start, cur_end, rows_merged, t_ref):
        dur_days = (
            (cur_end - cur_start).total_seconds() / 86400.0
            if (pd.notna(cur_start) and pd.notna(cur_end))
            else np.nan
        )
        out = {c: first_row.get(c, np.nan) for c in key_cols}
        out.update(
            {
                "course_starttime": cur_start,
                "course_stoptime": cur_end,
                "course_duration_days": dur_days,
                "n_rows_merged": rows_merged,
                "is_active_at_reference_time": (
                    pd.notna(t_ref)
                    and pd.notna(cur_start)
                    and (cur_start <= t_ref)
                    and (pd.isna(cur_end) or cur_end >= t_ref)
                ),
            }
        )
        return out

    def load_antibiotic_context(self, run_sql):
        self.fetch_prescription_rows(run_sql)
        self.populate_filtered_antibiotics()
        self.populate_current_antibiotics()
        self.populate_prior_antibiotics_raw()
        self.populate_prior_antibiotic_courses()
        return self
