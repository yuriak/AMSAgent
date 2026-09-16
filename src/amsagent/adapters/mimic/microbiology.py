"""Microbiology clinical derivation."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .culture_status import CultureStatus
from .history import CultureHistory


class Microbiology(CultureStatus, CultureHistory):
    def fetch_current_specimen_rows(self):
        df_bcx = self._raw["micro_bcx"]
        if df_bcx is None:
            raise ValueError("micro_bcx is empty. Call fetch_microbiology_rows() first.")

        df_spec = df_bcx[df_bcx["micro_specimen_id"] == self.micro_specimen_id].copy()
        return self._set_frame("micro_specimen", df_spec)

    def populate_bcx_core_from_specimen_rows(self) -> None:
        df_spec = self._raw["micro_specimen"]
        if df_spec is None:
            raise ValueError("micro_specimen is empty. Call fetch_current_specimen_rows() first.")

        if df_spec.empty:
            self.bcx.accession_number = self.micro_specimen_id
            self.bcx.spec_type_desc = None
            self.bcx.spec_itemid = None
            self.bcx.test_name_list = None
            self.bcx.comments_list = None
            self.bcx.organism_list = None
            self.bcx.num_species = None
            self.bcx.is_polymicrobial = None
            self.bcx.organism = None
            self.bcx.commensal_flag = None
            self.bcx.blood_drawn = None
            self.bcx.collection_time = pd.NaT
            self.bcx.charttime = None
            self.bcx.storetime = pd.NaT
            self.bcx.prelim_time = pd.NaT
            self.bcx.final_time = pd.NaT
            self.bcx.coll_to_flag_hours = None
            self.bcx.growth = None
            self.bcx.growth_detail = None
            self.bcx.stain_detail = None
            self.bcx.has_prelim_result = False
            self.bcx.has_final_result = False
            self.bcx.has_susceptibility = False
            self.bcx.result_rows = df_spec.copy()
            self.bcx.organism_rows = None
            self.bcx.susceptibility_rows = None
            self.anchor.collect = None
            self.anchor.prelim = None
            self.anchor.final = None
            return

        df = df_spec.copy()

        # 只按时间排序，不再按 test_seq / microevent_id 排
        if "_storetime" in df.columns:
            df = df.sort_values("_storetime", na_position="last").reset_index(drop=True)

        test_name_upper = (
            df["test_name"].fillna("").astype(str).str.strip().str.upper()
            if "test_name" in df.columns
            else pd.Series("", index=df.index)
        )

        test_itemid_num = (
            pd.to_numeric(df["test_itemid"], errors="coerce")
            if "test_itemid" in df.columns
            else pd.Series(np.nan, index=df.index)
        )

        test_seq_num = (
            pd.to_numeric(df["test_seq"], errors="coerce")
            if "test_seq" in df.columns
            else pd.Series(np.nan, index=df.index)
        )

        # --------------------------------------------------
        # 1) 识别 gram stain rows
        # 不依赖 comment
        # --------------------------------------------------
        aerobic_gram_mask = test_itemid_num.eq(90203) | test_name_upper.eq(
            "AEROBIC BOTTLE GRAM STAIN"
        )
        anaerobic_gram_mask = test_itemid_num.eq(90204) | test_name_upper.eq(
            "ANAEROBIC BOTTLE GRAM STAIN"
        )
        gram_mask = aerobic_gram_mask | anaerobic_gram_mask

        df_gram = df.loc[gram_mask].copy()
        df_seq1 = df.loc[test_seq_num.eq(1)].copy()

        # --------------------------------------------------
        # 2) 基础 specimen 信息
        # --------------------------------------------------
        self.bcx.accession_number = self.micro_specimen_id
        self.bcx.spec_type_desc = (
            self._first_nonnull(df["spec_type_desc"]) if "spec_type_desc" in df.columns else None
        )
        self.bcx.spec_itemid = (
            self._first_nonnull(df["spec_itemid"]) if "spec_itemid" in df.columns else None
        )
        self.bcx.test_name_list = (
            self._safe_unique_str_list(df["test_name"]) if "test_name" in df.columns else None
        )

        # comments_list: 过滤掉 ___ / Unknown / 空值
        cleaned_comments = []
        if "comments" in df.columns:
            for x in df["comments"].tolist():
                if pd.isna(x):
                    continue
                c = str(x).strip()
                if not c:
                    continue
                cleaned_comments.append(c)
        self.bcx.comments_list = sorted(set(cleaned_comments)) if cleaned_comments else None

        # --------------------------------------------------
        # 3) organism / susceptibility 主要从 test_seq=1 抽
        # --------------------------------------------------
        organism_source = df_seq1 if not df_seq1.empty else df

        organism_list = (
            self._safe_unique_str_list(organism_source["org_name"])
            if "org_name" in organism_source.columns
            else []
        )
        self.bcx.organism_list = organism_list or None
        self.bcx.num_species = len(organism_list)
        self.bcx.is_polymicrobial = (
            True if len(organism_list) > 1 else False if len(organism_list) == 1 else None
        )
        self.bcx.commensal_flag = None
        self.bcx.blood_drawn = None

        # --------------------------------------------------
        # 4) 时间点
        # collect: specimen sample time
        # prelim: 若存在 gram rows，取 gram rows 中最晚的 _storetime
        #         否则 fallback 到 seq1 中最早有效结果时间
        # final: 全 specimen 最晚 _storetime
        # --------------------------------------------------
        self.bcx.collection_time = (
            df["_sampletime"].min()
            if "_sampletime" in df.columns and df["_sampletime"].notna().any()
            else pd.NaT
        )
        self.bcx.charttime = (
            self._first_nonnull(df["charttime"]) if "charttime" in df.columns else None
        )
        self.bcx.storetime = (
            df["_storetime"].max()
            if "_storetime" in df.columns and df["_storetime"].notna().any()
            else pd.NaT
        )

        # preliminary time
        prelim_time = pd.NaT
        if not df_gram.empty and "_storetime" in df_gram.columns:
            gram_times = df_gram["_storetime"].dropna().sort_values()
            if not gram_times.empty:
                prelim_time = gram_times.iloc[-1]
        else:
            seq1_result_mask = pd.Series(False, index=df_seq1.index)
            if not df_seq1.empty:
                if "org_name" in df_seq1.columns:
                    seq1_result_mask |= df_seq1["org_name"].notna()
                if "ab_name" in df_seq1.columns:
                    seq1_result_mask |= df_seq1["ab_name"].notna()

                seq1_result_times = df_seq1.loc[
                    seq1_result_mask & df_seq1["_storetime"].notna(), "_storetime"
                ].sort_values()
                if not seq1_result_times.empty:
                    prelim_time = seq1_result_times.iloc[0]
                else:
                    seq1_all_times = df_seq1["_storetime"].dropna().sort_values()
                    if not seq1_all_times.empty:
                        prelim_time = seq1_all_times.iloc[0]

        self.bcx.prelim_time = prelim_time

        # final time
        final_time = pd.NaT
        if "_storetime" in df.columns:
            all_times = df["_storetime"].dropna().sort_values()
            if not all_times.empty:
                final_time = all_times.iloc[-1]
        self.bcx.final_time = final_time

        self.anchor.collect = (
            self.bcx.collection_time if pd.notna(self.bcx.collection_time) else None
        )
        self.anchor.prelim = self.bcx.prelim_time if pd.notna(self.bcx.prelim_time) else None
        self.anchor.final = self.bcx.final_time if pd.notna(self.bcx.final_time) else None

        if pd.notna(self.bcx.collection_time) and pd.notna(self.bcx.prelim_time):
            self.bcx.coll_to_flag_hours = (
                self.bcx.prelim_time - self.bcx.collection_time
            ).total_seconds() / 3600.0
        else:
            self.bcx.coll_to_flag_hours = None

        # --------------------------------------------------
        # 5) growth / stain / bottle detail
        # gram row 的存在本身就是 positive evidence
        # 不再用 comment 判别 gram row
        # --------------------------------------------------
        growth_detail = {
            "aerobic_gram_test_present": bool(aerobic_gram_mask.any()),
            "anaerobic_gram_test_present": bool(anaerobic_gram_mask.any()),
        }

        stain_detail = {}

        if not df_gram.empty and "comments" in df_gram.columns:
            gram_comments_cleaned = []
            for x in df_gram["comments"].tolist():
                if pd.isna(x):
                    continue
                c = str(x).strip()
                if not c:
                    continue
                gram_comments_cleaned.append(c)

            if gram_comments_cleaned:
                stain_detail["all_gram_comments"] = gram_comments_cleaned

        has_gram_row = bool(not df_gram.empty)
        has_org = (
            bool("org_name" in df_seq1.columns and df_seq1["org_name"].notna().any())
            if not df_seq1.empty
            else False
        )
        has_susc = (
            bool("ab_name" in df_seq1.columns and df_seq1["ab_name"].notna().any())
            if not df_seq1.empty
            else False
        )

        if has_gram_row or has_org or has_susc:
            growth = "growth_detected"
        else:
            growth = "unknown"
            if "comments" in df.columns:
                norm_cmts = df["comments"].dropna().map(self._normalize_comment)
                if len(norm_cmts) > 0 and norm_cmts.map(self._is_no_growth_comment).any():
                    growth = "no_growth"

        self.bcx.growth = growth
        self.bcx.growth_detail = growth_detail
        self.bcx.stain_detail = stain_detail

        # --------------------------------------------------
        # 6) flags
        # --------------------------------------------------
        self.bcx.has_prelim_result = self.anchor.prelim is not None
        self.bcx.has_final_result = self.anchor.final is not None
        self.bcx.has_susceptibility = (
            bool(df_seq1["ab_name"].notna().any())
            if ("ab_name" in df_seq1.columns and not df_seq1.empty)
            else False
        )

        # --------------------------------------------------
        # 7) row slices
        # --------------------------------------------------
        self.bcx.result_rows = df.copy()

        self.bcx.organism_rows = (
            df_seq1[df_seq1["org_name"].notna()].copy()
            if ("org_name" in df_seq1.columns and not df_seq1.empty)
            else None
        )
        if self.bcx.organism_rows is not None and self.bcx.organism_rows.empty:
            self.bcx.organism_rows = None

        self.bcx.susceptibility_rows = (
            df_seq1[df_seq1["ab_name"].notna()].copy()
            if ("ab_name" in df_seq1.columns and not df_seq1.empty)
            else None
        )
        if self.bcx.susceptibility_rows is not None and self.bcx.susceptibility_rows.empty:
            self.bcx.susceptibility_rows = None

    def load_bcx_core(self, run_sql):
        self.fetch_microbiology_rows(run_sql)
        self.fetch_current_specimen_rows()
        self.populate_bcx_core_from_specimen_rows()
        self.populate_bcx_sets_within_24h()
        self.populate_bcx_previous_positive_7days()
        self.populate_other_positive_cultures_7days()
        self.populate_positive_microbiology_6months()
        return self
