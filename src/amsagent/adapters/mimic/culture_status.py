"""CultureStatus clinical derivation."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


class CultureStatus:
    def _derive_specimen_status(self, df_spec: pd.DataFrame) -> tuple[str | None, str | None]:
        if df_spec.empty:
            return None, None

        has_org = ("org_name" in df_spec.columns) and df_spec["org_name"].notna().any()
        if has_org:
            return "positive", "org_name_present"

        if "comments" in df_spec.columns:
            cmts = df_spec["comments"].dropna().map(self._normalize_comment)
            if len(cmts) > 0 and cmts.map(self._is_no_growth_comment).any():
                return "negative", "no_growth_comment"

        return "unknown", "no_positive_or_negative_evidence"

    def _derive_prelim_time(self, df_spec: pd.DataFrame):
        if df_spec.empty or "_storetime" not in df_spec.columns:
            return pd.NaT

        df = df_spec.copy()

        # 统一准备 test_name / test_itemid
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

        # gram stain rows:
        # 优先依据 test_itemid / test_name 识别，不再依赖 comment
        gram_mask = test_itemid_num.isin([90203, 90204]) | test_name_upper.isin(
            ["AEROBIC BOTTLE GRAM STAIN", "ANAEROBIC BOTTLE GRAM STAIN"]
        )

        gram_times = df.loc[gram_mask & df["_storetime"].notna(), "_storetime"].sort_values()
        if not gram_times.empty:
            return gram_times.iloc[0]

        # fallback:
        # 如果没有 gram stain row，再尝试 test_seq=1 中最早的有效结果时间
        seq1_mask = (
            pd.to_numeric(df["test_seq"], errors="coerce").eq(1)
            if "test_seq" in df.columns
            else pd.Series(False, index=df.index)
        )

        result_mask = pd.Series(False, index=df.index)
        if "org_name" in df.columns:
            result_mask |= df["org_name"].notna()
        if "ab_name" in df.columns:
            result_mask |= df["ab_name"].notna()

        seq1_result_times = df.loc[
            seq1_mask & result_mask & df["_storetime"].notna(), "_storetime"
        ].sort_values()
        if not seq1_result_times.empty:
            return seq1_result_times.iloc[0]

        # 最后兜底：返回整个 specimen 最早 storetime
        all_times = df["_storetime"].dropna().sort_values()
        if not all_times.empty:
            return all_times.iloc[0]

        return pd.NaT

    def _derive_final_time(self, df_spec: pd.DataFrame):
        if df_spec.empty or "_storetime" not in df_spec.columns:
            return pd.NaT
        cand = df_spec["_storetime"].dropna()
        return cand.max() if len(cand) > 0 else pd.NaT

    def _derive_growth_and_stain(self, df_spec: pd.DataFrame) -> tuple[Any, Any, Any, Any]:
        if df_spec.empty:
            return None, None, None, None

        df = df_spec.copy()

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

        # -----------------------------
        # 1) 识别 gram stain rows
        # -----------------------------
        aerobic_gram_mask = test_itemid_num.eq(90203) | test_name_upper.eq(
            "AEROBIC BOTTLE GRAM STAIN"
        )
        anaerobic_gram_mask = test_itemid_num.eq(90204) | test_name_upper.eq(
            "ANAEROBIC BOTTLE GRAM STAIN"
        )
        gram_mask = aerobic_gram_mask | anaerobic_gram_mask

        df_gram = df.loc[gram_mask].copy()

        # -----------------------------
        # 2) growth detail: bottle presence
        # -----------------------------
        growth_detail: dict[str, Any] = {
            "aerobic_gram_test_present": bool(aerobic_gram_mask.any()),
            "anaerobic_gram_test_present": bool(anaerobic_gram_mask.any()),
        }

        # -----------------------------
        # 3) stain / stain_detail
        # 只从 gram rows 的 comments 里抽，不再用 comment 判定 gram row
        # 并过滤掉 ___ / Unknown / 空值
        # -----------------------------
        stain_detail: dict[str, Any] = {}

        if not df_gram.empty and "comments" in df_gram.columns:
            cleaned_gram_comments = []
            for x in df_gram["comments"].tolist():
                if pd.isna(x):
                    continue
                c = str(x).strip()
                if not c:
                    continue
                if c.upper() in {"___", "UNKNOWN", "NONE", "NAN"}:
                    continue
                cleaned_gram_comments.append(c)

            if cleaned_gram_comments:
                stain_detail["all_gram_comments"] = cleaned_gram_comments

        # -----------------------------
        # 4) growth summary
        # 不再依赖 gram comment
        # 判定原则：
        # - 有 gram stain row -> growth_detected
        # - 或 test_seq=1 中有 org_name -> growth_detected
        # - 或 test_seq=1 中有 ab_name -> growth_detected
        # - 否则如果存在 no growth comment -> no_growth
        # - 否则 unknown
        # -----------------------------
        seq1_mask = test_seq_num.eq(1)

        has_org = False
        if "org_name" in df.columns:
            has_org = bool(df.loc[seq1_mask, "org_name"].notna().any())

        has_susc = False
        if "ab_name" in df.columns:
            has_susc = bool(df.loc[seq1_mask, "ab_name"].notna().any())

        has_gram_row = bool(gram_mask.any())

        if has_gram_row or has_org or has_susc:
            growth = "growth_detected"
        else:
            growth = "unknown"
            if "comments" in df.columns:
                norm_cmts = df["comments"].dropna().map(self._normalize_comment)
                if len(norm_cmts) > 0 and norm_cmts.map(self._is_no_growth_comment).any():
                    growth = "no_growth"

        return growth, growth_detail, stain_detail
